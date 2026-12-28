"""에이전트 도구: 누가 불렀는지는 Hermes가 주는 프로필과 카드로 판정한다. 실행은 실제 실행기를 탄다."""
from __future__ import annotations


import pytest
from conftest import approved_brief, brief_data, read_log

from haven_marketing import HAVEN_TOOLS
from haven_marketing.approvals import cards
from haven_marketing.runner import controls, engine, threads
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")
ALL = ("haven_start", "haven_next", "haven_submit", "haven_read")
DRAFT = {key: value for key, value in brief_data().items() if key not in ("schema_version", "playbook_version")}
ITEMS = [{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"},
          "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"}]


def links(project: str) -> list[tuple]:
    return [tuple(link[key] for key in ("session_id", "agent", "artifact_id", "version", "run_id")) for link in threads.list_links(project)]


def test_the_tools_are_registered_in_the_haven_toolset(tools):
    assert set(tools.ctx.tools) == {*ALL, "haven_research_open", "haven_review_read", "haven_review_submit"} == set(HAVEN_TOOLS)
    assert {tool["toolset"] for tool in tools.ctx.tools.values()} == {"haven"}
    assert all(tool["schema"]["name"] == name for name, tool in tools.ctx.tools.items())
    assert tools.ctx.tools["haven_start"]["schema"]["parameters"]["properties"]["playbook"]["enum"] == [
        "brief.create", "research.run", "strategy.build", "mix.plan", "lift.design", "lift.analyze", "perf.summarize", "content.plan",
        "copy.write", "creative.brief", "asset.compose", "asset.import", "tracking.build", "custom.run"]


def test_each_tool_is_only_visible_to_its_role(tools, hermes):
    hermes.profile = "default"  # 사용자의 다른 프로필
    assert [tools.visible(name) for name in ALL] == [False, False, False, False]
    hermes.profile = "haven-cmo"
    assert [tools.visible(name) for name in ALL] == [True, False, False, True]
    hermes.profile, hermes.worker_task = "haven-performance", "t_1"
    assert [tools.visible(name) for name in ALL] == [False, True, True, True]
    hermes.profile = "haven-cmo"  # 카드를 맡은 CMO 작업자: 맡은 실행만 한다. 새 일을 맡기지 않는다
    assert [tools.visible(name) for name in ALL] == [False, True, True, True]


def test_calls_from_the_wrong_role_are_refused_even_if_the_tool_is_reached(tools, hermes, acme):
    hermes.profile = "haven-performance"
    assert tools("haven_start", {"playbook": "brief.create", "project": "acme", "args": {"request": "x"}}) == {
        "error": "haven_start 는 채팅의 CMO만 쓸 수 있다."}
    assert "칸반 작업자 세션에서만" in tools("haven_next")["error"]
    hermes.profile, hermes.worker_task = "haven-cmo", "t_1"
    assert "채팅의 CMO만" in tools("haven_start", {"playbook": "brief.create", "project": "acme", "args": {"request": "x"}})["error"]
    hermes.worker_task = None
    hermes.profile = "default"
    assert tools("haven_read", {"project": "acme"}) == {"error": "Haven 에이전트만 쓸 수 있다."}
    hermes.profile, hermes.worker_task = "haven-performance", "t_9999"
    assert tools("haven_submit", {"result": {}}) == {"error": "이 카드에 연결된 Haven 실행이 없다. 방금 만든 카드면 잠시 뒤 haven_next 를 다시 부른다."}
    assert engine.list_runs("acme") == []


def test_the_cmo_hands_a_playbook_to_its_agent_and_that_agent_carries_it_to_the_gate(tools, hermes, acme):
    """CMO → 퍼포먼스: `haven_start` 하나로 맡기고, 퍼포먼스의 작업자가 게이트까지 몬다. 승인 뒤에는 카드가 닫힌다."""
    brief = approved_brief(acme)
    hermes.profile = "haven-cmo"

    started = tools("haven_start", {"playbook": "tracking.build", "project": "acme", "args": {"items": ITEMS}}, session="chat-1")

    task_id = started["kanban_task_id"]
    assert (started["status"], started["assignee"]) == ("queued", "haven-performance")
    assert tools.board.cards[task_id]["assignee"] == "haven-performance" and "next" in started
    assert ("chat-1", "haven-cmo", None, None, started["run_id"]) in links("acme")

    hermes.profile, hermes.worker_task = "haven-cmo", task_id  # 다른 에이전트가 그 카드를 잡아도 실행을 몰 수 없다
    assert tools("haven_next") == {"error": "이 실행의 담당 에이전트가 아니다."}

    tools.as_worker("haven-performance", task_id)
    reviewing = tools("haven_next", session="worker-1")
    assert (reviewing["status"], reviewing["step"]) == ("reviewing", "approve") and "next" in reviewing  # CMO 검수를 기다린다
    waiting = tools.review(started["run_id"])
    assert (waiting["status"], waiting["step"]) == ("waiting_human", "approve") and "next" in waiting
    assert tools.board.cards[task_id]["status"] == "blocked"
    lines = [line for line in read_log() if line["run_id"] == started["run_id"] and line["action"] == "artifact.version_created"]
    assert {(line["actor"], line["agent"]) for line in lines} == {("agent", "haven-performance")}  # 누가 만들었는지 남는다
    assert threads.project_of("worker-1") == "acme"

    for approval_id in waiting["reason"]["approval_ids"]:
        cards.approve(acme, USER, approval_id)
        result = controls.after_decision("acme", approval_id, tools.board)
    assert result["status"] == "succeeded" and tools.board.cards[task_id]["status"] == "done"
    assert brief in [item["artifact_id"] for item in tools("haven_read", {"project": "acme"})["artifacts"]]


def test_the_worker_gets_the_judge_instruction_and_its_rejections_through_the_tools(tools, hermes, acme):
    hermes.profile = "haven-cmo"
    started = tools("haven_start", {"playbook": "brief.create", "project": "acme", "args": {"request": "가을 캠페인"}})
    tools.as_worker("haven-cmo", started["kanban_task_id"])

    instruction = tools("haven_next")
    assert (instruction["status"], instruction["type"], instruction["step"]) == ("running", "judge", "draft")
    assert "next" not in instruction and instruction["schema"]["required"]

    rejected = tools("haven_submit", {"result": {"goal": {}}})
    assert rejected["status"] == "rejected" and rejected["violations"] and rejected["attempts_left"] == 2
    reviewing = tools("haven_submit", {"result": DRAFT})
    assert reviewing["status"] == "reviewing" and tools.board.cards[started["kanban_task_id"]]["status"] == "blocked"
    assert tools.review(started["run_id"])["status"] == "waiting_human"


def test_a_start_that_the_runner_refuses_tells_the_agent_why(tools, hermes, acme):
    hermes.profile = "haven-cmo"
    assert "brief 산출물의 유효 버전이 없다" in tools("haven_start", {"playbook": "tracking.build", "project": "acme", "args": {"items": ITEMS}})["error"]
    assert "인자가 맞지 않는다" in tools("haven_start", {"playbook": "brief.create", "project": "acme", "args": {}})["error"]
    assert "없는 프로젝트" in tools("haven_start", {"playbook": "brief.create", "project": "ghost", "args": {"request": "x"}})["error"]
    assert tools.board.cards == {}


def test_haven_read_gives_the_effective_version_and_links_the_chat_to_what_it_read(tools, hermes, acme):
    brief = approved_brief(acme)
    hermes.profile = "haven-performance"

    found = tools("haven_read", {"project": "acme", "artifact_id": brief}, session="chat-7")

    assert (found["version"], found["status"], found["effective"]) == (1, "approved", True)
    assert found["data"]["goal"]["statement"] == brief_data()["goal"]["statement"]
    assert ("chat-7", "haven-performance", brief, 1, None) in links("acme")
    assert "없는 산출물" in tools("haven_read", {"project": "acme", "artifact_id": "art_nope"})["error"]
    assert "없는 증거" in tools("haven_read", {"project": "acme", "evidence_id": "ev_nope"})["error"]
    before = len(read_log())
    tools("haven_read", {"project": "acme", "artifact_id": brief}, session="chat-7")
    assert len(read_log()) == before  # 같은 연결은 한 번만 남는다


@pytest.mark.parametrize("args", [{}, {"project": "../etc"}, {"project": "acme", "artifact_id": "../../x"},
                                  {"project": "acme", "evidence_id": "Bad Id"}, {"project": 7}])
def test_a_malformed_argument_comes_back_as_an_error_not_an_exception(tools, hermes, acme, args):
    """사소 8: 프로젝트가 없거나 ID 형식이 틀린 호출도 예외가 Hermes로 나가지 않고 `{ "error" }` 로 돌아온다."""
    hermes.profile = "haven-performance"
    assert tools("haven_read", args)["error"]


def test_a_worker_that_starts_before_its_card_is_linked_waits_for_the_link(tools, hermes, acme, monkeypatch):
    """m1-runner 검토 사소 10: 카드를 만든 직후, 실행과 잇는 줄이 붙기 전에 작업자가 뜰 수 있다. 그 작업자의 haven_next 는
    곧 붙을 연결을 잠깐 기다린다(거부하고 끝내지 않는다)."""
    from haven_marketing.runner import agent_tools, engine

    hermes.profile = "haven-cmo"
    started = tools("haven_start", {"playbook": "brief.create", "project": "acme", "args": {"request": "가을 캠페인"}})
    tools.as_worker("haven-cmo", started["kanban_task_id"])
    find, calls = engine.find_by_task, []

    def not_linked_yet(task_id):
        calls.append(task_id)
        return None if len(calls) < 3 else find(task_id)

    monkeypatch.setattr(engine, "find_by_task", not_linked_yet)

    assert tools("haven_next")["step"] == "draft" and len(calls) == 3

    calls.clear()
    monkeypatch.setattr(engine, "find_by_task", lambda task_id: calls.append(task_id))
    assert "잠시 뒤 haven_next 를 다시 부른다" in tools("haven_next")["error"] and len(calls) == 4


def test_direct_session_keeps_both_runs_and_cards_when_replaying_old_links(api, tools, hermes, acme):
    from haven_marketing.state import index

    created = api.post("/projects/acme/threads", {"session_id": "talk", "agent": "haven-cmo"})
    runs = set()
    for i in range(2):
        hermes.profile, hermes.worker_task = "haven-cmo", None
        started = tools("haven_start", {"project": "acme", "playbook": "brief.create",
                                       "args": {"request": f"캠페인 {i}"}}, session="talk")
        runs.add(started["run_id"])
        tools.as_worker("haven-cmo", started["kanban_task_id"])
        session = f"worker-{i}"
        tools("haven_next", session=session)
        assert tools("haven_submit", {"result": DRAFT}, session=session)["status"] == "reviewing"
        assert tools.review(started["run_id"])["status"] == "waiting_human"
        tools("haven_read", {"project": "acme"}, session=session)

    def snapshot():
        links = api.get("/projects/acme/threads")["threads"]
        views = api.get("/threads", project="acme")["threads"]
        assert all({"project_id": "acme", **row} in views for row in links)
        assert len(links) == len(views)
        talk = [row for row in links if row["session_id"] == "talk"]
        assert {row["run_id"] for row in talk} == {None, *runs}
        assert [row["created_at"] for row in talk if row["direct"]] == [created["events"][0]["ts"]]
        assert all(not row["direct"] for row in links if row["session_id"].startswith("worker-"))
        assert {row["run_id"] for row in api.get("/inbox", project="acme")["items"]} == runs
        return links

    before = snapshot()
    # 이전 인덱스에서 사라진 연결도 기존 로그를 읽으면 복구된다.
    with acme.read() as db:
        db.execute("DELETE FROM thread_link WHERE session_id='talk' AND run_id IS NULL")
        db.execute("PRAGMA user_version=8")
    assert snapshot() == before
    index.reindex()
    assert snapshot() == before


def test_only_the_profile_registered_by_the_user_can_resume(api, tools, hermes, acme):
    for profile in ("haven-researcher", "haven-cmo"):
        hermes.profile = profile
        tools("haven_read", {"project": "acme"}, session="same")
    assert not any(row["direct"] for row in threads.list_links("acme"))
    body = {"session_id": "same", "agent": "haven-cmo"}
    assert api.post("/projects/acme/threads", body)["events"]
    assert api.post("/projects/acme/threads", body)["events"] == []
    api.post("/projects/acme/threads", {"session_id": "unknown"})
    assert [row["agent"] for row in threads.list_links("acme") if row["direct"]] == ["haven-cmo"]
