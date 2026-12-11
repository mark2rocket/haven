"""에이전트 도구 `haven_start` / `haven_next` / `haven_submit` (부록 F). M0은 PoC 실행기에 연결한다.

누가 불렀는지는 프롬프트가 아니라 Hermes가 주는 값으로 안다.
- 프로필: 요청마다 Hermes가 정하는 활성 프로필 이름.
- 맡은 카드: 디스패처가 작업자 세션에 넣는 카드 ID.
"""
from __future__ import annotations

import json
from typing import Callable

from .. import hermes_host
from ..roster import Roster
from . import poc

TOOLSET = "haven"

_START_SCHEMA = {
    "name": "haven_start",
    "description": "플레이북과 인자로 Haven 실행을 만들고 담당 에이전트의 칸반 카드를 만든다. CMO만 쓴다.",
    "parameters": {
        "type": "object",
        "required": ["playbook", "project"],
        "properties": {
            "playbook": {"type": "string", "description": "플레이북 ID"},
            "project": {"type": "string", "description": "프로젝트 슬러그"},
            "args": {"type": "object", "description": "플레이북 인자"},
        },
    },
}
_NEXT_SCHEMA = {
    "name": "haven_next",
    "description": "맡은 Haven 실행의 현재 단계 지시·입력·스키마를 받는다. 인자는 없다.",
    "parameters": {"type": "object", "properties": {}},
}
_SUBMIT_SCHEMA = {
    "name": "haven_submit",
    "description": "현재 judge 단계의 결과를 낸다. 검사에 실패하면 위반 내용이 돌아온다.",
    "parameters": {
        "type": "object",
        "required": ["result"],
        "properties": {"result": {"type": "object", "description": "단계 스키마에 맞는 결과"}},
    },
}


def _reply(**payload) -> str:
    return json.dumps(payload, ensure_ascii=False)


def register(ctx, roster: Roster) -> None:
    cmo_profile = roster.by_id("cmo").profile
    haven_profiles = roster.profile_names()
    board = hermes_host.KanbanBoard(dispatch_tool=ctx.dispatch_tool)

    def is_cmo() -> bool:
        return hermes_host.active_profile() == cmo_profile

    def is_haven_worker() -> bool:
        return hermes_host.active_profile() in haven_profiles and hermes_host.kanban_worker_task() is not None

    def own_run() -> dict:
        """호출한 작업자가 맡은 실행. 카드와 프로필이 실행의 담당과 맞아야 한다."""
        if not is_haven_worker():
            raise poc.RunError("Haven 에이전트의 칸반 작업자 세션에서만 쓸 수 있다.")
        run = poc.find_run_by_task(hermes_host.kanban_worker_task())
        if run is None:
            raise poc.RunError("이 카드에 연결된 Haven 실행이 없다.")
        assignee = roster.by_id(poc.PLAYBOOKS[run["playbook_id"]]["agent"]).profile
        if hermes_host.active_profile() != assignee:
            raise poc.RunError("이 실행의 담당 에이전트가 아니다.")
        return run

    def probe(context: dict) -> dict:
        return poc.probe(hermes_host.active_profile(), context.get("session_id"), hermes_host.worker_process_facts())

    def guarded(handler: Callable[[dict, dict], dict]) -> Callable[..., str]:
        def tool(args: dict, **context) -> str:
            try:
                return _reply(**handler(args or {}, context))
            except poc.RunError as refusal:
                return _reply(error=str(refusal))

        return tool

    def start(args: dict, context: dict) -> dict:
        if not is_cmo():
            raise poc.RunError("haven_start 는 CMO만 쓸 수 있다.")
        playbook = poc.PLAYBOOKS.get(args.get("playbook"))
        assignee = roster.by_id(playbook["agent"]).profile if playbook else ""
        run = poc.start_run(args.get("playbook"), args.get("args") or {}, args.get("project"), assignee, board)
        return {"run_id": run["id"], "status": run["status"], "kanban_task_id": run["kanban_task_id"], "assignee": assignee}

    def next_(args: dict, context: dict) -> dict:
        return poc.next_step(own_run(), board, probe(context))

    def submit(args: dict, context: dict) -> dict:
        return poc.submit(own_run(), args.get("result"), board, probe(context))

    for schema, handler, visible in (
        (_START_SCHEMA, start, is_cmo),
        (_NEXT_SCHEMA, next_, is_haven_worker),
        (_SUBMIT_SCHEMA, submit, is_haven_worker),
    ):
        ctx.register_tool(
            name=schema["name"],
            toolset=TOOLSET,
            schema=schema,
            handler=guarded(handler),
            check_fn=hermes_host.uncached_check(visible),
            description=schema["description"],
        )
