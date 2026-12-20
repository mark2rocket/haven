"""잠긴 전용 설치의 모델 설정. 구독 인증 정보는 Hermes만 다룬다."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .. import hermes_host, read_yaml
from ..roster import Roster
from ..state import layout, lock
from ..state.atomic import atomic_write
from ..state.workspace import StateError
from . import install_record
from .install_record import ConfigWrites, apply_writes
from .provision import Profiles, owned_profile, same_hermes_home

KEY_ENV = "HAVEN_MODEL_API_KEY"
SUBSCRIPTIONS = {"openai-codex", "nous", "xai-oauth", "minimax-oauth"}
KEY_FIELDS = ("model.api_key", "model.base_url")
MODEL_FIELDS = KEY_FIELDS + ("model.default", "model.provider")


def managed_by_haven(root: Path) -> bool:
    marker = root / ".managed"
    return not marker.is_symlink() and marker.is_file() and marker.read_text(encoding="utf-8").strip() == "haven"


def installation(profiles: Profiles) -> dict:
    state = install_record.load_state()
    if not managed_by_haven(profiles.root()) or not state or not same_hermes_home(state["hermes_root"], profiles.root()):
        raise StateError("이 Hermes는 Haven 전용 설치가 아니다. 모델과 키는 Hermes의 설정에서 정한다")
    return state


def _check_url(base_url: str) -> str:
    try:
        parts = urlsplit(base_url)
    except ValueError:
        raise StateError("모델 주소를 확인한다") from None
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or any(c.isspace() or c == "\\" for c in base_url)):
        raise StateError("모델 주소는 사용자 정보·쿼리 없는 http(s) 주소여야 한다")
    return base_url.rstrip("/")


def valid_name(value: object, *, subscription: bool = False) -> bool:
    return (isinstance(value, str) and not value.lower().startswith("sk-")
            and (not subscription or "claude" not in value.lower())
            and bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,199}", value)))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def key_models(base_url: str, api_key: str) -> list[str]:
    if not api_key.strip():
        return []
    request = urllib.request.Request(_check_url(base_url) + "/models")
    request.add_unredirected_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=10) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return []
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    names = (row.get("id") for row in rows if isinstance(row, dict))
    return list(dict.fromkeys(name for name in names if valid_name(name) and api_key not in name))


def probe(base_url: str, model: str, api_key: str, *, timeout: float = 30.0) -> None:
    """시험 호출 한 번. 공급자 응답은 키나 이메일을 포함할 수 있어 오류에 싣지 않는다."""
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": "ping"}]}).encode("utf-8")
    request = urllib.request.Request(base_url + "/chat/completions", data=body, method="POST", headers={
        "Content-Type": "application/json"})
    request.add_unredirected_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            reply = json.load(response)
            if not isinstance(reply, dict) or reply.get("error") or not isinstance(reply.get("choices"), list):
                raise ValueError
    except urllib.error.HTTPError as refused:
        raise StateError(f"모델 연결을 확인하지 못했다: HTTP {refused.code}. 주소·모델 이름·키를 확인한다") from None
    except (OSError, ValueError):
        raise StateError("모델 연결을 확인하지 못했다. 주소·모델 이름·키를 확인한다") from None


def read_model(path: Path) -> dict:
    value = read_yaml(path).get("model") if path.is_file() else None
    return value if isinstance(value, dict) else {}


def status(profiles: Profiles) -> dict:
    root = profiles.root()
    managed = managed_by_haven(root)
    found = read_model(root / "config.yaml") if managed else {}
    provider = found.get("provider")
    has_key = provider == "custom" and bool(found.get("api_key"))
    method = "key" if has_key else "subscription" if provider in SUBSCRIPTIONS and found.get("default") else "none"
    return {"managed": managed, "base_url": found.get("base_url") if has_key else None,
            "model": found.get("default") if method != "none" else None, "has_key": has_key,
            "method": method, "provider": provider if method != "none" else None}


def _check_provider(provider: str) -> None:
    if provider not in SUBSCRIPTIONS:
        raise StateError("지원하지 않는 구독이다")


def begin(profiles: Profiles, provider: str) -> None:
    _check_provider(provider)
    with lock.locked(layout.config_dir()):
        state = installation(profiles)
        pending = state.setdefault("model_logins", [])
        if provider not in pending:
            pending.append(provider)
            install_record.save_state(state)


def cancel_login(profiles: Profiles, provider: str) -> None:
    _check_provider(provider)
    with lock.locked(layout.config_dir()):
        state = installation(profiles)
        pending = state.get("model_logins", [])
        if provider in pending:
            hermes_host.disconnect_provider(profiles.root(), provider)
            pending.remove(provider)
            install_record.save_state(state)


def _forget(profiles: Profiles, state: dict, keep: str | None = None) -> None:
    root = profiles.root()
    previous = set(state.get("model_logins", []))
    previous.add(read_model(root / "config.yaml").get("provider"))
    for provider in (previous & SUBSCRIPTIONS) - {keep}:
        hermes_host.disconnect_provider(root, provider)
    state["model_logins"] = [keep] if keep else []
    install_record.save_state(state)


def _scrub_backups(home: Path) -> None:
    folder = home / "backups" / "config"
    if folder.resolve() != folder:
        raise StateError("설정 사본 폴더가 링크여서 정리할 수 없다")
    for path in folder.glob("config.yaml.*"):
        if not path.is_file() or path.is_symlink() or b"api_key" not in path.read_bytes():
            continue
        found = read_model(path)
        if found.get("provider") == "custom" and found.get("api_key"):
            apply_writes(path, ConfigWrites(deletes=("model.api_key",)))


def remove_connections(profiles: Profiles, state: dict) -> None:
    """설치 잠금을 잡은 끊기·제거에서만 부른다. 소유가 확인된 홈만 다룬다."""
    _forget(profiles, state)
    homes = [profiles.root()] + [profiles.profile_dir(name) for name, entry in state["profiles"].items()
                                 if owned_profile(profiles, name, entry)]
    for home in homes:
        path = home / "config.yaml"
        found = read_model(path)
        if found.get("provider") in SUBSCRIPTIONS or (found.get("provider") == "custom" and found.get("api_key")):
            # 주석이 있는 빈 매핑을 ruamel이 잘못 직렬화할 수 있다. 다른 값이 없으면 매핑째 뺀다.
            fields = MODEL_FIELDS if any("model." + key not in MODEL_FIELDS for key in found) else ("model",)
            apply_writes(path, ConfigWrites(deletes=fields))
        _scrub_backups(home)


def disconnect(profiles: Profiles) -> None:
    with lock.locked(layout.config_dir()):
        remove_connections(profiles, installation(profiles))


def owned_home(profiles: Profiles, state: dict, name: str) -> Path:
    if not owned_profile(profiles, name, state["profiles"].get(name, {})):
        raise StateError("전용 프로필을 확인할 수 없다. 설치를 다시 확인한다")
    return profiles.profile_dir(name)


def write_configs(changes: dict[Path, ConfigWrites], *, scrub: bool = False) -> list[str]:
    """설치 잠금 안에서만 호출한다. 팀원별 변경은 연결과 그 사본을 건드리지 않는다."""
    originals = {}
    try:
        for home, writes in changes.items():
            path = home / "config.yaml"
            if path.is_symlink() or not path.is_file():
                raise StateError("설정 파일을 확인할 수 없다")
            originals[path] = path.read_bytes()
            apply_writes(path, writes)
            path.chmod(0o600)
        if scrub:
            # Hermes는 설정을 읽을 때도 원본을 복사한다. 교체 직전에 생긴 사본까지 정리한다.
            for home in changes:
                _scrub_backups(home)
    except Exception:
        failed = False
        for path, data in originals.items():
            try:
                # 쓰기 자체가 거부된 파일은 이미 원본일 수 있다.
                if not path.is_file() or path.read_bytes() != data:
                    atomic_write(path, data)
            except OSError:
                failed = True
        if failed:
            raise StateError("모델 저장과 복구에 실패했다. 에이전트별 설정을 다시 확인한다") from None
        raise
    return [str(path) for path in originals]


def _write(profiles: Profiles, roster: Roster, writes: ConfigWrites, keep: str | None = None) -> list[str]:
    with lock.locked(layout.config_dir()):
        state = installation(profiles)
        changes = {owned_home(profiles, state, name): writes for name in sorted(roster.profile_names())}
        changes[profiles.root()] = writes
        written = write_configs(changes, scrub=True)
        _forget(profiles, state, keep)
        return written


def subscribe(profiles: Profiles, roster: Roster, provider: str, model: str) -> tuple[list[str], str]:
    installation(profiles)
    _check_provider(provider)
    if not valid_name(model, subscription=True):
        raise StateError("모델 이름을 확인한다")
    try:
        verified = hermes_host.check_subscription(provider, model)
    except Exception:
        raise StateError("구독 연결을 확인하지 못했다. 로그인과 모델을 확인한다") from None
    writes = ConfigWrites(sets={"model.provider": provider, "model.default": model}, deletes=KEY_FIELDS)
    return _write(profiles, roster, writes, provider), verified


def connect(profiles: Profiles, roster: Roster, *, base_url: str, model: str, api_key: str, check: bool = True) -> list[str]:
    installation(profiles)
    base_url = _check_url(base_url)
    if not model.strip() or not api_key.strip() or api_key.strip() in model or api_key.strip() in base_url:
        raise StateError(f"모델 이름과 키({KEY_ENV})가 필요하다")
    if check:
        probe(base_url, model.strip(), api_key.strip())
    writes = ConfigWrites(sets={"model.provider": "custom", "model.base_url": base_url, "model.default": model.strip(),
                                "model.api_key": api_key.strip()})
    return _write(profiles, roster, writes)
