"""금지 도구 차단 훅(c3): 터미널·코드 실행·파일 쓰기, 위임·반복·스킬 수정·메모리, 그리고 Haven 실행 카드의 종료 도구."""
from __future__ import annotations

import pytest
from conftest import read_log

from haven_marketing import BLOCKED_TOOLS, GUARDED_TOOLSETS, KANBAN_TERMINAL_TOOLS, LOCKED_TOOLSETS, hermes_host
from haven_marketing.hooks.tool_guard import make_tool_guard
from haven_marketing.roster import load_roster
from haven_marketing.runner import engine

HAVEN = frozenset({"haven-cmo", "haven-producer"})
BLOCKED = frozenset({"terminal", "write_file", "execute_code", "delegate_task"})
TERMINAL = frozenset(KANBAN_TERMINAL_TOOLS)


def _guard(profile: str, *, on_run_card: bool = False, denied: list | None = None):
    return make_tool_guard(lambda: profile, HAVEN, BLOCKED, kanban_terminal_tools=TERMINAL, haven_run_task=lambda: on_run_card,
                           on_denied=None if denied is None else lambda *call: denied.append(call))


@pytest.mark.parametrize("tool", sorted(BLOCKED))
def test_a_haven_agent_cannot_call_a_locked_tool(tool):
    denied: list = []
    verdict = _guard("haven-producer", denied=denied)(tool_name=tool, args={"command": "ls"}, session_id="s1")
    assert verdict["action"] == "block" and tool in verdict["message"]
    assert denied == [(tool, "haven-producer", "s1")]


def test_a_haven_agent_can_call_other_tools():
    assert _guard("haven-producer")(tool_name="haven_next", args={}) is None
    assert _guard("haven-producer")(tool_name="kanban_show", args={}) is None


def test_the_users_other_profiles_are_left_alone():
    assert _guard("default", on_run_card=True)(tool_name="terminal", args={"command": "ls"}) is None
    assert _guard("default", on_run_card=True)(tool_name="kanban_complete", args={}) is None


@pytest.mark.parametrize("tool", KANBAN_TERMINAL_TOOLS)
def test_the_worker_of_a_haven_run_cannot_close_or_block_its_card_itself(tool):
    """지휘자 결정: 작업자가 종료 도구를 직접 불러 Haven 실행을 건너뛰지 못한다. Haven 실행이 아닌 카드는 평소대로다."""
    verdict = _guard("haven-producer", on_run_card=True)(tool_name=tool, args={"summary": "다 했다"})
    assert verdict["action"] == "block" and "haven_next" in verdict["message"]
    assert _guard("haven-producer", on_run_card=False)(tool_name=tool, args={"summary": "다 했다"}) is None


def test_a_failing_denial_record_does_not_let_the_call_through():
    def explode(*_):
        raise OSError("디스크 가득")

    guard = make_tool_guard(lambda: "haven-cmo", HAVEN, BLOCKED, on_denied=explode)
    assert guard(tool_name="terminal")["action"] == "block"


class FakeContext:
    def __init__(self) -> None:
        self.hooks: dict[str, list] = {}
        self.sections: dict = {}

    def register_hook(self, name, hook) -> None:
        self.hooks.setdefault(name, []).append(hook)

    def register_tool(self, **_) -> None: ...
    def register_cli_command(self, **_) -> None: ...
    def register_system_prompt_section(self, section_id, content, **_) -> None:
        self.sections[section_id] = content

    def dispatch_tool(self, name, args, **_):
        raise AssertionError


def test_the_plugin_registers_the_guard_for_every_locked_and_blocked_tool_and_logs_denials(hermes, acme, board, monkeypatch):
    """플러그인이 실제로 올리는 훅: 프로필의 터미널·코드 실행·파일 쓰기 호출이 거부되고, 거부가 그 프로젝트 로그에 남는다."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("haven_plugin_entry", Path(hermes_host.__file__).parent.parent / "__init__.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    ctx = FakeContext()
    entry.register(ctx)
    (guard,) = ctx.hooks["pre_tool_call"]

    hermes.profile = "haven-producer"
    locked = sorted(hermes_host.tool_names(LOCKED_TOOLSETS))
    assert {"terminal", "execute_code", "write_file", "patch"} <= set(locked)
    for tool in (*locked, *BLOCKED_TOOLS):
        assert guard(tool_name=tool, args={}, session_id="s1")["action"] == "block", tool
    # 앱 채팅 세션에 Hermes가 넣는 데스크톱 도구(끌 수 없는 desktop_ui 포함)와 다른 프로필에게 카드를 맡기는 길도 막힌다.
    assert {"read_terminal", "close_terminal", "desktop_project", "manage_catalog"} <= hermes_host.tool_names(GUARDED_TOOLSETS)
    for tool in ("read_terminal", "close_terminal", "read_window_below", "desktop_project", "manage_catalog", "kanban_create"):
        assert guard(tool_name=tool, args={}, session_id="s1")["action"] == "block", tool
    assert guard(tool_name="kanban_show", args={}) is None and guard(tool_name="skill_view", args={}) is None
    assert guard(tool_name="kanban_complete", args={}) is None  # Haven 실행이 아닌 카드의 작업자는 평소대로 닫는다

    started = engine.start("brief.create", "acme", {"request": "x"}, engine.Caller(actor="agent", agent="haven-cmo"), board=board)
    hermes.profile, hermes.worker_task = "haven-cmo", started["kanban_task_id"]
    assert guard(tool_name="kanban_complete", args={"summary": "끝"}, session_id="w1")["action"] == "block"
    assert guard(tool_name="terminal", args={"command": "rm -rf ."}, session_id="w1")["action"] == "block"
    denied = [line for line in read_log() if line["action"] == "tool.denied"]
    assert [(line["target"]["id"], line["agent"], line["run_id"], line["result"]) for line in denied] == [
        ("kanban_complete", "haven-cmo", started["run_id"], "refused"), ("terminal", "haven-cmo", started["run_id"], "refused")]
    assert load_roster().profile_names() >= {"haven-cmo", "haven-producer"}
