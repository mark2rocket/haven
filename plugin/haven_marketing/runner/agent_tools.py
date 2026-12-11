"""에이전트 도구 `haven_start` / `haven_next` / `haven_submit` / `haven_read` (부록 F).

누가 불렀는지는 프롬프트가 아니라 Hermes가 주는 값으로 안다.
- 프로필: 요청마다 Hermes가 정하는 활성 프로필 이름.
- 맡은 카드: 디스패처가 작업자 세션에 넣는 카드 ID.
- 세션: Hermes가 도구 처리 함수에 넘기는 `session_id`. 채팅의 프로젝트·산출물 축(ThreadLink)에 쓴다.
"""
from __future__ import annotations

import json
from typing import Callable

from .. import hermes_host, playbooks
from ..calc import CalcError
from ..contracts import artifact_types, store
from ..roster import Roster
from ..state import layout, versions
from ..state.log import LogCorrupt
from ..state.workspace import Ctx, StateError, Workspace
from . import engine, threads

TOOLSET = "haven"

_START_SCHEMA = {
    "name": "haven_start",
    "description": (
        "플레이북과 인자로 Haven 실행을 만들고 담당 에이전트에게 맡긴다. CMO만 쓴다. 일을 맡기는 방법은 이것 하나다. "
        "플레이북: " + "; ".join(f"{entry['id']}({entry['title']})" for entry in playbooks.catalog())
    ),
    "parameters": {
        "type": "object",
        "required": ["playbook", "project"],
        "properties": {
            "playbook": {"type": "string", "enum": [entry["id"] for entry in playbooks.catalog()]},
            "project": {"type": "string", "description": "프로젝트 슬러그"},
            "args": {"type": "object", "description": "플레이북 인자. 틀리면 맞는 모양이 오류로 돌아온다"},
        },
    },
}
_NEXT_SCHEMA = {
    "name": "haven_next",
    "description": "맡은 Haven 실행의 현재 단계 지시·입력·스키마를 받는다. 인자는 없다. 코드 단계는 이 안에서 돈다.",
    "parameters": {"type": "object", "properties": {}},
}
_SUBMIT_SCHEMA = {
    "name": "haven_submit",
    "description": "현재 judge 단계의 결과를 낸다. 검사에 실패하면 위반 내용이 돌아온다(status: rejected).",
    "parameters": {
        "type": "object",
        "required": ["result"],
        "properties": {"result": {"type": "object", "description": "haven_next 가 준 schema 에 맞는 결과"}},
    },
}
_READ_SCHEMA = {
    "name": "haven_read",
    "description": (
        "프로젝트의 산출물을 읽는다. artifact_id 를 주면 그 산출물의 유효 버전(또는 지정한 버전)의 내용을, "
        "안 주면 산출물 목록을 준다. evidence_id 를 주면 그 증거를 준다."
    ),
    "parameters": {
        "type": "object",
        "required": ["project"],
        "properties": {
            "project": {"type": "string", "description": "프로젝트 슬러그"},
            "artifact_id": {"type": "string"},
            "version": {"type": "integer", "minimum": 1},
            "evidence_id": {"type": "string"},
        },
    },
}
_AFTER_START = "실행이 시작됐다. 담당 에이전트가 이어서 하고, 승인이 필요하면 사용자의 내 차례에 카드가 뜬다. 사용자에게 한 줄로 알린다."
_STOP = "더 부르지 말고 지금 상태를 한 줄로 알린 뒤 끝낸다."


def _reply(**payload) -> str:
    return json.dumps(payload, ensure_ascii=False)


def read(project: str, artifact_id: str | None = None, version: int | None = None, evidence_id: str | None = None) -> dict:
    """`haven_read` 의 본체."""
    workspace = Workspace(project)
    if evidence_id:
        folder = layout.evidence_dir(project, layout.check_id(evidence_id, "증거 ID"))
        if not (folder / "meta.json").is_file():
            raise StateError(f"없는 증거: {evidence_id}")
        text = folder / "text.txt"
        return {"evidence_id": evidence_id, "meta": json.loads((folder / "meta.json").read_text(encoding="utf-8")),
                "text": text.read_text(encoding="utf-8") if text.is_file() else None}
    if artifact_id:
        found = versions.get(workspace, artifact_id, version)
        return {**found, "data": versions.read_data(workspace, artifact_id, found["version"])}
    latest: dict[str, dict] = {}
    for item in versions.list_versions(workspace):
        if item["effective"] or item["artifact_id"] not in latest:
            latest[item["artifact_id"]] = item
    keys = ("artifact_id", "type", "title", "version", "status", "effective", "stale", "archived")
    return {"artifacts": [{key: item[key] for key in keys} for item in latest.values()]}


def register(ctx, roster: Roster) -> None:
    cmo_profile = roster.by_id("cmo").profile
    haven_profiles = roster.profile_names()
    board = hermes_host.KanbanBoard(dispatch_tool=ctx.dispatch_tool)

    def is_cmo() -> bool:
        return hermes_host.active_profile() == cmo_profile

    def is_haven_agent() -> bool:
        return hermes_host.active_profile() in haven_profiles

    def is_haven_worker() -> bool:
        return is_haven_agent() and hermes_host.kanban_worker_task() is not None

    def is_cmo_chat() -> bool:
        """일을 맡기는 것은 채팅의 CMO다. 카드를 맡은 작업자는(CMO 자신이어도) 맡은 실행만 한다."""
        return is_cmo() and hermes_host.kanban_worker_task() is None

    def caller() -> engine.Caller:
        return engine.Caller(actor="agent", agent=hermes_host.active_profile(), worker_task=hermes_host.kanban_worker_task())

    def own_run(session_id: str | None) -> tuple[str, dict]:
        """호출한 작업자가 맡은 실행. 카드와 프로필이 실행의 담당과 맞아야 한다."""
        if not is_haven_worker():
            raise engine.RunError("Haven 에이전트의 칸반 작업자 세션에서만 쓸 수 있다.")
        found = engine.find_by_task(hermes_host.kanban_worker_task())
        if found is None:
            raise engine.RunError("이 카드에 연결된 Haven 실행이 없다.")
        project, run = found
        if hermes_host.active_profile() != roster.by_id(run["agent"]).profile:
            raise engine.RunError("이 실행의 담당 에이전트가 아니다.")
        threads.link(project, session_id, caller().ctx(run))
        return project, run

    def guarded(handler: Callable[[dict, str | None], dict]) -> Callable[..., str]:
        def tool(args: dict, **context) -> str:
            try:
                return _reply(**handler(args or {}, context.get("session_id")))
            except artifact_types.ContractViolation as refusal:
                return _reply(error=str(refusal), violations=refusal.violations)
            except (StateError, store.ContractError, CalcError, hermes_host.KanbanError, LogCorrupt, ValueError) as refusal:
                return _reply(error=str(refusal))  # ValueError: 빠졌거나 형식이 틀린 인자(프로젝트, ID)

        return tool

    def start(args: dict, session_id: str | None) -> dict:
        if not is_cmo_chat():
            raise engine.RunError("haven_start 는 채팅의 CMO만 쓸 수 있다.")
        playbook = playbooks.find(args.get("playbook"))
        assignee = roster.by_id(playbook.agent).profile if playbook else None
        reply = engine.start(args.get("playbook"), args.get("project"), args.get("args") or {}, caller(), board=board,
                             assignee=assignee)
        threads.link(reply["project"], session_id, Ctx(actor="agent", agent=hermes_host.active_profile(), run_id=reply["run_id"]))
        return {**reply, "assignee": assignee, "next": _AFTER_START}

    def next_(args: dict, session_id: str | None) -> dict:
        project, run = own_run(session_id)
        reply = engine.next_step(project, run["id"], caller(), board)
        return reply if reply["status"] == "running" else {**reply, "next": _STOP}

    def submit(args: dict, session_id: str | None) -> dict:
        project, run = own_run(session_id)
        reply = engine.submit(project, run["id"], args.get("result"), caller(), board)
        return reply if reply["status"] in ("running", "rejected") else {**reply, "next": _STOP}

    def read_(args: dict, session_id: str | None) -> dict:
        if not is_haven_agent():
            raise engine.RunError("Haven 에이전트만 쓸 수 있다.")
        found = read(args.get("project"), args.get("artifact_id"), args.get("version"), args.get("evidence_id"))
        if "data" in found:  # 이 세션이 그 산출물 버전을 읽었다: 채팅의 산출물 축
            threads.link(args["project"], session_id, Ctx(actor="agent", agent=hermes_host.active_profile()),
                         artifact_id=found["artifact_id"], version=found["version"])
        else:
            threads.link(args["project"], session_id, Ctx(actor="agent", agent=hermes_host.active_profile()))
        return found

    for schema, handler, visible in (
        (_START_SCHEMA, start, is_cmo_chat),
        (_NEXT_SCHEMA, next_, is_haven_worker),
        (_SUBMIT_SCHEMA, submit, is_haven_worker),
        (_READ_SCHEMA, read_, is_haven_agent),
    ):
        ctx.register_tool(
            name=schema["name"],
            toolset=TOOLSET,
            schema=schema,
            handler=guarded(handler),
            check_fn=hermes_host.uncached_check(visible),
            description=schema["description"],
        )
