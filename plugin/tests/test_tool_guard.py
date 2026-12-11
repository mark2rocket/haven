"""금지 도구 차단 훅."""
from __future__ import annotations

from haven_marketing.hooks.tool_guard import make_tool_guard

HAVEN = frozenset({"haven-cmo", "haven-producer"})
BLOCKED = frozenset({"terminal", "write_file", "execute_code"})


def _guard(profile: str):
    return make_tool_guard(lambda: profile, HAVEN, BLOCKED)


def test_a_haven_agent_cannot_call_a_locked_tool():
    verdict = _guard("haven-producer")(tool_name="terminal", args={"command": "ls"}, session_id="s1")
    assert verdict["action"] == "block"
    assert "terminal" in verdict["message"]


def test_a_haven_agent_can_call_other_tools():
    assert _guard("haven-producer")(tool_name="haven_next", args={}) is None


def test_the_users_other_profiles_are_left_alone():
    assert _guard("default")(tool_name="terminal", args={"command": "ls"}) is None
