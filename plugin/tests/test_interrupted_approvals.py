"""승인 대기 중 칸반 카드가 닫힌 실행의 결정·재개(부록 C.4·C.5)."""
from copy import deepcopy

import pytest
from conftest import approved_brief, brief_data, read_log
from planning import approved_strategy, plan_answer
from test_assets import upload
from test_runner_engine import ITEMS

from haven_marketing.approvals import cards
from haven_marketing.state import index, layout, versions
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")


def close_at_gate(api, tools, book="mix.plan", **args):
    run = api.post("/runs", {"project": "acme", "playbook": book, "args": args})
    task = run["kanban_task_id"]
    tools.as_worker(tools.board.cards[task]["assignee"], task)
    waiting = tools("haven_next")
    if book == "mix.plan":
        assert waiting["step"] == "assume"
        waiting = tools("haven_submit", {"result": plan_answer()})
    if waiting["status"] == "reviewing":  # CMO 검수(6단계)를 그대로 올림으로 지나 게이트에 닿는다
        waiting = tools.review(run["run_id"])
    assert waiting["reason"]["kind"] == "approval"
    tools.board.close_card(task, "외부 종료")
    return waiting


def remove_specialists():
    layout.roster_file().write_text("agents: [{id: cmo, profile: haven-cmo, name: CMO}]\n", encoding="utf-8")


def refuse_without_changes(api, board, ids, path, body, owner="performance"):
    def snapshot():
        return ([api.get(f"/approvals/{key}") for key in ids], api.get("/projects/acme/runs"), read_log(), deepcopy(board.cards))

    before = snapshot()
    assert f"없는 에이전트: {owner}" in api.post(path, body, status=404)["error"]
    assert snapshot() == before


@pytest.mark.parametrize("action", ["approve", "request-changes"])
@pytest.mark.parametrize("mode", ["team", "solo"])
def test_decision_refused_before_and_after_inbox_and_reindex(api, acme, tools, action, mode):
    approved_strategy(acme)
    waiting = close_at_gate(api, tools)
    ids = waiting["reason"]["approval_ids"]
    path = f"/approvals/{ids[0]}/{action}"
    remove_specialists()
    api.put("/settings", {"team_mode": mode})
    refuse_without_changes(api, tools.board, ids, path, {"comment": "예산 변경"})
    inbox = api.get("/inbox")["items"]
    assert any(item["status"] == "interrupted" for item in inbox)
    index.reindex()
    refuse_without_changes(api, tools.board, ids, path, {"comment": "예산 변경"})
    assert api.get("/inbox")["items"] == inbox
    assert next(item for item in inbox if item["tag"] == "approval")["run_id"] == waiting["run_id"]
    layout.roster_file().unlink()
    decision = api.post(path, {"comment": "예산 변경"})
    assert decision["run"]["status"] == "interrupted"
    resumed = api.post(f"/runs/{waiting['run_id']}/resume")
    if action == "approve":
        assert resumed["status"] == "succeeded" and len(tools.board.cards) == 2  # 실행 카드와 검수 카드뿐, 새 카드 없음
    else:
        task = resumed["kanban_task_id"]
        assert task != waiting["kanban_task_id"] and tools.board.cards[task]["assignee"] == "haven-performance"
        tools.as_worker("haven-performance", task)
        judge = tools("haven_next")
        assert judge["step"] == "assume" and judge["feedback"]["comment"] == "예산 변경"
        assert tools("haven_submit", {"result": plan_answer(summary="검색보다 도달을 중시한다")})["status"] == "reviewing"
        rewritten = tools.review(waiting["run_id"])
        new_id, = rewritten["reason"]["approval_ids"]
        assert new_id != ids[0] and api.post(f"/approvals/{new_id}/approve")["run"]["status"] == "succeeded"


def test_worker_resumes_rewrite_with_comment(api, acme, tools):
    approved_strategy(acme)
    waiting = close_at_gate(api, tools)
    api.get("/inbox")
    approval, = waiting["reason"]["approval_ids"]
    api.post(f"/approvals/{approval}/request-changes", {"comment": "비중 수정"})
    task = waiting["kanban_task_id"]
    tools.board.cards[task]["status"] = "ready"
    tools.as_worker("haven-performance", task)
    judge = tools("haven_next")
    assert judge["step"] == "assume" and judge["feedback"]["comment"] == "비중 수정"


def test_interrupted_batch_keeps_all_cards_and_partial_approval(api, acme, tools):
    source = upload(api)
    waiting = close_at_gate(api, tools, "asset.import", source_ids=[source, source])
    a, b = waiting["reason"]["approval_ids"]
    batch = api.get(f"/approvals/{a}")["batch_id"]
    path = f"/approvals/batch/{batch}/approve"
    api.get("/inbox")
    remove_specialists()
    for ids in [[b], [a, b]]:
        refuse_without_changes(api, tools.board, [a, b], path, {"approval_ids": ids}, "content")
    layout.roster_file().unlink()
    api.post(path, {"approval_ids": [a]})
    resumed = api.post(f"/runs/{waiting['run_id']}/resume")
    assert resumed["status"] == "waiting_human"
    assert [item["ref"]["id"] for item in api.get("/inbox")["items"]] == [b]
    api.post(path, {"approval_ids": [b]})
    assert api.get(f"/runs/{waiting['run_id']}")["status"] == "succeeded"


def test_drifted_card_still_checks_interrupted_owner_until_cancelled(api, acme, tools):
    brief = approved_brief(acme)
    waiting = close_at_gate(api, tools, "tracking.build", items=ITEMS)
    api.get("/inbox")
    versions.save_draft(acme, USER, artifact_type="brief", artifact_id=brief,
                        data=brief_data(period={"start": "2027-01-01", "end": "2027-01-31"}))
    versions.mark_checked(acme, USER, brief, 2)
    cards.approve(acme, USER, cards.create(acme, USER, brief, 2)["id"])
    ids = waiting["reason"]["approval_ids"]
    assert api.get(f"/approvals/{ids[1]}")["status"] == "drifted"
    path = f"/approvals/{ids[1]}/approve-drifted"
    remove_specialists()
    refuse_without_changes(api, tools.board, ids, path, {})
    api.post(f"/runs/{waiting['run_id']}/cancel")
    assert api.post(path)["status"] == "approved"


def test_shared_gate_checks_interrupted_run_alongside_active_run(api, acme, tools):
    approved_brief(acme)
    waiting = close_at_gate(api, tools, "tracking.build", items=ITEMS)
    api.get("/inbox")
    api.put("/settings", {"team_mode": "solo"})
    solo = api.post("/runs", {"project": "acme", "playbook": "tracking.build", "origin": "routine", "args": {"items": ITEMS}})
    ids = solo["reason"]["approval_ids"]
    assert ids == waiting["reason"]["approval_ids"]
    remove_specialists()
    path = f"/approvals/{ids[0]}/approve"
    refuse_without_changes(api, tools.board, ids, path, {})
    api.post(f"/runs/{waiting['run_id']}/cancel")
    assert api.post(path)["run"]["run_id"] == solo["run_id"]


def test_interrupted_gate_without_judge_restores_changes_as_user_input(api, acme, tools):
    approved_brief(acme)
    api.put("/settings", {"team_mode": "solo"})
    waiting = close_at_gate(api, tools, "tracking.build", items=ITEMS)
    api.put("/settings", {"team_mode": "team"})
    api.get("/inbox")
    approval = waiting["reason"]["approval_ids"][1]
    api.post(f"/approvals/{approval}/request-changes", {"comment": "매체명 수정"})
    index.reindex()
    resumed = api.post(f"/runs/{waiting['run_id']}/resume")
    assert tools.board.cards[resumed["kanban_task_id"]]["assignee"] == "haven-cmo"
    assert resumed["reason"]["kind"] == "changes_requested" and resumed["reason"]["comment"] == "매체명 수정"
    assert any(item["tag"] == "input_needed" and item["status"] == "waiting_human" for item in api.get("/inbox")["items"])


def test_superseded_gate_cancels_interrupted_run(api, acme, tools):
    approved_brief(acme)
    waiting = close_at_gate(api, tools, "tracking.build", items=ITEMS)
    api.get("/inbox")
    api.post("/runs", {"project": "acme", "playbook": "tracking.build", "origin": "routine", "args": {"items": ITEMS[:2]}})
    old = api.get(f"/runs/{waiting['run_id']}")
    assert old["status"] == "cancelled" and old["reason"]["kind"] == "card_superseded"
