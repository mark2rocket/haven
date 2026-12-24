"""검수 뒤의 잇기와 복구가 겹치거나 작업자를 부를 수 없는 경우."""
from unittest.mock import patch

import pytest
from conftest import BASE, approved_brief, read_log
from test_review import ITEMS, PASS, REDO, decide, to_review
from test_review_attempts import finish, later, paused, resubmit, revise, snapshot

from haven_marketing import roster
from haven_marketing.approvals import cards
from haven_marketing.runner import controls, engine
from haven_marketing.runner.reconcile import reconcile, review_clock
from haven_marketing.state import index, layout


@pytest.mark.parametrize("point", ["_carry_on", "release_card"])
def test_a_return_after_two_blocks_wakes_exactly_once(acme, board, point):
    run = to_review(board)
    decide(board, run, "pass", PASS)
    newer = revise(acme, board, run)
    task = run["kanban_task_id"]
    assert board.cards[task]["status"] == "triage"
    with patch.object(controls if point == "_carry_on" else board, point, side_effect=RuntimeError("일시 장애")):
        decide(board, newer, "redo", REDO)
    index.reindex()
    with patch.object(board, "release_card", wraps=board.release_card) as release:
        assert reconcile(board, now=later(30)) == []
        reconcile(board, now=later(61))
        index.reindex()
        reconcile(board, now=later(86400))
        release.assert_called_once_with(task)
    final = resubmit(board, run, "세 번째 판")
    assert final["review"]["redo_used"] == 1
    decide(board, final, "pass", PASS)
    finish(acme, board, run, 3)


def test_late_recovery_cannot_wake_the_next_review(acme, board):
    run = to_review(board)
    with patch.object(board, "release_card", side_effect=RuntimeError("일시 장애")):
        decide(board, run, "redo", REDO)
    with paused(controls, "_kick", lambda: reconcile(board, now=later(61))):
        reconcile(board, now=later(61))
        newer = resubmit(board, run, "다음 판")
        before = snapshot(acme, board, run)
    assert board.cards[run["kanban_task_id"]]["status"] != "ready"
    assert snapshot(acme, board, run) == before
    decide(board, newer, "pass", PASS)
    finish(acme, board, run, 2)


def test_persistent_release_failure_goes_to_inbox_and_retry_works(api, acme, board):
    run = to_review(board)
    with patch.object(board, "release_card", side_effect=RuntimeError("계속 장애")):
        decide(board, run, "redo", REDO)
        reconcile(board, now=later(61))
        item, = api.get("/inbox")["items"]
        assert item["tag"] == "input_needed" and "retry-step" in item["actions"]
        assert api.post(f"/runs/{run['id']}/retry-step")["status"] == "waiting_human"
    assert api.post(f"/runs/{run['id']}/retry-step")["status"] == "running"
    newer = resubmit(board, run, "복구")
    decide(board, newer, "pass", PASS)
    finish(acme, board, run, 2)


def test_missing_owner_cannot_hide_the_lapsed_review(api, acme, board):
    approved_brief(acme)
    run = to_review(board, playbook="tracking.build", args={"items": ITEMS}, profile="haven-performance")
    assert api.raw.delete(BASE + "/agents/performance").status_code == 404
    api.post("/agents/performance/disable", status=409)
    api.put("/settings", {"team_mode": "solo"})
    assert engine.get("acme", run["id"])["agent"] == "performance"
    path = layout.roster_file()
    original = path.read_bytes() if path.exists() else roster.packaged_roster_file().read_bytes()
    path.write_text("agents: [{id: cmo, profile: haven-cmo, name: CMO}]\n", encoding="utf-8")
    review_clock(board, now=later(601))
    index.reindex()
    reconcile(board, now=later(86400))
    closed, = [line for line in read_log() if line["action"] == "review.closed"]
    assert closed["detail"]["reason"]["kind"] == "timeout"
    items = api.get("/inbox")["items"]
    assert len(items) == 2 and all(i["tag"] == "approval" and i["run_id"] == run["id"] for i in items)
    path.write_bytes(original)
    for item in items:
        api.post(f"/approvals/{item['ref']['id']}/approve")
    assert engine.get("acme", run["id"])["status"] == "succeeded"


def test_release_in_progress_does_not_block_another_decision_or_inbox(api, acme, board):
    other = to_review(board)
    decide(board, other, "pass", PASS)
    approval, = cards.open_cards(acme)
    run = to_review(board)
    with patch.object(controls, "_carry_on", side_effect=RuntimeError("끊김")):
        decide(board, run, "redo", REDO)
    with paused(board, "release_card", lambda: reconcile(board, now=later(61))):
        reconcile(board, now=later(61))
        assert api.get("/inbox")["items"][0]["ref"]["id"] == approval["id"]
        assert api.post(f"/approvals/{approval['id']}/approve")["run"]["status"] == "succeeded"
        assert board.cards[run["kanban_task_id"]]["status"] == "blocked"
    assert board.calls.count(("release", run["kanban_task_id"])) == 1
    assert board.cards[run["kanban_task_id"]]["status"] == "ready"


def test_missing_return_owner_stays_actionable_until_restored(api, acme, board):
    from planning import approved_strategy, plan_answer
    from test_review import worker

    approved_strategy(acme)
    run = to_review(board, playbook="mix.plan", args={}, profile="haven-performance", result=plan_answer())
    path = layout.roster_file()
    path.write_text("agents: [{id: cmo, profile: haven-cmo, name: CMO}]\n", encoding="utf-8")
    decide(board, run, "redo", REDO)
    item, = api.get("/inbox")["items"]
    assert item["tag"] == "input_needed" and item["reason"]["kind"] == "error"
    assert "performance" in item["reason"]["message"] and "retry-step" in item["actions"]
    retry = f"/runs/{run['id']}/retry-step"
    assert api.post(retry)["status"] == "waiting_human"
    assert api.get("/inbox")["items"] == [item]
    path.unlink()
    assert api.post(retry)["status"] == "running"
    caller = worker(board, run["kanban_task_id"], "haven-performance")
    job = engine.next_step("acme", run["id"], caller, board)
    assert job["feedback"]["review_comment"] == REDO
    engine.submit("acme", run["id"], plan_answer(summary="수정"), caller, board)
    decide(board, engine.get("acme", run["id"]), "pass", PASS)
    finish(acme, board, run, 2)


def test_gate_error_retry_opens_the_correct_card_without_dispatch(api, acme, board):
    run = to_review(board)
    with patch.object(cards, "create", side_effect=RuntimeError("저장소 일시 오류")):
        decide(board, run, "pass", PASS)
        review_clock(board, now=later(61))
    item, = api.get("/inbox")["items"]
    assert item["tag"] == "input_needed" and item["reason"]["kind"] == "error"
    assert api.post(f"/runs/{run['id']}/retry-step")["reason"]["kind"] == "approval"
    assert ("release", run["kanban_task_id"]) not in board.calls
    finish(acme, board, run, 1)


def test_schema_13_replays_the_exact_attempt_for_running_review_and_gate(acme, board):
    running = engine.start("brief.create", "acme", {"request": "의뢰"}, engine.USER)
    reviewing = to_review(board)
    waiting = to_review(board)
    decide(board, waiting, "pass", PASS)
    ids = [running["run_id"], reviewing["id"], waiting["id"]]
    before = [engine.get("acme", rid) for rid in ids]
    lines = read_log()
    with acme.read() as db:
        db.execute("ALTER TABLE run DROP COLUMN attempt_seq")
        db.execute("ALTER TABLE run DROP COLUMN pending_review")
        db.execute("PRAGMA user_version=13")
    assert [engine.get("acme", rid) for rid in ids] == before
    for rid in ids:
        latest = max(line["seq"] for line in lines if line["run_id"] == rid and line["action"] in
                     ("run.updated", "step.updated", "task.linked"))
        assert controls.run_in_project("acme", rid)["attempt_seq"] == latest
    assert read_log() == lines
    assert engine.next_step("acme", ids[0], engine.USER)["type"] == "judge"
    assert decide(board, reviewing, "pass", PASS)["reason"]["kind"] == "approval"
    assert len(cards.open_cards(acme)) == 2


def test_lost_release_reply_is_reconciled_without_releasing_again(acme, board):
    run = to_review(board)
    task = run["kanban_task_id"]
    release = board.release_card

    def lost(task_id):
        assert release(task_id)
        raise RuntimeError("응답 유실")

    with patch.object(board, "release_card", lost):
        decide(board, run, "redo", REDO)
    index.reindex()
    review_clock(board, now=later(61))
    index.reindex()
    assert reconcile(board, now=later(86400)) == []
    assert board.calls.count(("release", task)) == 1
    assert board.cards[task]["status"] == "ready"
    assert controls.run_in_project("acme", run["id"])["pending_review"] is None
