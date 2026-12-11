"""연동 목록(PRD §4.4, 부록 B의 Connector). 원본은 `~/.haven/config/connectors.json` 이다.

목록은 Haven이 배포하는 고정 목록(CATALOG)이고, 파일에는 사용자가 바꾼 것만 남는다: 연결 여부, 실행 파일·끝점,
도메인 목록, 마지막 점검 결과, 기본 리서치 브라우저. 프로젝트에 속하지 않는다(인덱스 표가 아니다).
이 모듈은 파일만 읽고 쓴다. 브라우저를 띄우거나 명령을 실행하지 않는다(점검은 `probe.py`).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .. import enums
from ..state import layout, lock, log
from ..state.atomic import atomic_write
from ..state.workspace import StateError

AUTO = "auto"


@dataclass(frozen=True)
class Entry:
    id: str  # MVP 에서 연동 ID 는 provider 와 같다(계정당 하나)
    kind: str  # tool | media
    title: str
    login_session: bool  # 사용자의 로그인 세션을 쓰는가: 명시적으로 고른 프로젝트에서만 쓰고 증거는 민감 표시다(부록 K)
    planned: bool = False  # 목록에만 보이는 Post-MVP 연동("준비 중"). 연결할 수 없다


CATALOG: tuple[Entry, ...] = (
    Entry("aside_browser", "tool", "Aside 브라우저", login_session=True),
    Entry("ego_browser", "tool", "ego 브라우저", login_session=True),
    Entry("builtin_chromium", "tool", "내장 브라우저", login_session=False),
    Entry("meta_ads", "media", "Meta 광고", login_session=False, planned=True),
    Entry("google_ads", "media", "Google Ads", login_session=False, planned=True),
)
BROWSERS = tuple(entry.id for entry in CATALOG if entry.kind == "tool")
_DEFAULT_DOMAINS = Path(__file__).with_name("default_domains.json")
# 사용자가 연결하지 않아도 쓰는 연동: 로그인 세션이 없는 내장 브라우저. 내려받기 전에는 설정 필요다.
_INITIAL_STATUS = {"builtin_chromium": "needs_setup"}


def entry(connector_id: object) -> Entry:
    for item in CATALOG:
        if item.id == connector_id:
            return item
    raise StateError(f"없는 연동: {connector_id}")


def default_blocked_domains() -> dict[str, list[str]]:
    """기본 차단 도메인(범주 → 도메인). 부록 K의 범주이고 사용자가 지울 수 없다."""
    return json.loads(_DEFAULT_DOMAINS.read_text(encoding="utf-8"))["block"]


def _read() -> dict:
    path = layout.connectors_file()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _write(change) -> dict:
    """읽고 고쳐 쓰는 일은 설정 폴더 잠금 안에서 한다."""
    with lock.locked(layout.config_dir()):
        stored = _read()
        stored.setdefault("version", 1)
        change(stored)
        atomic_write(layout.connectors_file(), (json.dumps(stored, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return stored


def _record(stored: dict, connector_id: str) -> dict:
    item = entry(connector_id)
    saved = stored.get("connectors", {}).get(connector_id, {})
    return {
        "id": item.id, "kind": item.kind, "provider": item.id, "title": item.title, "login_session": item.login_session,
        "planned": item.planned, "status": saved.get("status") or _INITIAL_STATUS.get(item.id, "disconnected"),
        "account_label": saved.get("account_label"), "scopes": saved.get("scopes", []), "expires_at": saved.get("expires_at"),
        "last_checked_at": saved.get("last_checked_at"), "last_used_at": saved.get("last_used_at"),
        "last_error": saved.get("last_error"), "command": saved.get("command"), "endpoint": saved.get("endpoint"),
    }


def get(connector_id: str) -> dict:
    return _record(_read(), connector_id)


def list_all() -> list[dict]:
    stored = _read()
    return [_record(stored, item.id) for item in CATALOG]


def update(connector_id: str, **changes) -> dict:
    """연동의 저장된 상태를 고친다. 상태 값은 Enum 에 있어야 한다."""
    item = entry(connector_id)
    if "status" in changes:
        enums.require("connector_status", changes["status"])
    if item.planned and changes.get("status", "disconnected") != "disconnected":
        raise StateError(f"{item.title} 연동은 아직 준비 중이다")
    if "last_error" in changes and changes["last_error"] is not None:
        changes["last_error"] = log.mask(str(changes["last_error"]))[:500]
    stored = _write(lambda data: data.setdefault("connectors", {}).setdefault(connector_id, {}).update(changes))
    return _record(stored, connector_id)


# ---- 도메인 목록 ----


def _domain(value: object) -> str:
    """도메인 한 개의 모양: 소문자 호스트 이름. 주소·경로·와일드카드는 받지 않는다(하위 도메인은 저절로 포함된다)."""
    if not isinstance(value, str):
        raise ValueError(f"도메인은 글이어야 한다: {value!r}")
    name = value.strip().lower().rstrip(".")
    try:
        name = name.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError(f"도메인 이름이 아니다: {value!r}") from None
    labels = name.split(".")
    if len(labels) < 2 or not all(label and all(ch.isalnum() or ch == "-" for ch in label) for label in labels):
        raise ValueError(f"도메인 이름이 아니다: {value!r} (예: example.com)")
    return name


def domains(connector_id: str) -> dict:
    """그 연동의 허용·차단 목록. 허용 목록이 비어 있지 않으면 거기 있는 도메인만 열 수 있다. 기본 차단은 언제나 더해진다."""
    entry(connector_id)
    saved = _read().get("connectors", {}).get(connector_id, {}).get("domains", {})
    return {"allow": saved.get("allow", []), "block": saved.get("block", []),
            "default_block": sorted({name for names in default_blocked_domains().values() for name in names})}


def set_domains(connector_id: str, allow: object, block: object) -> dict:
    if entry(connector_id).kind != "tool":
        raise StateError("도메인 목록은 브라우저 연동에만 있다")
    if not isinstance(allow, list) or not isinstance(block, list):
        raise ValueError("allow 와 block 은 도메인의 목록이어야 한다")
    cleaned = {"allow": sorted({_domain(item) for item in allow}), "block": sorted({_domain(item) for item in block})}
    _write(lambda data: data.setdefault("connectors", {}).setdefault(connector_id, {}).update(domains=cleaned))
    return domains(connector_id)


# ---- 기본 리서치 브라우저 ----


def default_browser() -> str:
    """전역 기본값. `auto` 는 로그인 세션을 쓰지 않는 쪽(내장)을 고른다(PRD §0.2 결정 6의 기본값)."""
    return _read().get("default_browser", AUTO)


def check_browser_choice(value: object) -> str:
    if value != AUTO and value not in BROWSERS:
        raise ValueError(f"리서치 브라우저는 {', '.join((AUTO, *BROWSERS))} 가운데 하나여야 한다: {value!r}")
    return value  # type: ignore[return-value]


def set_default_browser(value: object) -> str:
    choice = check_browser_choice(value)
    _write(lambda data: data.update(default_browser=choice))
    return choice
