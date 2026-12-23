"""검수 도중 멈춘 처리가 같은 단계의 다음 시도에 끼어들지 못한다."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Event
from unittest.mock import patch

import pytest
from conftest import approved_brief, read_log
from test_review import DRAFT, PASS, REDO, USER, decide, open_review, to_review, worker

from haven_marketing.approvals import cards
from haven_marketing.runner import controls, engine, inbox
from haven_marketing.runner.reconcile import reconcile
from haven_marketing.state import index, layout, versions


def later(seconds):
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


@contextmanager
def paused(owner, name, action, *, after=False):
    """한 호출만 보류한다. 그 뒤의 다른 처리와 복구는 원래 경로를 그대로 쓴다."""
    entered, resume = Event(), Event()
    real = getattr(owner, name)

    def delay(*args, **kwargs):
        if entered.is_set():
            return real(*args, **kwargs)
        if after:
            result = real(*args, **kwargs)
        entered.set()
        assert resume.wait(20)
        return result if after else real(*args, **kwargs)

    with ThreadPoolExecutor(1) as pool, patch.object(owner, name, delay):
        future = pool.submit(action)
        try:
            assert entered.wait(5), name
            yield resume.set, future
        finally:
            resume.set()
        future.result(timeout=5)


def snapshot(acme, board, run):
    folder = layout.run_dir("acme", run["id"]) / "steps"
    return (read_log(), {p.name: p.read_bytes() for p in folder.glob("*.json")},
            cards.open_cards(acme), deepcopy(board.cards))


def resubmit(board, run, text):
    caller = worker(board, run["kanban_task_id"])
    assert engine.next_step("acme", run["id"], caller, board)["type"] == "judge"
    draft = dict(DRAFT, constraints=[text])
    assert engine.submit("acme", run["id"], draft, caller, board)["status"] == "reviewing"
    return engine.get("acme", run["id"])


def revise(acme, board, run):
    old, = cards.open_cards(acme)
    cards.request_changes(acme, USER, old["id"], "비교 문구 금지")
    controls.after_decision("acme", old["id"], board)
    return resubmit(board, run, "비교 문구 금지")


def finish(acme, board, run, version):
    index.reindex()
    reconcile(board, now=later(86400))
    item, = inbox.items()
    assert (item["tag"], item["run_id"], item["version"]) == ("approval", run["id"], version)
    approval = item["ref"]["id"]
    cards.approve(acme, USER, approval)
    assert controls.after_decision("acme", approval, board)["status"] == "succeeded"


@pytest.mark.parametrize("owner,name", [(cards, "create"), (controls, "_carry_on")])
def test_old_gate_and_continuation_cannot_claim_the_next_gate(acme, board, owner, name):
    run = to_review(board)
    with paused(owner, name, lambda: decide(board, run, "pass", PASS)) as (release, first):
        reconcile(board, now=later(61))
        newer = revise(acme, board, run)
        with paused(cards, "create", lambda: decide(board, newer, "pass", PASS)):
            before = snapshot(acme, board, run)
            # 대역의 작업자 칸은 하나다. 첫 세션이 정리하는 동안만 그 카드로 돌려놓는다.
            with patch.object(board, "worker_task", open_review(run)["task_id"]):
                release()
                first.result(timeout=5)
            # 검수 세션이 끝내는 자기 검수 카드 외에는 변화가 없어야 한다.
            before[-1][open_review(run)["task_id"]]["status"] = "done"
            assert snapshot(acme, board, run) == before
    finish(acme, board, run, 2)


@pytest.mark.parametrize("point", ["save_draft", "mark_checked"])
def test_late_save_cannot_publish_a_version_or_replace_the_step_output(acme, board, point):
    target = approved_brief(acme)
    queued = engine.start("brief.create", "acme", {"artifact_id": target, "request": "수정"}, engine.USER, board=board)
    rid = queued["run_id"]
    caller = worker(board, queued["kanban_task_id"])
    engine.next_step("acme", rid, caller, board)

    def submit():
        return engine.submit("acme", rid, dict(DRAFT, constraints=["첫 수정"]), caller, board)

    # mark_checked 반환 직후가 저장 단계의 write_output 직전이다.
    with paused(versions, point, submit, after=point == "mark_checked"):
        assert engine.next_step("acme", rid, caller, board)["status"] == "reviewing"
        run = engine.get("acme", rid)
        decide(board, run, "redo", REDO)
        newer = resubmit(board, run, "최종 수정")
        wanted = open_review(newer)["versions"][0]["version"]
        before = snapshot(acme, board, run)
    assert engine.read_output("acme", rid, "save")["output"]["version"] == wanted
    assert snapshot(acme, board, run) == before
    decide(board, newer, "pass", PASS)
    finish(acme, board, run, wanted)


def test_previous_save_cannot_write_during_the_next_save(acme, board):
    run = to_review(board)
    decide(board, run, "pass", PASS)
    approval, = cards.open_cards(acme)
    cards.request_changes(acme, USER, approval["id"], "첫 수정")
    controls.after_decision("acme", approval["id"], board)
    caller = worker(board, run["kanban_task_id"])
    rid = run["id"]
    engine.next_step("acme", rid, caller, board)
    with paused(versions, "save_draft", lambda: engine.submit("acme", rid, dict(DRAFT, constraints=["수정"]), caller, board)) as (release, first):
        assert engine.next_step("acme", rid, caller, board)["status"] == "reviewing"
        decide(board, engine.get("acme", rid), "redo", REDO)
        with paused(versions, "save_draft", lambda: resubmit(board, run, "새 수정")):
            before = snapshot(acme, board, run)
            release()
            first.result(timeout=5)
            assert snapshot(acme, board, run) == before


def test_judge_attempt_one_after_redo_refuses_the_previous_submit(acme, board):
    start = engine.start("brief.create", "acme", {"request": "기획"}, engine.USER, board=board)
    rid = start["run_id"]
    caller = worker(board, start["kanban_task_id"])
    engine.next_step("acme", rid, caller, board)

    def late():
        with pytest.raises(engine.RunError, match="haven_next"):
            engine.submit("acme", rid, DRAFT, caller, board)

    with paused(engine, "_judge_violations", late):
        engine.submit("acme", rid, dict(DRAFT, constraints=["먼저 확정"]), caller, board)
        run = engine.get("acme", rid)
        decide(board, run, "redo", REDO)
        before = snapshot(acme, board, run)
    assert snapshot(acme, board, run) == before
    assert open_review(resubmit(board, run, "새 판"))["round"] == 2


@pytest.mark.parametrize("forwarded", [False, True])
def test_superseded_gate_cannot_cancel_a_new_review_or_approval(api, acme, board, forwarded):
    from haven_marketing.runner import reconcile as recovery

    target = approved_brief(acme)

    def revise(text):
        run = to_review(board, args={"request": text, "artifact_id": target}, result=dict(DRAFT, constraints=[text]))
        decide(board, run, "pass", PASS)
        return run

    first = revise("두 번째 판")
    revise("세 번째 판")
    with paused(recovery, "cancel", lambda: reconcile(board)):
        assert api.post(f"/runs/{first['id']}/retry-step")["status"] == "running"
        newest = resubmit(board, first, "네 번째 판")
        if forwarded:
            decide(board, newest, "pass", PASS)
            reconcile(board)  # 세 번째 판의 대기는 정상적으로 취소한다.
        before = snapshot(acme, board, first)
    assert snapshot(acme, board, first) == before
    if not forwarded:
        decide(board, newest, "pass", PASS)
    finish(acme, board, first, 4)
