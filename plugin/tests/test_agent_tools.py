"""에이전트 도구: 누가 불렀는지는 Hermes가 주는 프로필과 카드로 판정한다."""
from __future__ import annotations

import json

import pytest

from haven_marketing import hermes_host
from haven_marketing.roster import load_roster
from haven_marketing.runner import agent_tools
from test_runner_poc import FakeBoard


class FakeContext:
    def __init__(self) -> None:
        self.tools: dict[str, dict] = {}

    def register_tool(self, **kwargs) -> None:
        self.tools[kwargs["name"]] = kwargs

    def dispatch_tool(self, name, args, **_):
        raise AssertionError("이 테스트는 가짜 보드를 쓴다")


@pytest.fixture
def tools(hermes, monkeypatch):
    board = FakeBoard()
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    ctx = FakeContext()
    agent_tools.register(ctx, load_roster())

    def call(name: str, args: dict | None = None) -> dict:
        return json.loads(ctx.tools[name]["handler"](args or {}, session_id="s1", task_id="x"))

    call.visible = lambda name: ctx.tools[name]["check_fn"]()
    call.board = board
    call.ctx = ctx
    return call


def test_three_tools_are_registered_in_the_haven_toolset(tools):
    assert set(tools.ctx.tools) == {"haven_start", "haven_next", "haven_submit"}
    assert {tool["toolset"] for tool in tools.ctx.tools.values()} == {"haven"}
    assert all(tool["schema"]["name"] == name for name, tool in tools.ctx.tools.items())


def test_each_tool_is_only_visible_to_its_role(tools, hermes):
    hermes.profile = "default"  # 사용자의 다른 프로필
    assert [tools.visible(name) for name in ("haven_start", "haven_next", "haven_submit")] == [False, False, False]

    hermes.profile = "haven-cmo"
    assert [tools.visible(name) for name in ("haven_start", "haven_next", "haven_submit")] == [True, False, False]

    hermes.profile, hermes.worker_task = "haven-producer", "t_1"
    assert [tools.visible(name) for name in ("haven_start", "haven_next", "haven_submit")] == [False, True, True]


def test_only_the_cmo_can_start_a_run(tools, hermes):
    hermes.profile = "haven-producer"
    assert tools("haven_start", {"playbook": "poc.two_step", "project": "demo"}) == {
        "error": "haven_start 는 CMO만 쓸 수 있다."
    }
    assert tools.board.cards == {}


def test_cmo_starts_and_the_assigned_worker_carries_the_run(tools, hermes):
    hermes.profile = "haven-cmo"
    started = tools("haven_start", {"playbook": "poc.two_step", "project": "demo"})
    assert started["assignee"] == "haven-producer" and started["status"] == "queued"

    hermes.profile, hermes.worker_task = "haven-producer", started["kanban_task_id"]
    assert tools("haven_next")["step_key"] == "draft"
    assert tools("haven_submit", {"result": {"title": "봄 캠페인"}})["status"] == "waiting_human"


def test_a_worker_on_another_card_cannot_touch_the_run(tools, hermes):
    hermes.profile = "haven-cmo"
    tools("haven_start", {"playbook": "poc.two_step", "project": "demo"})

    hermes.profile, hermes.worker_task = "haven-producer", "t_other"
    assert tools("haven_next") == {"error": "이 카드에 연결된 Haven 실행이 없다."}


def test_another_haven_agent_cannot_take_over_the_card(tools, hermes):
    hermes.profile = "haven-cmo"
    started = tools("haven_start", {"playbook": "poc.two_step", "project": "demo"})

    hermes.profile, hermes.worker_task = "haven-researcher", started["kanban_task_id"]
    assert tools("haven_next") == {"error": "이 실행의 담당 에이전트가 아니다."}


def test_outside_a_worker_session_the_step_tools_refuse(tools, hermes):
    hermes.profile = "haven-producer"  # 직접 대화 세션: 맡은 카드가 없다
    assert tools("haven_submit", {"result": {"title": "x"}}) == {
        "error": "Haven 에이전트의 칸반 작업자 세션에서만 쓸 수 있다."
    }


def test_a_bad_playbook_name_comes_back_as_a_tool_error(tools, hermes):
    hermes.profile = "haven-cmo"
    assert "없는 플레이북" in tools("haven_start", {"playbook": "nope", "project": "demo"})["error"]
