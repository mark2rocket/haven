"""금지 도구 차단 훅(PRD §3.2의 이중 방어).

Haven 프로필은 설정(agent.disabled_toolsets)으로 터미널·코드 실행·파일 도구가 꺼져 있다.
누가 그 설정을 고쳐도 이 `pre_tool_call` 훅이 같은 도구를 한 번 더 막는다.
Haven 프로필이 아닌 세션(사용자의 다른 Hermes 프로필)은 건드리지 않는다.
"""
from __future__ import annotations

from typing import Callable


def make_tool_guard(
    active_profile: Callable[[], str], haven_profiles: frozenset[str], blocked_tools: frozenset[str]
) -> Callable[..., dict | None]:
    def on_pre_tool_call(tool_name: str = "", **_context) -> dict | None:
        if tool_name in blocked_tools and active_profile() in haven_profiles:
            return {
                "action": "block",
                "message": f"Haven 에이전트는 '{tool_name}' 도구를 쓸 수 없다. 워크스페이스 쓰기는 Haven 도구로만 한다.",
            }
        return None

    return on_pre_tool_call
