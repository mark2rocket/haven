"""어떤 전이에서 왔든 판단할 작업자가 사라진 실행을 한 번만 살린다."""
from unittest.mock import patch

import pytest
from conftest import read_log
from test_review import DRAFT, PASS, decide, to_review, worker
from test_review_attempts import finish, later, paused, snapshot

from haven_marketing.runner import controls, engine, inbox
from haven_marketing.runner.reconcile import reconcile, review_clock
from haven_marketing.state import index


def stranded(board, status):
    # 검수·승인·재시도 경로를 전혀 거치지 않은 판단 단계에서 마지막 카드 상태만 바꾼다.
    start = engine.start("brief.create", "acme", {"request": "새 브리프"}, engine.USER, board=board)
    rid, task = start["run_id"], start["kanban_task_id"]
    assert engine.next_step("acme", rid, worker(board, task), board)["type"] == "judge"
    if status is None:
        # 대역은 카드 수로 새 ID를 정한다. 복구할 때 옛 ID를 재사용하지 않게 한다.
        board.cards["other"] = board.cards.pop(task)
    else:
        board.cards[task].update(status=status, block_kind="needs_input")
    index.reindex()
    run = controls.run_in_project("acme", rid)
    assert run["status"] == "running" and run["pending_review"] is None and inbox.items() == []
    return run


def complete(acme, board, run):
    rid = run["id"]
    task = engine.get("acme", rid)["kanban_task_id"]
    if run["kanban_task_id"] not in board.cards:
        assert task != run["kanban_task_id"]
    assert board.cards[task]["status"] == "ready"
    caller = worker(board, task)
    assert engine.next_step("acme", rid, caller, board)["type"] == "judge"
    assert engine.submit("acme", rid, DRAFT, caller, board)["status"] == "reviewing"
    decide(board, engine.get("acme", rid), "pass", PASS)
    finish(acme, board, run, 1)


def retry(api, run):
    item, = api.get("/inbox")["items"]
    assert (item["tag"], item["reason"]["kind"]) == ("input_needed", "error")
    assert "retry-step" in item["actions"]
    assert api.post(f"/runs/{run['id']}/retry-step")["status"] == "running"


@pytest.mark.parametrize("status", ["blocked", "triage", None])
def test_an_idle_judge_is_dispatched_once_without_a_pending_marker(acme, board, status):
    run = stranded(board, status)
    before = snapshot(acme, board, run)
    assert reconcile(board, now=later(590)) == []
    assert snapshot(acme, board, run) == before
    reconcile(board, now=later(601))
    index.reindex()
    review_clock(board, now=later(3600))
    reconcile(board, now=later(86400))
    assert [call[0] for call in board.calls] == ["create", "create" if status is None else "release"]
    complete(acme, board, run)


@pytest.mark.parametrize("status", ["blocked", "triage", None])
def test_failed_dispatch_appears_in_inbox_and_retry_completes(api, acme, board, status):
    run = stranded(board, status)
    action = "create_card" if status is None else "release_card"
    with patch.object(board, action, side_effect=RuntimeError("일시 장애")) as wake:
        review_clock(board, now=later(601))
        index.reindex()
        reconcile(board, now=later(86400))
        wake.assert_called_once()
    retry(api, run)
    complete(acme, board, run)


def test_repeated_block_on_same_step_requires_people_even_after_replay(api, acme, board):
    run = stranded(board, "blocked")
    task = run["kanban_task_id"]
    reconcile(board, now=later(601))
    assert board.cards[task]["status"] == "ready"
    board.cards[task].update(status="triage", block_kind="needs_input")
    index.reindex()
    reconcile(board, now=later(3600))
    assert board.calls.count(("release", task)) == 1
    retry(api, run)
    complete(acme, board, run)


def test_overlap_and_late_wake_cannot_touch_a_new_review(acme, board):
    run = stranded(board, "triage")
    task = run["kanban_task_id"]
    with paused(board, "release_card", lambda: reconcile(board, now=later(601)), after=True):
        caller = worker(board, task)
        engine.submit("acme", run["id"], DRAFT, caller, board)
        before = snapshot(acme, board, run)
    assert snapshot(acme, board, run) == before
    assert board.calls.count(("release", task)) == 1
    assert engine.get("acme", run["id"])["status"] == "reviewing"


def test_stale_snapshot_does_not_touch_a_new_worker_or_human_turn(acme, board):
    run = stranded(board, "blocked")
    task = run["kanban_task_id"]
    with paused(board, "card_status", lambda: reconcile(board, now=later(601)), after=True):
        board.cards[task].update(status="running", block_kind=None, heartbeat_at=later(600).isoformat())
    review_clock(board, now=later(605))
    assert reconcile(board, now=later(605)) == []
    assert board.calls == [("create", task, "haven-cmo")]
    board.cards[task]["status"] = "ready"
    assert reconcile(board, now=later(86400)) == []
    waiting = to_review(board)
    decide(board, waiting, "pass", PASS)
    before = snapshot(acme, board, waiting)
    review_clock(board, now=later(86400))
    reconcile(board, now=later(86400))
    assert snapshot(acme, board, waiting) == before


def test_open_review_protects_even_an_inconsistent_running_judge(acme, board):
    run = stranded(board, "blocked")
    with acme.write(engine.USER.ctx(run)) as tx:
        tx.emit("review.opened", {"kind": "review", "id": "rev_open"}, detail={
            "run_id": run["id"], "versions": [{"artifact_id": "art_previous", "version": 1}],
            "reviewer": "haven-cmo", "task_id": "t_review"})
    before = read_log()
    reconcile(board, now=later(86400))
    review_clock(board, now=later(86400))
    assert read_log() == before
    assert board.cards[run["kanban_task_id"]]["status"] == "blocked"


def test_parallel_recovery_does_not_release_twice(acme, board):
    run = stranded(board, "triage")
    with paused(board, "release_card", lambda: reconcile(board, now=later(601))):
        assert review_clock(board, now=later(602)) == []
        assert reconcile(board, now=later(602)) == []
    assert board.calls.count(("release", run["kanban_task_id"])) == 1
    complete(acme, board, run)


def test_success_reply_without_a_worker_goes_to_inbox(api, acme, board):
    run = stranded(board, "blocked")
    with patch.object(board, "release_card", return_value=True) as release:
        reconcile(board, now=later(601))
        release.assert_called_once()
    retry(api, run)
    complete(acme, board, run)


def test_lost_release_response_does_not_stop_the_worker(acme, board):
    run = stranded(board, "triage")
    release = board.release_card

    def lost(task):
        assert release(task)
        board.claim(task)
        raise RuntimeError("해제 후 응답 유실")

    with patch.object(board, "release_card", lost):
        reconcile(board, now=later(601))
    assert inbox.items() == []
    assert engine.get("acme", run["id"])["status"] == "running"
    assert board.calls.count(("release", run["kanban_task_id"])) == 1
