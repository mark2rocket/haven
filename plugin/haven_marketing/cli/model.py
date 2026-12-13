"""`hermes haven model`: Haven 전용 Hermes(Path A)의 모델 연결을 쓴다(PRD §2.2, 부록 A).

Path A는 `.managed` 표식이 Hermes의 설정 화면·명령을 막아서 Haven이 런타임의 설정 파일에 직접 쓴다. 쓰는 곳은 루트와
Haven 프로필들의 `config.yaml` 이다. 받는 연결은 OpenAI 호환 끝점 하나다(주소·모델·키). 키는 인자가 아니라 환경 변수로 받는다
(프로세스 목록에 남지 않게). 사용자의 Hermes(Path B)에서는 거부한다: 그쪽 모델과 키는 Hermes가 맡는다.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from ..roster import Roster
from ..state.workspace import StateError
from .install_record import ConfigWrites, apply_writes
from .provision import Profiles

KEY_ENV = "HAVEN_MODEL_API_KEY"
REPLY_BYTES = 4096  # 공급자의 거부 답에서 읽는 양
MARKER = "haven"  # scripts/hermes-lock.sh 가 `.managed` 에 쓰는 내용


def managed_by_haven(root: Path) -> bool:
    marker = root / ".managed"
    return marker.is_file() and marker.read_text(encoding="utf-8").strip() == MARKER


def _check_url(base_url: str) -> str:
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise StateError("모델 주소는 http(s) 주소여야 한다(사용자 정보·쿼리 없이). 예: https://openrouter.ai/api/v1")
    return base_url.rstrip("/")


def _reply(raw: bytes, api_key: str) -> str:
    """공급자의 거부 답을 오류 글에 실을 한 줄로. 키를 되돌려 보내는 공급자가 있다: 자르기 전에 키를 가리고,
    읽기 한도에서 끊긴 답의 끝에 걸린 키의 앞부분도 가린다(끝이 키의 첫 글자와 같기만 해도 가린다)."""
    text = raw.decode("utf-8", "replace").replace(api_key, "(키)")
    if len(raw) >= REPLY_BYTES:
        for length in range(len(api_key) - 1, 0, -1):
            if text.endswith(api_key[:length]):
                text = text[:-length] + "(키)"
                break
    return " ".join(text.split())[:200]


def probe(base_url: str, model: str, api_key: str, *, timeout: float = 30.0) -> None:
    """시험 호출 한 번(가장 짧은 채팅 요청). 실패하면 까닭을 한 줄로 알린다. 키는 메시지에 싣지 않는다.
    길이 제한 같은 선택 인자는 보내지 않는다: 공급자마다 받는 이름이 달라 멀쩡한 키가 거부된다."""
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": "ping"}]}).encode("utf-8")
    request = urllib.request.Request(base_url + "/chat/completions", data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            json.load(response)
    except urllib.error.HTTPError as refused:
        said = _reply(refused.read(REPLY_BYTES), api_key)
        raise StateError(f"모델 연결을 확인하지 못했다: HTTP {refused.code}. 주소·모델 이름·키를 확인한다"
                         + (f" (공급자의 답: {said})" if said else "")) from None
    except (urllib.error.URLError, TimeoutError, ValueError) as failed:
        reason = getattr(failed, "reason", failed)
        raise StateError(f"모델 연결을 확인하지 못했다: {reason}") from None


def connect(profiles: Profiles, roster: Roster, *, base_url: str, model: str, api_key: str, check: bool = True) -> list[str]:
    """연결을 (확인하고) 루트와 Haven 프로필의 설정 파일에 쓴다. 쓴 파일들을 돌려준다. 확인이 실패하면 아무것도 쓰지 않는다."""
    root = profiles.root()
    if not managed_by_haven(root):
        raise StateError("이 Hermes는 Haven 전용 설치가 아니다. 모델과 키는 Hermes의 설정에서 정한다")
    base_url = _check_url(base_url)
    if not model.strip() or not api_key.strip():
        raise StateError(f"모델 이름과 키({KEY_ENV})가 필요하다")
    if check:
        probe(base_url, model.strip(), api_key.strip())
    writes = ConfigWrites(sets={"model.provider": "custom", "model.base_url": base_url, "model.default": model.strip(),
                                "model.api_key": api_key.strip()})
    written = []
    for home in (root, *(profiles.profile_dir(name) for name in sorted(roster.profile_names()) if profiles.profile_exists(name))):
        apply_writes(home / "config.yaml", writes)
        written.append(str(home / "config.yaml"))
    return written


def status(profiles: Profiles) -> dict:
    """지금 적힌 연결(키는 있는지만). 화면이 "연결됨/안 됨"을 가르는 데 쓴다."""
    from .. import read_yaml

    config = profiles.root() / "config.yaml"
    found = (read_yaml(config).get("model") or {}) if config.is_file() else {}
    found = found if isinstance(found, dict) else {}
    return {"managed": managed_by_haven(profiles.root()), "base_url": found.get("base_url"), "model": found.get("default"),
            "has_key": bool(found.get("api_key"))}
