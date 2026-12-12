"""권한표(PRD §4.4, 부록 B의 AgentAccess): 에이전트 × 연동 × 수준. 원본은 `~/.haven/config/access.json` 이다.

- 수준은 `none | read | write` 이고 MVP 에서 줄 수 있는 것은 `read` 까지다(`write` 는 저장을 거부한다).
- 권한은 Haven 도구가 호출마다 여기서 확인한다. 프롬프트로 주거나 뺏을 수 없다.
- 회수는 다음 호출부터 바로 막힌다. 부여는 그 뒤에 시작한 세션부터 통한다(`granted_before`).
- 에이전트는 로스터의 에이전트 ID 다. 표에 없는 에이전트(사용자가 더한 에이전트 포함)는 전부 `none` 이다.
"""
from __future__ import annotations

import json

from .. import enums
from ..roster import load_roster
from ..state import layout, lock, log
from ..state.atomic import atomic_write
from ..state.workspace import Ctx, StateError
from . import record, registry

GRANTABLE = ("none", "read")  # MVP 에서 저장할 수 있는 수준
# 파일이 없을 때의 권한: 리서처만 브라우저 읽기(PRD §4.1).
DEFAULT = {"researcher": {connector_id: "read" for connector_id in registry.BROWSERS}}


class AccessDenied(StateError):
    """그 에이전트는 그 연동을 쓸 수 없다. reason: no_access(권한 없음) | not_yet(이 세션이 시작한 뒤에 받은 권한)."""

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


def _read() -> dict:
    path = layout.access_file()
    if not path.is_file():
        return {"version": 1, "grants": {agent: {connector_id: {"level": level, "updated_at": None}
                                                 for connector_id, level in row.items()} for agent, row in DEFAULT.items()}}
    return json.loads(path.read_text(encoding="utf-8"))


def _grant(stored: dict, agent: str, connector_id: str) -> dict:
    return stored["grants"].get(agent, {}).get(connector_id) or {"level": "none", "updated_at": None}


def level(agent: str | None, connector_id: str) -> str:
    return _grant(_read(), agent or "", connector_id)["level"]


def table() -> list[dict]:
    """로스터의 에이전트 × 모든 연동. 준비 중인 연동도 `none` 으로 들어 있다(화면이 잠금으로 그린다)."""
    stored = _read()
    return [{"agent": agent.id, "connector_id": item.id, **_grant(stored, agent.id, item.id)}
            for agent in load_roster().agents for item in registry.CATALOG]


def set_level(agent: object, connector_id: object, new: object, ctx: Ctx) -> dict:
    """권한을 준다·거둔다. 사람만 한다. 바뀌면 `access.changed` 줄이 남는다."""
    if ctx.actor != "user":
        raise StateError(f"권한은 사람만 바꾼다 (actor={ctx.actor})")
    if not isinstance(agent, str) or not isinstance(connector_id, str) or not isinstance(new, str):
        raise ValueError("agent, connector_id, level 은 글이어야 한다")
    if agent not in {entry.id for entry in load_roster().agents}:
        raise StateError(f"없는 에이전트: {agent}")
    item = registry.entry(connector_id)
    enums.require("access_level", new)
    if new not in GRANTABLE:
        raise StateError("쓰기 권한은 아직 줄 수 없다 (MVP 는 읽기까지)")
    if item.planned and new != "none":
        raise StateError(f"{item.title} 연동은 아직 준비 중이다")
    with lock.locked(layout.config_dir()):
        stored = _read()
        before = _grant(stored, agent, item.id)["level"]
        if before == new:
            return {"agent": agent, "connector_id": item.id, **_grant(stored, agent, item.id), "events": []}
        grant = {"level": new, "updated_at": log.now()}
        stored["grants"].setdefault(agent, {})[item.id] = grant
        atomic_write(layout.access_file(), (json.dumps(stored, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    events = record(ctx, "access.changed", {"kind": "access", "id": f"{agent}:{item.id}"},
                    {"agent": agent, "connector_id": item.id, "from": before, "to": new})
    return {"agent": agent, "connector_id": item.id, **grant, "events": events}


def forget(agent: str) -> None:
    """그 에이전트 ID 로 저장된 권한을 지운다(새로 더하는 에이전트는 전부 `none` 에서 시작한다).
    부르는 쪽이 설정 폴더 잠금을 잡고 있어야 한다."""
    stored = _read()
    if layout.access_file().is_file() and stored["grants"].pop(agent, None) is not None:
        atomic_write(layout.access_file(), (json.dumps(stored, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def require_read(agent: str | None, connector_id: str, *, session_started: str | None = None, in_session: bool = False) -> None:
    """그 에이전트가 그 연동으로 읽을 수 있는지 지금 확인한다. 안 되면 AccessDenied.
    in_session(에이전트 세션의 호출)이면 부여는 다음 세션부터다: session_started 뒤에 받은 권한은 아직 통하지 않고,
    세션의 시작을 모르면(None) 한 번이라도 바뀐 권한은 통하지 않는다. 세션이 아닌 호출(call 단계)은 지금의 권한표만 본다."""
    grant = _grant(_read(), agent or "", connector_id)
    title = registry.entry(connector_id).title
    if grant["level"] not in ("read", "write"):
        raise AccessDenied(f"{agent or '이 에이전트'} 에게는 {title} 읽기 권한이 없다. 권한은 사용자가 연동 화면에서 준다.", "no_access")
    if in_session and grant["updated_at"] and (session_started is None or grant["updated_at"] > session_started):
        raise AccessDenied(f"{title} 읽기 권한은 이 세션이 시작한 뒤에 받았다. 다음 세션부터 쓸 수 있다.", "not_yet")
