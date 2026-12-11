"""금지 도구 차단 훅(PRD §3.2의 이중 방어, 부록 C.1).

Haven 프로필은 설정(agent.disabled_toolsets)으로 터미널·코드 실행·파일 도구가 꺼져 있다.
누가 그 설정을 고쳐도 이 `pre_tool_call` 훅이 같은 도구를 한 번 더 막는다. 여기에 더해
- 위임·반복 실행·스킬 수정·Hermes 메모리 도구를 막는다(위임은 `haven_start` 하나로 한다).
- Haven 실행이 실린 카드의 작업자가 칸반 종료 도구를 직접 부르는 것을 막는다(실행을 건너뛰고 카드를 닫지 못한다).
  Haven 자신이 대신 부르는 종료 도구는 Hermes의 도구 실행 경로(dispatch)를 타므로 이 훅에 걸리지 않는다.
Haven 프로필이 아닌 세션(사용자의 다른 Hermes 프로필)은 건드리지 않는다.
"""
from __future__ import annotations

import logging
from typing import Callable

log = logging.getLogger("haven_marketing")


def make_tool_guard(
    active_profile: Callable[[], str],
    haven_profiles: frozenset[str],
    blocked_tools: frozenset[str],
    *,
    kanban_terminal_tools: frozenset[str] = frozenset(),
    haven_run_task: Callable[[], bool] = lambda: False,
    on_denied: Callable[[str, str, str | None], None] | None = None,
) -> Callable[..., dict | None]:
    """haven_run_task: 지금 세션이 Haven 실행이 실린 카드의 작업자인가. on_denied(도구, 프로필, 세션): 거부 기록."""

    def on_pre_tool_call(tool_name: str = "", session_id: str | None = None, **_context) -> dict | None:
        if tool_name not in blocked_tools and tool_name not in kanban_terminal_tools:
            return None
        profile = active_profile()
        if profile not in haven_profiles:
            return None
        if tool_name in blocked_tools:
            message = f"Haven 에이전트는 '{tool_name}' 도구를 쓸 수 없다. 워크스페이스의 일은 Haven 도구(haven_*)로만 한다."
        elif haven_run_task():
            message = (f"이 카드는 Haven 실행이 맡고 있어 '{tool_name}' 을 직접 부를 수 없다. haven_next / haven_submit 으로 "
                       "진행한다. 카드 상태는 Haven이 바꾼다.")
        else:
            return None
        if on_denied is not None:
            try:
                on_denied(tool_name, profile, session_id)
            except Exception:  # 기록 실패가 차단을 풀면 안 된다
                log.exception("tool.denied 기록 실패: %s", tool_name)
        return {"action": "block", "message": message}

    return on_pre_tool_call
