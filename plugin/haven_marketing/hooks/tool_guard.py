"""도구 차단 훅(PRD §3.2의 이중 방어, 부록 C.1·F). Haven 프로필은 기본 거부다.

Haven 프로필의 세션에서는 허용 목록(Haven 도구와 읽기뿐인 Hermes 도구 몇 개)에 있는 도구만 지나간다.
이름을 하나씩 막는 목록이 아니라서, 누가 프로필 설정에서 도구셋을 다시 켜거나 Hermes·MCP 가 새 도구를 더해도 막힌다.
- Haven 실행이 실린 카드의 작업자가 칸반 종료 도구를 직접 부르는 것도 막는다(실행을 건너뛰고 카드를 닫지 못한다).
  Haven 실행이 아닌 카드의 작업자는 그 도구를 평소대로 쓴다.
  Haven 자신이 대신 부르는 종료 도구는 Hermes의 도구 실행 경로(dispatch)를 타므로 이 훅에 걸리지 않는다.
- 자기 카드에만 되는 도구(`kanban_comment`)는 `task_id` 가 그 작업자가 맡은 카드이고 `board` 인자가 없을 때만 지나간다.
  맡은 카드가 없는 채팅 세션에서는 막힌다.
- 꺼진 에이전트(부록 F의 에이전트 관리)의 세션에서는 Haven 도구를 포함해 모든 도구가 막힌다.
Haven 프로필이 아닌 세션(사용자의 다른 Hermes 프로필)은 건드리지 않는다.
어떤 프로필이 Haven 것인지는 호출마다 묻는다(`standing`): 플러그인이 올라온 뒤에 더한 에이전트도 막힌다.
"""
from __future__ import annotations

import logging
from typing import Callable

log = logging.getLogger("haven_marketing")


def make_tool_guard(
    active_profile: Callable[[], str],
    standing: Callable[[str], str | None],
    allowed_tools: frozenset[str],
    *,
    kanban_terminal_tools: frozenset[str] = frozenset(),
    own_card_tools: frozenset[str] = frozenset(),
    own_card: Callable[[], str | None] = lambda: None,
    cannot_close_card: Callable[[], bool] = lambda: False,
    on_denied: Callable[[str, str, str | None], None] | None = None,
) -> Callable[..., dict | None]:
    """standing(프로필): `active` | `disabled`, Haven 프로필이 아니면 None(haven_marketing.agents.standing).
    cannot_close_card: Haven 실행이거나 현재 담당이 아닌가. own_card: 지금 세션의 작업자가 맡은 카드 ID(없으면 None).
    on_denied(도구, 프로필, 세션): 거부 기록."""

    def on_pre_tool_call(tool_name: str = "", session_id: str | None = None, **_context) -> dict | None:
        profile = active_profile()
        state = standing(profile)
        if state is None:
            return None
        arguments = _context.get("args") if isinstance(_context.get("args"), dict) else {}
        card = own_card() if tool_name in own_card_tools else None
        on_own_card = tool_name not in own_card_tools or (
            card is not None and arguments.get("task_id") == card and not arguments.get("board"))
        if state == "active" and tool_name in allowed_tools and on_own_card:
            return None
        if state != "active":
            message = "이 에이전트는 꺼져 있어 도구를 쓸 수 없다. 사용자가 에이전트 화면에서 켜야 한다."
        elif tool_name in allowed_tools:
            message = f"'{tool_name}' 은 자기가 맡은 카드에만 쓸 수 있다(task_id 는 이 작업자의 카드, board 인자 없이)."
        elif tool_name not in kanban_terminal_tools:
            message = f"Haven 에이전트는 '{tool_name}' 도구를 쓸 수 없다. 워크스페이스의 일은 Haven 도구(haven_*)로만 한다."
        elif not (task := own_card()) or arguments.get("task_id", task) != task or "board" in arguments:
            message = f"'{tool_name}' 은 자기가 맡은 카드에서만 쓸 수 있다."
        elif cannot_close_card():
            message = (f"'{tool_name}' 은 이 카드에서 직접 부를 수 없다. Haven 실행은 haven_next / haven_submit 으로 "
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
