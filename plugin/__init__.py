"""Hermes 플러그인 진입점: haven-marketing.

Hermes는 이 폴더를 플러그인으로 읽고 register(ctx) 를 부른다.
`haven_marketing` 패키지를 한 이름으로만 가져오게 하려고 플러그인 폴더를 sys.path 에 넣는다
(프로필마다 링크로 걸려 있어도 실제 경로는 하나다).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

_PLUGIN_DIR = str(Path(__file__).resolve().parent)
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

log = logging.getLogger("haven_marketing")


def register(ctx) -> None:
    from haven_marketing import ALLOWED_HERMES_TOOLS, HAVEN_TOOLS, KANBAN_TERMINAL_TOOLS, OWN_CARD_TOOLS, agents, cli, compat
    from haven_marketing import hermes_host
    from haven_marketing.hooks import answer_format
    from haven_marketing.hooks.tool_guard import make_tool_guard
    from haven_marketing.roster import load_roster
    from haven_marketing.runner import agent_tools, engine, threads
    from haven_marketing.state.workspace import Ctx, Workspace

    # `hermes haven doctor` 는 호환되지 않는 Hermes 에서도 떠야 원인을 알려 줄 수 있다.
    if callable(getattr(ctx, "register_cli_command", None)):
        ctx.register_cli_command(
            name="haven", help=cli.HELP, setup_fn=cli.setup_parser, handler_fn=cli.dispatch, description=cli.HELP
        )

    problems = compat.problems(ctx)
    if problems:
        # 호환되지 않으면 도구와 훅을 올리지 않는다(부록 G).
        log.warning("haven-marketing 을 올리지 않는다: %s (`hermes haven doctor` 로 확인)", "; ".join(problems))
        return

    roster = load_roster()
    agents.read_standing()  # 읽을 수 없는 로스터·설치 기록이면 여기서 멈춘다. 뒤의 훅은 마지막으로 읽은 값으로 버틴다

    def haven_run_task() -> bool:
        task_id = hermes_host.kanban_worker_task()
        return task_id is not None and engine.find_by_task(task_id) is not None

    def log_denied(tool_name: str, profile: str, session_id: str | None) -> None:
        """거부를 그 세션이 이어진 프로젝트의 로그에 남긴다(부록 J의 tool.denied). 프로젝트를 모르면 남길 곳이 없다."""
        task_id = hermes_host.kanban_worker_task()
        found = engine.find_by_task(task_id) if task_id else None
        project = found[0] if found else threads.project_of(session_id)
        if project is not None:
            with Workspace(project).write(Ctx(actor="agent", agent=profile, run_id=found[1]["id"] if found else None)) as tx:
                tx.emit("tool.denied", {"kind": "tool", "id": tool_name}, result="refused", detail={"session_id": session_id})

    guard = make_tool_guard(
        hermes_host.active_profile, agents.standing,
        frozenset((*HAVEN_TOOLS, *ALLOWED_HERMES_TOOLS)),
        kanban_terminal_tools=frozenset(KANBAN_TERMINAL_TOOLS), haven_run_task=haven_run_task, on_denied=log_denied,
        own_card_tools=frozenset(OWN_CARD_TOOLS), own_card=hermes_host.kanban_worker_task,
    )

    def on_pre_tool_call(tool_name: str = "", session_id: str | None = None, **context):
        threads.note_session(session_id)  # 세션을 처음 본 때: 권한 부여가 "다음 세션부터"인지 가린다(부록 B)
        return guard(tool_name=tool_name, session_id=session_id, **context)

    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    ctx.register_hook("on_session_start", lambda session_id=None, **_context: threads.note_session(session_id))
    ctx.register_hook("post_llm_call", answer_format.make_citation_check(hermes_host.active_profile, agents.standing))
    ctx.register_system_prompt_section(answer_format.SECTION_ID, answer_format.make_section(lambda profile: load_roster().id_of(profile)))
    agent_tools.register(ctx, roster)
