"""설치 전체 운용 방식과 실행별 담당 고정(부록 C.5·H)."""
import pytest
from conftest import approved_brief, read_log
from planning import approved_strategy, plan_answer
from test_assets import upload
from test_content import produce
from test_lift_playbooks import TWO_GROUP, approved_plan, imported
from test_runner_engine import ITEMS

from haven_marketing import agents, playbooks, sample, settings
from haven_marketing.approvals import cards
from haven_marketing.connectors import access
from haven_marketing.runner import controls, engine
from haven_marketing.state import layout
from haven_marketing.state.workspace import Ctx, StateError

USER = Ctx(actor="user")


def test_only_global_settings_can_set_mode_and_no_grants_or_profiles_change(api, acme, profiles, monkeypatch):
    from haven_marketing import hermes_host

    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    before = api.get("/agents")
    assert api.get("/settings")["team_mode"] == "team"
    assert api.put("/settings", {"team_mode": "solo"})["team_mode"] == "solo"
    assert api.get("/agents") == before
    cmo = next(agent for agent in before["agents"] if agent["id"] == "cmo")
    assert {item["level"] for item in cmo["access"]} == {"none"}
    assert not layout.access_file().exists() and not layout.roster_file().exists()

    response = {**settings.DEFAULT_RESPONSE_FORMAT, "key_summary": False}
    assert api.put("/settings", {"response_format": response})["team_mode"] == "solo"
    for bad in ({}, {"team_mode": "single"}, {"team_mode": []}, {"team_mode": None},
                {"team_mode": "team", "access": {}}, {"team_mode": "team", "response_format": {}}):
        api.put("/settings", bad, status=400)
    api.put("/agents/cmo/settings", {"team_mode": "team"}, status=400)
    api.patch("/projects/acme", {"settings": {"team_mode": "team"}}, status=400)
    assert api.get("/settings") == {"response_format": response, "team_mode": "solo"}
    access.set_level("cmo", "builtin_chromium", "read", USER)
    grants = layout.access_file().read_bytes()
    assert api.put("/settings", {"team_mode": "team"})["response_format"] == response
    combined = {"team_mode": "solo", "response_format": settings.DEFAULT_RESPONSE_FORMAT}
    assert api.put("/settings", combined) == api.get("/settings") == combined
    assert layout.access_file().read_bytes() == grants


@pytest.mark.parametrize("mode", ["team", "solo"])
def test_every_playbook_dispatches_to_its_owner(api, acme, tools, hermes, mode):
    approved_plan(acme)
    produce(acme, "content.plan")
    produce(acme, "copy.write")
    produce(acme, "creative.brief")
    source = upload(api)
    csv = imported(TWO_GROUP, "lift_two_group")
    cases = {
        "brief.create": ("cmo", {"request": "가을 캠페인"}),
        "strategy.build": ("cmo", {}),
        "research.run": ("researcher", {"request": "시장 조사"}),
        "mix.plan": ("performance", {}),
        "lift.design": ("performance", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}),
        "lift.analyze": ("performance", {"channel": "meta", "import_evidence_id": csv}),
        "tracking.build": ("performance", {"items": ITEMS}),
        "content.plan": ("content", {}),
        "copy.write": ("content", {}),
        "creative.brief": ("content", {}),
        "asset.compose": ("content", {"source_id": source}),
        "asset.import": ("content", {"source_ids": [source]}),
    }
    assert sorted(cases) == playbooks.ids()
    api.put("/settings", {"team_mode": mode})
    if mode == "solo":
        access.set_level("cmo", "builtin_chromium", "read", USER)
    hermes.profile = "haven-cmo"
    assert tools.visible("haven_start")
    for book, (team_owner, args) in cases.items():
        expected = "cmo" if mode == "solo" else team_owner
        queued = api.post("/runs", {"playbook": book, "project": "acme", "args": args})
        assert tools.board.cards[queued["kanban_task_id"]]["assignee"] == "haven-" + expected
        run = engine.get("acme", queued["run_id"])
        assert run["agent"] == expected and {step["agent"] for step in run["steps"]} == {expected}


@pytest.mark.parametrize("initial,other,owner,wrong", [
    ("team", "solo", "performance", "cmo"), ("solo", "team", "cmo", "performance")])
def test_a_mode_switch_keeps_worker_and_rewrite_on_the_same_run(acme, tools, hermes, initial, other, owner, wrong):
    approved_strategy(acme)
    settings.save_global({"team_mode": initial})
    hermes.profile = "haven-cmo"
    started = tools("haven_start", {"playbook": "mix.plan", "project": "acme"})
    task = started["kanban_task_id"]
    assert started["assignee"] == "haven-" + owner
    settings.save_global({"team_mode": other})
    hermes.profile, hermes.worker_task = "haven-" + wrong, task
    assert "담당" in tools("haven_next")["error"]
    assert "담당" in tools("haven_research_open", {"project": "acme", "url": "https://example.org"})["error"]

    tools.as_worker("haven-" + owner, task)
    assert tools("haven_next")["step"] == "assume"
    waiting = tools("haven_submit", {"result": plan_answer()})
    approval = waiting["reason"]["approval_ids"][0]
    cards.request_changes(acme, USER, approval, "예산을 다시 나누세요")
    tools.board.close_card(task, "작업자 종료")
    resumed = controls.after_decision("acme", approval, tools.board)
    new_task = resumed["kanban_task_id"]
    assert new_task != task and tools.board.cards[new_task]["assignee"] == "haven-" + owner
    tools.as_worker("haven-" + owner, new_task)
    assert tools("haven_next")["step"] == "assume"
    rewritten = tools("haven_submit", {"result": plan_answer(summary="검색보다 도달을 중시한다")})
    approval = rewritten["reason"]["approval_ids"][0]
    cards.approve(acme, USER, approval)
    assert controls.after_decision("acme", approval, tools.board)["status"] == "succeeded"
    run = engine.get("acme", started["run_id"])
    assert run["agent"] == owner and {step["agent"] for step in run["steps"]} == {owner}


def test_solo_research_refuses_before_creation_and_logs_the_selected_browser(api, acme, board):
    approved_brief(acme)
    settings.save_global({"team_mode": "solo"})
    access.set_level("cmo", "ego_browser", "read", USER)
    refusal = api.post("/runs", {"playbook": "research.run", "project": "acme", "args": {"request": "시장 조사"}}, status=409)
    assert "1인 모드에서는 CMO에게 웹 읽기 권한" in refusal["error"]
    assert engine.list_runs("acme") == [] and not board.cards
    denied, = [line for line in read_log() if line["action"] == "tool.denied"]
    assert denied["result"] == "refused" and denied["run_id"] is None
    assert denied["detail"]["reason"] == "no_access" and denied["detail"]["connector_id"] == "builtin_chromium"


def test_disabled_owner_and_user_only_arguments_are_checked_in_solo(acme):
    approved_brief(acme)
    agents.set_disabled("performance", True)
    settings.save_global({"team_mode": "solo"})
    run = engine.start("tracking.build", "acme", {"items": ITEMS}, engine.Caller(), origin="routine")
    assert run["status"] == "waiting_human" and engine.get("acme", run["run_id"])["agent"] == "cmo"
    with pytest.raises(engine.RunError, match="사용자"):
        engine.start("copy.write", "acme", {"count": 3}, engine.Caller(actor="agent", agent="haven-cmo"))
    controls.cancel("acme", run["run_id"])
    agents.set_disabled("cmo", True)
    with pytest.raises(engine.RunError, match="cmo.*꺼져"):
        engine.start("tracking.build", "acme", {"items": ITEMS}, engine.USER)


def test_missing_owner_is_reported_in_saved_runs_and_at_start(acme, board):
    approved_brief(acme)
    queued = engine.start("tracking.build", "acme", {"items": ITEMS}, engine.USER, board=board)
    layout.roster_file().write_text("agents: [{id: cmo, profile: haven-cmo, name: CMO}]\n", encoding="utf-8")
    with pytest.raises(StateError, match="없는 에이전트: performance"):
        engine.next_step("acme", queued["run_id"], engine.USER, board)
    with pytest.raises(engine.RunError, match="없는 에이전트: performance"):
        engine.start("tracking.build", "acme", {"items": ITEMS}, engine.USER, board=board)


def test_install_sample_uses_team_even_with_solo_selected(home, hermes):
    settings.save_global({"team_mode": "solo"})
    runs = engine.list_runs(sample.create())
    assert {run["playbook_id"]: run["agent"] for run in runs} == {
        "brief.create": "cmo", "strategy.build": "cmo", "research.run": "researcher",
        "mix.plan": "performance", "tracking.build": "performance", "content.plan": "content"}
    assert settings.load_global()["team_mode"] == "solo"
