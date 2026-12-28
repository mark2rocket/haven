"""설치 전체 운용 방식과 실행별 담당 고정(부록 C.5·H)."""
from copy import deepcopy

import pytest
from conftest import approved_brief, brief_data, read_log
from planning import approved_strategy, plan_answer
from test_assets import import_batch, upload
from test_content import produce
from test_lift_playbooks import TWO_GROUP, approved_plan, imported
from test_performance import upload as upload_performance
from test_runner_engine import ITEMS

from haven_marketing import agents, playbooks, sample, settings
from haven_marketing.approvals import cards
from haven_marketing.connectors import access
from haven_marketing.runner import controls, engine
from haven_marketing.state import layout, versions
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
    upload_performance(api)
    from test_custom_tasks import CREATE
    api.post("/custom-tasks", CREATE)
    cases = {
        "custom.run": ("performance", {"task": CREATE["name"]}),
        "brief.create": ("cmo", {"request": "가을 캠페인"}),
        "strategy.build": ("cmo", {}),
        "research.run": ("researcher", {"request": "시장 조사"}),
        "mix.plan": ("performance", {}),
        "lift.design": ("performance", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}),
        "lift.analyze": ("performance", {"channel": "meta", "import_evidence_id": csv}),
        "perf.summarize": ("performance", {}),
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
        body = {"playbook": book, "project": "acme", "args": args}
        queued = tools("haven_start", body) if book in ("custom.run", "perf.summarize") else api.post("/runs", body)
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
    assert tools("haven_submit", {"result": plan_answer()})["status"] == "reviewing"
    waiting = tools.review(started["run_id"])
    approval = waiting["reason"]["approval_ids"][0]
    cards.request_changes(acme, USER, approval, "예산을 다시 나누세요")
    tools.board.close_card(task, "작업자 종료")
    resumed = controls.after_decision("acme", approval, tools.board)
    new_task = resumed["kanban_task_id"]
    assert new_task != task and tools.board.cards[new_task]["assignee"] == "haven-" + owner
    tools.as_worker("haven-" + owner, new_task)
    assert tools("haven_next")["step"] == "assume"
    assert tools("haven_submit", {"result": plan_answer(summary="검색보다 도달을 중시한다")})["status"] == "reviewing"
    rewritten = tools.review(started["run_id"])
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
    assert "1인 모드에서는 CMO 에이전트에게 웹 읽기 권한" in refusal["error"]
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
    _only_cmo()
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


def _only_cmo():
    layout.roster_file().write_text("agents: [{id: cmo, profile: haven-cmo, name: CMO}]\n", encoding="utf-8")


@pytest.mark.parametrize("action", ["approve", "request-changes", "approve-drifted", "batch"])
def test_missing_owner_refuses_the_whole_decision_before_writing(api, acme, tools, action):
    if action == "batch":
        run = import_batch(api)
        ids = run["reason"]["approval_ids"]
        batch_id = api.get(f"/approvals/{ids[0]}")["batch_id"]
        path, body, owner = f"/approvals/batch/{batch_id}/approve", {"approval_ids": ids}, "content"
    elif action == "approve-drifted":
        brief = approved_brief(acme)
        run = api.post("/runs", {"project": "acme", "playbook": "tracking.build", "origin": "routine", "args": {"items": ITEMS}})
        ids = run["reason"]["approval_ids"]
        versions.save_draft(acme, USER, artifact_type="brief", artifact_id=brief,
                            data=brief_data(period={"start": "2027-01-01", "end": "2027-01-31"}))
        versions.mark_checked(acme, USER, brief, 2)
        cards.approve(acme, USER, cards.create(acme, USER, brief, 2)["id"])
        assert api.get(f"/approvals/{ids[0]}")["status"] == "drifted"
        path, body, owner = f"/approvals/{ids[0]}/{action}", {}, "performance"
    else:
        approved_strategy(acme)
        queued = api.post("/runs", {"project": "acme", "playbook": "mix.plan"})
        tools.as_worker("haven-performance", queued["kanban_task_id"])
        assert tools("haven_next")["step"] == "assume"
        tools("haven_submit", {"result": plan_answer()})
        run = tools.review(queued["run_id"])
        ids = run["reason"]["approval_ids"]
        path, body, owner = f"/approvals/{ids[0]}/{action}", {"comment": "예산 변경"}, "performance"

    _only_cmo()

    def snapshot():
        return ([api.get(f"/approvals/{key}") for key in ids], api.get("/inbox"), api.get("/projects/acme/runs"),
                read_log(), deepcopy(tools.board.cards))

    before = snapshot()
    assert f"없는 에이전트: {owner}" in api.post(path, body, status=404)["error"]
    assert snapshot() == before


def test_missing_owner_does_not_block_other_runs_or_cancellation(api, acme, board):
    approved_strategy(acme)
    good = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "새 캠페인"}})
    missing = api.post("/runs", {"project": "acme", "playbook": "mix.plan"})
    for run in (good, missing):
        board.close_card(run["kanban_task_id"], "외부 종료")
    _only_cmo()
    inbox = api.get("/inbox")["items"]
    assert {entry["ref"]["id"] for entry in inbox if entry["status"] == "interrupted"} == {good["run_id"], missing["run_id"]}
    assert api.get("/inbox")["items"] == inbox
    path = "/runs/" + missing["run_id"]
    assert "없는 에이전트: performance" in api.get(path, status=404)["error"]
    assert "없는 에이전트: performance" in api.post(path + "/resume", status=404)["error"]
    assert api.get("/inbox")["items"] == inbox
    resumed = api.post(f"/runs/{good['run_id']}/resume")
    assert resumed["status"] == "running" and board.cards[resumed["kanban_task_id"]]["assignee"] == "haven-cmo"
    assert api.post(path + "/cancel")["status"] == "cancelled"
    assert not api.get("/inbox")["items"]


def test_shared_approval_checks_both_modes_but_ignores_cancelled_runs(api, acme):
    approved_brief(acme)
    body = {"project": "acme", "playbook": "tracking.build", "origin": "routine", "args": {"items": ITEMS}}
    settings.save_global({"team_mode": "solo"})
    solo = api.post("/runs", body)
    settings.save_global({"team_mode": "team"})
    team = api.post("/runs", body)
    ids = solo["reason"]["approval_ids"]
    assert ids == team["reason"]["approval_ids"]
    _only_cmo()
    path = f"/approvals/{ids[0]}/approve"
    assert "없는 에이전트: performance" in api.post(path, status=404)["error"]
    assert api.get(f"/approvals/{ids[0]}")["status"] == "pending"
    api.post(f"/runs/{team['run_id']}/cancel")
    assert api.post(path)["run"]["run_id"] == solo["run_id"]


def test_recovery_if_owner_disappears_between_decision_and_notification(api, acme, tools):
    approved_strategy(acme)
    good = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "새 캠페인"}})
    tools.board.close_card(good["kanban_task_id"], "외부 종료")
    queued = api.post("/runs", {"project": "acme", "playbook": "mix.plan"})
    tools.as_worker("haven-performance", queued["kanban_task_id"])
    tools("haven_next")
    tools("haven_submit", {"result": plan_answer()})
    waiting = tools.review(queued["run_id"])
    approval, = waiting["reason"]["approval_ids"]
    cards.request_changes(acme, USER, approval, "예산 변경")
    _only_cmo()
    by_id = {entry["ref"]["id"]: entry for entry in api.get("/inbox")["items"]}
    assert by_id[good["run_id"]]["status"] == "interrupted"
    assert "없는 에이전트: performance" in by_id[queued["run_id"]]["reason"]["message"]
    assert api.get(f"/approvals/{approval}")["status"] == "rejected"
    assert api.post(f"/runs/{queued['run_id']}/cancel")["status"] == "cancelled"
