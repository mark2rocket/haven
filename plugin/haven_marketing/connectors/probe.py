"""연동의 연결·시험·끊기(PRD §4.4의 연결 도우미). 사용자가 연동 화면에서 누를 때만 돈다.

목록을 읽는 것(`registry.list_all`)은 아무것도 실행하지 않는다. 브라우저를 띄우거나 CLI 를 실행하는 것은 여기뿐이다.
결과는 `connected`, 또는 원인과 해결 방법이 든 `needs_setup`(설치·설정이 없다)·`error`(있는데 응답이 없다)다.
"""
from __future__ import annotations

from .. import hermes_host
from ..browser import cdp, repl
from ..browser.core import BrowserError
from ..state import log
from ..state.workspace import Ctx, StateError
from . import record, registry

BUILTIN = "builtin_chromium"
_HINTS = {
    "aside_browser": "Aside 브라우저를 설치하고 실행한 뒤 다시 연결한다. CLI(`aside`)가 다른 곳에 있으면 그 경로를 적는다.",
    "ego_browser": "ego 브라우저를 실행한 뒤 다시 연결한다. CLI(`ego-browser`) 경로나 CDP 끝점(ws://127.0.0.1:포트/…)을 적을 수 있다.",
    BUILTIN: "내장 브라우저(약 190MB)를 내려받아야 한다. 다시 연결을 누르면 받는다.",
}


def _require_user(ctx: Ctx) -> None:
    if ctx.actor != "user":
        raise StateError(f"연동은 사람만 연결하고 끊는다 (actor={ctx.actor})")


def _try(connector_id: str, saved: dict) -> tuple[str, str | None]:
    """실제로 붙어 본다 → (상태, 오류 글)."""
    try:
        if connector_id == BUILTIN:
            key = "haven-connector-test"
            try:
                cdp.ping(hermes_host.launch_chromium(key))
            finally:
                hermes_host.stop_chromium(key)
        elif saved["endpoint"]:
            cdp.ping(saved["endpoint"])
        else:
            command = repl.locate(connector_id, saved["command"])
            if command is None:
                return "needs_setup", f"CLI({repl.COMMANDS[connector_id]})를 찾을 수 없다"
            repl.ping(connector_id, command)
    except hermes_host.ChromiumUnavailable as missing:
        return "needs_setup", str(missing)
    except BrowserError as down:
        return "error", str(down)
    return "connected", None


def test(connector_id: str, ctx: Ctx, *, via: str = "test", replacement: dict | None = None) -> dict:
    """연결을 시험하고 결과를 적는다. 연결 여부가 바뀌면 감사 줄을 남긴다."""
    _require_user(ctx)
    entry = registry.entry(connector_id)
    if entry.planned:
        raise StateError(f"{entry.title} 연동은 아직 준비 중이다")
    existing = registry.get(connector_id)
    before = existing["status"]
    candidate = replacement or {}
    status, error = _try(connector_id, {**existing, **candidate})
    changes = {**candidate, "status": status, "last_error": error, "last_checked_at": log.now()}
    if replacement and status != "connected" and before == "connected":
        return {**existing, **changes, "hint": _HINTS[connector_id], "events": []}
    saved = registry.update(connector_id, **changes)
    events: list[dict] = []
    if (before == "connected") != (status == "connected"):
        events = record(ctx, "connector.connected" if status == "connected" else "connector.disconnected",
                        {"kind": "connector", "id": connector_id}, {"status": status, "via": via, "error": saved["last_error"]})
    return {**saved, "hint": None if status == "connected" else _HINTS[connector_id], "events": events}


def connect(connector_id: str, ctx: Ctx, *, command: object = None, endpoint: object = None) -> dict:
    """연결한다: 새 실행 파일이나 끝점을 시험한 뒤 한 번에 저장한다."""
    _require_user(ctx)
    entry = registry.entry(connector_id)
    if entry.planned:
        raise StateError(f"{entry.title} 연동은 아직 준비 중이다")
    replacement = None
    if command is not None and endpoint is not None:
        raise ValueError("command 또는 endpoint 중 하나만 지정한다")
    if command is not None:
        if connector_id == BUILTIN or not (isinstance(command, list) and command and all(isinstance(part, str) and part for part in command)):
            raise ValueError("command 는 Aside·ego 연동의 CLI 실행 인자 목록이어야 한다 (예: [\"/usr/local/bin/aside\"])")
        replacement = {"command": command, "endpoint": None}
    if endpoint is not None:
        if connector_id != "ego_browser":
            raise ValueError("CDP 끝점은 ego 브라우저 연동에만 적는다")
        replacement = {"command": None, "endpoint": cdp.check_endpoint(endpoint)}
    return test(connector_id, ctx, via="connect", replacement=replacement)


def disconnect(connector_id: str, ctx: Ctx) -> dict:
    """끊는다. 그 연동을 고른 프로젝트는 내장 브라우저로 대신 읽는다. 내장 브라우저는 대체 수단이라 끊지 않는다."""
    _require_user(ctx)
    entry = registry.entry(connector_id)
    if connector_id == BUILTIN or entry.planned:
        raise StateError(f"{entry.title} 연동은 끊을 수 없다")
    before = registry.get(connector_id)["status"]
    saved = registry.update(connector_id, status="disconnected", last_error=None, last_checked_at=log.now())
    events = record(ctx, "connector.disconnected", {"kind": "connector", "id": connector_id},
                    {"status": "disconnected", "via": "disconnect", "error": None}) if before != "disconnected" else []
    return {**saved, "hint": None, "events": events}
