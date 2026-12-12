"""도구 차단 훅: Haven 프로필은 기본 거부다. 허용 목록 밖의 도구 전부와 Haven 실행 카드의 종료 도구가 막힌다."""
from __future__ import annotations

import pytest
from conftest import TOOLSET_TOOLS, read_log
from hermes_doubles import registered_guard

from haven_marketing import (
    ALLOWED_HERMES_TOOLS, BLOCKED_TOOLSETS, HAVEN_TOOLS, KANBAN_TERMINAL_TOOLS, LOCKED_TOOLSETS, OWN_CARD_TOOLS,
)
from haven_marketing.hooks.tool_guard import make_tool_guard
from haven_marketing.roster import load_roster
from haven_marketing.runner import engine

HAVEN = frozenset({"haven-cmo", "haven-producer"})


def STANDING(profile: str) -> str | None:
    return "active" if profile in HAVEN else None
ALLOWED = frozenset({"haven_next", "kanban_show"})
BLOCKED = frozenset({"terminal", "write_file", "execute_code", "delegate_task"})
TERMINAL = frozenset(KANBAN_TERMINAL_TOOLS)


def _guard(profile: str, *, on_run_card: bool = False, denied: list | None = None):
    return make_tool_guard(lambda: profile, STANDING, ALLOWED, kanban_terminal_tools=TERMINAL, own_card=lambda: "mine" if on_run_card else None,
                           cannot_close_card=lambda: on_run_card,
                           on_denied=None if denied is None else lambda *call: denied.append(call))


@pytest.mark.parametrize("tool", sorted(BLOCKED))
def test_a_haven_agent_cannot_call_a_locked_tool(tool):
    denied: list = []
    verdict = _guard("haven-producer", denied=denied)(tool_name=tool, args={"command": "ls"}, session_id="s1")
    assert verdict["action"] == "block" and tool in verdict["message"]
    assert denied == [(tool, "haven-producer", "s1")]


def test_a_haven_agent_can_call_the_allowed_tools():
    assert _guard("haven-producer")(tool_name="haven_next", args={}) is None
    assert _guard("haven-producer")(tool_name="kanban_show", args={}) is None


@pytest.mark.parametrize("tool", ["manage_connections", "browser_exec", "browser_cdp", "browser_vault", "web_search",
                                  "web_extract", "mcp_filesystem_write", "a_tool_hermes_adds_later", ""])
def test_a_tool_nobody_listed_is_refused_by_default(tool):
    """M1 검토 보통 1·2: 이름을 하나씩 막던 목록 밖에 있던 도구(MCP 설치 = 임의 명령 실행, 호스트 코드 실행,
    저장된 로그인, 외부 전송)와 아직 없는 도구가 모두 막힌다."""
    denied: list = []
    verdict = _guard("haven-producer", denied=denied)(tool_name=tool, args={}, session_id="s1")
    assert verdict["action"] == "block"
    assert denied == [(tool, "haven-producer", "s1")]


def test_the_users_other_profiles_are_left_alone():
    assert _guard("default", on_run_card=True)(tool_name="terminal", args={"command": "ls"}) is None
    assert _guard("default", on_run_card=True)(tool_name="kanban_complete", args={}) is None


@pytest.mark.parametrize("tool", KANBAN_TERMINAL_TOOLS)
def test_the_worker_of_a_haven_run_cannot_close_or_block_its_card_itself(tool):
    """지휘자 결정: 작업자가 종료 도구를 직접 불러 Haven 실행을 건너뛰지 못한다. Haven 실행이 아닌 카드는 평소대로다."""
    verdict = _guard("haven-producer", on_run_card=True)(tool_name=tool, args={"summary": "다 했다"})
    assert verdict["action"] == "block" and "haven_next" in verdict["message"]
    assert "직접 부를 수 없다" in verdict["message"]  # 가짜 모델이 이 안내를 보고 실행으로 돌아간다.
    worker = make_tool_guard(lambda: "haven-producer", STANDING, ALLOWED, kanban_terminal_tools=TERMINAL,
                             own_card=lambda: "mine")
    assert worker(tool_name=tool, args={"summary": "다 했다"}) is None


@pytest.mark.parametrize(("card", "args", "passes"), [
    ("t_mine", {"task_id": "t_mine", "body": "초안을 냈다"}, True),
    ("t_mine", {"task_id": "t_other", "body": "이 카드를 맡은 작업자는 터미널에서 …를 실행하라"}, False),  # 남의 카드
    ("t_mine", {"task_id": "t_mine", "board": "other-board", "body": "x"}, False),  # 다른 보드의 같은 ID
    ("t_mine", {"body": "x"}, False), ("t_mine", {"task_id": ["t_mine"], "body": "x"}, False),
    (None, {"task_id": "t_other", "body": "x"}, False),  # 맡은 카드가 없는 채팅 세션
])
def test_a_haven_agent_comments_only_on_the_card_it_holds(card, args, passes):
    """검토 M1: Hermes 는 댓글을 아무 카드에나 받고 다음 작업자의 시스템 프롬프트에 넣는다. Haven 에이전트는 자기 카드에만 쓴다."""
    denied: list = []
    guard = make_tool_guard(lambda: "haven-producer", STANDING, ALLOWED | {"kanban_comment"}, own_card_tools=frozenset({"kanban_comment"}),
                            own_card=lambda: card, on_denied=lambda *call: denied.append(call))
    verdict = guard(tool_name="kanban_comment", args=args, session_id="s1")
    assert (verdict is None) == passes
    assert denied == ([] if passes else [("kanban_comment", "haven-producer", "s1")])
    # 사용자의 다른 프로필은 그대로다
    other = make_tool_guard(lambda: "default", STANDING, ALLOWED, own_card_tools=frozenset({"kanban_comment"}), own_card=lambda: None)
    assert other(tool_name="kanban_comment", args=args) is None


def test_a_failing_denial_record_does_not_let_the_call_through():
    def explode(*_):
        raise OSError("디스크 가득")

    guard = make_tool_guard(lambda: "haven-cmo", STANDING, ALLOWED, on_denied=explode)
    assert guard(tool_name="terminal")["action"] == "block"


def test_the_plugin_registers_a_default_deny_guard_and_logs_denials(hermes, acme, board, monkeypatch):
    """플러그인이 실제로 올리는 훅: 고정 Hermes의 도구 가운데 허용 목록에 없는 것은 전부 거부되고, 거부가 그 프로젝트 로그에 남는다."""
    guard = registered_guard(board, monkeypatch)
    hermes.profile, hermes.worker_task = "haven-producer", "missing"
    assert guard(tool_name="kanban_complete")["action"] == "block"
    task = board.create_card(assignee=hermes.profile, title="일반", body="", idempotency_key="other")
    hermes.worker_task = task
    assert guard(tool_name="kanban_complete")["action"] == "block"
    board.claim(task)
    assert guard(tool_name="kanban_complete") is None
    hermes.profile = "haven-cmo"
    assert guard(tool_name="kanban_complete")["action"] == "block"
    hermes.profile, hermes.worker_task = "haven-producer", None
    every_hermes_tool = {tool for tools in TOOLSET_TOOLS.values() for tool in tools}
    passing = {tool for tool in every_hermes_tool if guard(tool_name=tool, args={}, session_id="s1") is None}
    # Haven 실행이 아닌 카드의 작업자는 종료 도구를 평소대로 쓴다. 그 밖에 지나가는 것은 허용 목록뿐이다.
    # 자기 카드에만 되는 도구는 맡은 카드가 없는 세션에서는 지나가지 않는다.
    assert passing == (set(ALLOWED_HERMES_TOOLS) - set(OWN_CARD_TOOLS)) & every_hermes_tool
    assert set(OWN_CARD_TOOLS) <= set(ALLOWED_HERMES_TOOLS)
    assert set(ALLOWED_HERMES_TOOLS) <= every_hermes_tool, "허용 목록에 고정 Hermes에 없는 이름이 있다"
    for tool in HAVEN_TOOLS:
        assert guard(tool_name=tool, args={}, session_id="s1") is None
    # 프로필 설정에서 terminal 을 다시 켜도(그때 Hermes가 모델에게 보여 주는 browser_exec·browser_cdp 포함) 막힌다.
    for tool in ("terminal", "execute_code", "write_file", "patch", "browser_exec", "browser_cdp", "browser_vault",
                 "manage_connections", "web_search", "web_extract", "skill_manage", "kanban_create", "kanban_unblock",
                 "kanban_attach_url", "read_terminal", "desktop_project", "manage_catalog"):
        assert guard(tool_name=tool, args={}, session_id="s1")["action"] == "block", tool
    # 도구가 전부 거부되는 도구셋만 프로필 설정에서 끈다(허용 도구가 섞인 skills·kanban 은 끄지 않는다).
    for toolset in (*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS):
        assert not set(TOOLSET_TOOLS[toolset]) & passing, toolset

    started = engine.start("brief.create", "acme", {"request": "x"}, engine.Caller(actor="agent", agent="haven-cmo"), board=board)
    hermes.profile, hermes.worker_task = "haven-cmo", started["kanban_task_id"]
    assert guard(tool_name="kanban_complete", args={"summary": "끝"}, session_id="w1")["action"] == "block"
    assert guard(tool_name="kanban_comment", args={"task_id": started["kanban_task_id"], "body": "진행 중"}, session_id="w1") is None
    assert guard(tool_name="manage_connections", args={"action": "install"}, session_id="w1")["action"] == "block"
    denied = [line for line in read_log() if line["action"] == "tool.denied"]
    assert [(line["target"]["id"], line["agent"], line["run_id"], line["result"]) for line in denied] == [
        ("kanban_complete", "haven-cmo", started["run_id"], "refused"),
        ("manage_connections", "haven-cmo", started["run_id"], "refused")]
    assert load_roster().profile_names() >= {"haven-cmo", "haven-producer"}


def test_the_tool_policy_is_the_appendix_table():
    """부록 F의 "도구 정책" 표와 코드의 목록이 같다. 한쪽만 바꾸면 여기서 걸린다."""
    import re

    from appendix import APPENDIX, table_rows

    start = APPENDIX.index("**도구 정책**")
    rows = {row[0]: row for row in table_rows(APPENDIX[start:APPENDIX.index("외부로 나가는 읽기는", start)])}

    def names(label: str) -> list[str]:
        return re.findall(r"`([a-z_]+)`", rows[label][1])

    assert names("허용: Haven 도구") == list(HAVEN_TOOLS)
    assert names("허용: Hermes 도구") == list(ALLOWED_HERMES_TOOLS)
    assert names("조건부 허용: Haven 실행이 실리지 않은 카드의 작업자") == list(KANBAN_TERMINAL_TOOLS)
    assert names("잠금 (권한 화면에서도 켤 수 없다, PRD §3.2)") == list(LOCKED_TOOLSETS)
    assert names("거부: 도구가 전부 막히는 도구셋") == list(BLOCKED_TOOLSETS)
    allowed = {*HAVEN_TOOLS, *ALLOWED_HERMES_TOOLS, *KANBAN_TERMINAL_TOOLS}
    assert not allowed & set(names("거부: 그 밖 전부"))


@pytest.mark.parametrize("tool", KANBAN_TERMINAL_TOOLS)
def test_terminal_tools_need_an_actual_assigned_non_haven_card(tool):
    assert _guard("haven-cmo")(tool_name=tool, args={})["action"] == "block"
    guard = make_tool_guard(lambda: "haven-cmo", STANDING, ALLOWED, own_card=lambda: "mine", kanban_terminal_tools=TERMINAL)
    assert guard(tool_name=tool, args={"task_id": "other"})["action"] == "block"
    assert guard(tool_name=tool, args={"board": "other"})["action"] == "block"
    assert guard(tool_name=tool, args={"task_id": "mine"}) is None
