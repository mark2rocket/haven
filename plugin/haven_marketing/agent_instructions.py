"""에이전트별 내 지침(부록 H): 두 칸의 판 기록이 원본이고, SOUL.md 의 구획은 여기서 다시 만드는 파생물이다.

저장하기 전에는 아무 파일도 만들지 않는다. 전달하지 못해도 저장한 판은 남고, 까닭을 읽을 수 있고, 다시 전달할 수 있다.
지침 원문은 로그에 남기지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import settings, souls
from .pipeline_definitions import writable
from .roster import Agent
from .state import layout, lock
from .state import log as state_log
from .state.atomic import atomic_write
from .state.workspace import StateError, guard_path, read_regular

log = logging.getLogger("haven_marketing")

MAX_LENGTH = 4000
FIELDS = ("personality", "rules")
FIRST_LINE = 80

# 그 에이전트의 프로필 폴더를 준다. 쓸 수 없는 폴더면 souls.Undeliverable 을 낸다.
Locate = Callable[[Agent], Path]


class Conflict(StateError):
    def __init__(self, revision: int):
        super().__init__(f"내 지침이 다른 화면에서 {revision}판으로 바뀌었습니다. 다시 읽어 주세요.")
        self.revision = revision


def _path(agent_id: str) -> Path:
    path = layout.agent_instructions_file(agent_id)
    guard_path(path)
    return path


def _fields(values: dict) -> dict[str, str]:
    for name in FIELDS:
        text = values[name]
        if not isinstance(text, str) or len(text) > MAX_LENGTH:
            raise ValueError(f"내 지침의 각 칸은 {MAX_LENGTH}자 이내의 글이어야 한다")
        text.encode("utf-8")
    return {name: values[name] if values[name].strip() else "" for name in FIELDS}


def history(agent_id: str) -> list[dict]:
    """오래된 순의 판. 첫 항목이 1판이다. 저장한 적이 없으면 빈 목록."""
    try:
        path = _path(agent_id)
        path.stat()
        stored = json.loads(read_regular(path))
        if stored["schema_version"] == 1 and stored["revisions"]:
            for item in stored["revisions"]:
                datetime.fromisoformat(item["saved_at"])
            return [{"saved_at": item["saved_at"], **_fields(item)} for item in stored["revisions"]]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, KeyError, RecursionError, StateError):
        pass
    raise StateError("내 지침을 읽지 못했습니다.")


def _append(agent_id: str, items: list[dict], fields: dict[str, str]) -> list[dict]:
    items = [*items, {"saved_at": state_log.now(), **fields}]
    body = json.dumps({"schema_version": 1, "revisions": items}, ensure_ascii=False, indent=2) + "\n"
    atomic_write(_path(agent_id), body.encode("utf-8"))
    return items


def _content(item: dict) -> dict[str, str]:
    return {name: item[name] for name in FIELDS}


# ---- 전달 ----


def _record_path(agent_id: str) -> Path:
    path = layout.agent_delivery_file(agent_id)
    guard_path(path)
    return path


def _record(agent_id: str) -> dict:
    """마지막으로 쓴 구획의 해시와 마지막 실패. 없거나 깨졌으면 모르는 것으로 본다(전달 여부는 파일이 정한다)."""
    try:
        stored = json.loads(read_regular(_record_path(agent_id)))
        written, failed = stored["written"], stored["failed"]
        if written is not None:
            written = {"revision": int(written["revision"]), "sha256": written["sha256"], "at": str(written["at"])}
        if failed is not None:
            failed = {"message": str(failed["message"]), "at": str(failed["at"])}
        return {"written": written, "failed": failed}
    except (StateError, ValueError, TypeError, KeyError, RecursionError):
        return {"written": None, "failed": None}


def _save_record(agent_id: str, record: dict) -> None:
    try:
        atomic_write(_record_path(agent_id), (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
    except (OSError, StateError) as failure:  # 파생 기록이다. 저장과 전달을 막지 않는다
        log.warning("에이전트 지침의 전달 기록을 쓰지 못했다: %s (%s)", agent_id, type(failure).__name__)


def _digest(block: bytes | None) -> str | None:
    return None if block is None else hashlib.sha256(block).hexdigest()


def _wanted(items: list[dict]) -> bytes | None:
    return souls.block(**_content(items[-1])) if items else None


def _deliver(agent: Agent, locate: Locate, items: list[dict]) -> str | None:
    """지금 판을 SOUL.md 에 쓴다. 쓰지 못한 까닭을 돌려준다(성공이면 None)."""
    block, record = _wanted(items), _record(agent.id)
    try:
        changed = souls.deliver(locate(agent), souls.introduction(agent), block)
    except souls.Undeliverable as failure:
        reason = str(failure)
        if items and (record["failed"] or {}).get("message") != reason:
            _save_record(agent.id, {**record, "failed": {"message": reason, "at": state_log.now()}})
        return reason
    written = record["written"]
    known = written is not None and (written["revision"], written["sha256"]) == (len(items), _digest(block))
    if items and (changed or not known or record["failed"]):  # 바뀐 것이 없으면 기록도 다시 쓰지 않는다
        _save_record(agent.id, {"written": {"revision": len(items), "sha256": _digest(block), "at": state_log.now()}, "failed": None})
    return None


def _delivery(agent: Agent, locate: Locate, items: list[dict]) -> dict:
    """지금 파일이 어떤가. 전달됐는지는 기록이 아니라 파일의 구획으로 정한다."""
    wanted, record = _wanted(items), _record(agent.id)
    written, failed = record["written"], record["failed"]

    def state(status: str, message: str | None = None, *, revision: int | None = None, at: str | None = None,
              can_redeliver: bool = True) -> dict:
        return {"status": status, "revision": revision, "at": at, "message": message, "can_redeliver": can_redeliver}

    try:
        found = souls.delivered_block(locate(agent))
    except souls.BrokenMarks as broken:
        return state("changed_outside", str(broken), can_redeliver=False)
    except souls.Undeliverable as failure:
        if wanted is None and not (written and written["sha256"]):
            return state("none", can_redeliver=False)
        return state("failed", str(failure), at=failed["at"] if failed else None)
    if found == wanted:
        if wanted is None:
            return state("none", can_redeliver=False)
        known = written is not None and written["sha256"] == _digest(found)
        return state("delivered", revision=len(items), at=written["at"] if known else None, can_redeliver=False)
    if _digest(found) == (written["sha256"] if written else None):  # 마지막으로 쓴 그대로다. 지금 판을 쓰지 못한 것이다
        return state("failed", failed["message"] if failed else "아직 전달하지 않았습니다.",
                     revision=written["revision"] if found is not None else None, at=failed["at"] if failed else None)
    return state("changed_outside", "지침 파일의 Haven 구획이 Haven 밖에서 바뀌었습니다.")


# ---- 화면이 하는 일 ----


def _first_line(item: dict) -> str:
    text = item["personality"] or item["rules"]
    return next((line.strip()[:FIRST_LINE] for line in text.splitlines() if line.strip()), "")


def view(agent: Agent, locate: Locate) -> dict:
    head = {"agent": agent.id, "max_length": MAX_LENGTH}
    try:
        items = history(agent.id)
    except StateError as failure:
        return {**head, "editable": False, "current": None, "revisions": [], "import_candidate": None,
                "delivery": {"status": "failed", "revision": None, "at": None, "message": str(failure), "can_redeliver": False},
                "instruction_error": str(failure)}
    return {
        **head, "editable": writable(_path(agent.id)), "current": revision(items, len(items)) if items else None,
        "revisions": [{"revision": number, "saved_at": item["saved_at"], "empty": not any(_content(item).values()),
                       "first_line": _first_line(item)}
                      for number, item in reversed(list(enumerate(items, 1)))],
        "delivery": _delivery(agent, locate, items),
        "import_candidate": None if items else settings.free_text(agent.id),
    }


def revision(items: list[dict], number: int) -> dict:
    if not 1 <= number <= len(items):
        raise StateError("없는 내 지침 판")
    return {"revision": number, **items[number - 1]}


def _change(agent: Agent, locate: Locate, base_revision: int, choose: Callable[[list[dict]], dict[str, str]]) -> dict:
    with lock.locked(layout.config_dir()):
        items = history(agent.id)
        fields = choose(items)
        if not items or fields != _content(items[-1]):  # 같은 글이면 새 판이 필요 없다. 전달만 확인한다
            if base_revision != len(items):
                raise Conflict(len(items))
            if not writable(_path(agent.id)):
                raise StateError("이 에이전트의 내 지침은 읽기 전용이다")
            items = _append(agent.id, items, fields)
        _deliver(agent, locate, items)
    return view(agent, locate)


def save(agent: Agent, locate: Locate, values: dict, base_revision: int) -> dict:
    """두 칸을 한 판으로 저장하고 전달한다. 전달하지 못해도 저장은 남는다. 두 칸이 비면 빈 판이다(비우기)."""
    fields = _fields(values)
    return _change(agent, locate, base_revision, lambda items: fields)


def restore(agent: Agent, locate: Locate, number: int, base_revision: int) -> dict:
    """옛 판의 내용으로 새 판을 만든다. 옛 판은 지우지 않는다."""
    return _change(agent, locate, base_revision, lambda items: _content(revision(items, number)))


def redeliver(agent: Agent, locate: Locate) -> dict:
    with lock.locked(layout.config_dir()):
        _deliver(agent, locate, history(agent.id))
    return view(agent, locate)


# ---- 설치·갱신과 에이전트 더하기(설정 폴더 잠금 안에서 부른다) ----


def refresh(agent: Agent, folder: Path) -> str | None:
    """Hermes 기본 소개 글을 Haven 소개 글로 바꾸고, 저장한 지침이 있으면 다시 전달한다. 못 한 까닭을 돌려준다.
    저장한 적이 없으면 소개 글 말고는 아무것도 쓰지 않는다. 구획이 이미 맞으면 파일을 건드리지 않는다."""
    try:
        items = history(agent.id)
        unread = None
    except StateError as failure:
        items, unread = [], str(failure)
    if items:
        return _deliver(agent, lambda _: folder, items)
    try:
        souls.introduce(folder, souls.introduction(agent))
    except souls.Undeliverable as failure:
        return str(failure)
    return unread


def start_over(agent_id: str) -> None:
    """같은 ID 로 새로 만든 에이전트는 예전 지침을 말없이 이어받지 않는다: 빈 새 판에서 시작하고 옛 판은 기록에 남는다."""
    try:
        items = history(agent_id)
    except StateError:  # 읽을 수 없는 지침은 전달되지도 않는다
        return
    if items and any(_content(items[-1]).values()):
        _append(agent_id, items, dict.fromkeys(FIELDS, ""))
