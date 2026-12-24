"""승인 결정·재시도·복구가 겹쳐도 다음 시도의 호출을 잃거나 취소하지 않는다."""
import subprocess
import sys
from unittest.mock import patch

import pytest
from conftest import PLUGIN_DIR
from test_review import PASS, REDO, decide, to_review
from test_review_attempts import finish, later, paused, resubmit

from haven_marketing.approvals import cards
from haven_marketing.runner import controls, engine, reconcile
from haven_marketing.state import index


def request_changes(api):
    item, = api.get("/inbox")["items"]
    assert item["tag"] == "approval"
    api.post(f"/approvals/{item['ref']['id']}/request-changes", {"comment": "문구 수정"})


def check_wake(acme, board, run, count):
    task = run["kanban_task_id"]
    for seconds in (61, 3600, 86400):
        index.reindex()
        reconcile.review_clock(board, now=later(seconds))
        reconcile.reconcile(board, now=later(seconds))
    assert board.calls.count(("release", task)) == count
    assert board.cards[task]["status"] == "ready"
    newer = resubmit(board, run, "다시 제출")
    decide(board, newer, "pass", PASS)
    finish(acme, board, run, count + 1)


def test_changes_before_gate_link_dispatch_the_attempt_that_applied_them(api, acme, board):
    run = to_review(board)
    with paused(cards, "create", lambda: decide(board, run, "pass", PASS), after=True):
        request_changes(api)
    assert board.cards[run["kanban_task_id"]]["status"] == "ready"
    check_wake(acme, board, run, 1)


def test_new_wake_survives_the_previous_attempt_holding_the_lock(api, acme, board):
    run = to_review(board)
    with patch.object(controls, "_carry_on", side_effect=RuntimeError("검수 직후 중단")):
        decide(board, run, "redo", REDO)
    with paused(board, "release_card", lambda: reconcile.reconcile(board, now=later(61)), after=True):
        newer = resubmit(board, run, "두 번째 판")
        decide(board, newer, "pass", PASS)
        request_changes(api)
        assert board.cards[run["kanban_task_id"]]["status"] == "triage"
    check_wake(acme, board, run, 2)


def test_process_exit_during_human_retry_preserves_the_dispatch(api, acme, board):
    run = to_review(board)
    with patch.object(board, "release_card", side_effect=RuntimeError("칸반 장애")):
        decide(board, run, "redo", REDO)
        reconcile.reconcile(board, now=later(61))
    item, = api.get("/inbox")["items"]
    assert item["tag"] == "input_needed" and "retry-step" in item["actions"]
    # 실제 별도 프로세스가 재시도를 기록한 뒤, 칸반에 해제를 전달하기 직전에 잠금과 함께 사라진다.
    child = subprocess.run([sys.executable, "-c", """
import os, sys
from haven_marketing.runner import controls

class Board:
    def card_status(self, task):
        return {"status": "blocked", "block_kind": "needs_input"}

    def release_card(self, task):
        os._exit(42)

controls.retry_step("acme", sys.argv[1], Board())
""", run["id"]], cwd=PLUGIN_DIR, timeout=20)
    assert child.returncode == 42
    check_wake(acme, board, run, 1)


def test_retry_interrupted_before_local_gate_open_never_wakes_a_worker(api, acme, board):
    run = to_review(board)
    with patch.object(cards, "create", side_effect=RuntimeError("일시 오류")):
        decide(board, run, "pass", PASS)
        reconcile.review_clock(board, now=later(61))
    item, = api.get("/inbox")["items"]
    assert item["tag"] == "input_needed"
    with patch.object(controls, "_carry_on", return_value={"status": "running"}):
        api.post(f"/runs/{run['id']}/retry-step")
    index.reindex()
    reconcile.review_clock(board, now=later(61))
    assert ("release", run["kanban_task_id"]) not in board.calls
    finish(acme, board, run, 1)


def test_failed_dispatch_after_early_changes_reaches_a_working_retry(api, acme, board):
    run = to_review(board)
    with patch.object(board, "release_card", side_effect=RuntimeError("칸반 장애")):
        with paused(cards, "create", lambda: decide(board, run, "pass", PASS), after=True):
            request_changes(api)
        index.reindex()
        reconcile.review_clock(board, now=later(61))
    item, = api.get("/inbox")["items"]
    assert item["tag"] == "input_needed" and "retry-step" in item["actions"]
    assert api.post(f"/runs/{run['id']}/retry-step")["status"] == "running"
    check_wake(acme, board, run, 1)


@pytest.mark.parametrize("action", ["resume", "retry_step", "skip_step"])
def test_recovery_dispatches_the_worker_without_executing_its_steps(acme, board, monkeypatch, action):
    from test_runner_engine import SYSTEM, Step, _fake, worker

    from haven_marketing.state import layout, lock

    calls = []

    def fetch(context):
        calls.append(context.ctx.actor)
        if action != "resume" and len(calls) == 1:
            raise RuntimeError("일시 장애")
        return {}

    def save(context):
        calls.append(context.ctx.actor)
        return {}

    _fake(monkeypatch, Step("fetch", "call", run=fetch, skippable=True), Step("save", "code", run=save))
    run = engine.start("test.flow", "acme", {}, SYSTEM, board=board)
    rid, task = run["run_id"], run["kanban_task_id"]
    if action == "resume":
        board.cards[task].update(status="blocked", block_kind=None)
        assert reconcile.reconcile(board)[0]["status"] == "interrupted"
    else:
        assert engine.next_step("acme", rid, worker(board, task), board)["status"] == "waiting_human"
    before = calls.copy()
    with lock.locked(layout.run_dir("acme", rid)):
        assert getattr(controls, action)("acme", rid, board)["status"] == "running"
    index.reindex()
    reconcile.review_clock(board, now=later(61))
    assert calls == before
    assert board.calls.count(("release", task)) == 1
    assert engine.next_step("acme", rid, worker(board, task), board)["status"] == "succeeded"
    assert calls == before + ["agent"] * (1 if action == "skip_step" else 2)


def test_recovery_interrupted_after_crossing_an_already_approved_gate(api, acme, board):
    run = to_review(board)
    create = cards.create
    open_gate = engine._open_gate

    def approve_before_link(*args, **kwargs):
        card = create(*args, **kwargs)
        api.post(f"/approvals/{card['id']}/approve")
        raise RuntimeError("승인 직후 응답 유실")

    def stop_after_gate(*args):
        open_gate(*args)
        raise SystemExit

    with patch.object(cards, "create", approve_before_link):
        decide(board, run, "pass", PASS)
    with patch.object(engine, "_open_gate", stop_after_gate), pytest.raises(SystemExit):
        reconcile.review_clock(board, now=later(61))
    index.reindex()
    reconcile.review_clock(board, now=later(61))
    assert engine.get("acme", run["id"])["status"] == "succeeded"
    assert ("release", run["kanban_task_id"]) not in board.calls
