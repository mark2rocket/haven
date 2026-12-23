"""CMO 검수(6단계)가 끝나지 못한 경우: 한도·포기·닫힘·검수자 없음·무인·취소, 늦은 판정과 카드 오류 뒤 잇기.
결과는 '의견 없음'과 까닭을 달고 사람에게 올라가고, 사람을 막지 않는다."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from conftest import approved_brief, read_log
from test_review import CMO, DRAFT, ITEMS, ORIGINAL, PASS, REDO, decide, open_review, reviewer, to_review, worker

from haven_marketing.approvals import cards
from haven_marketing.runner import controls, engine
from haven_marketing.runner.engine import Caller, RunError
from haven_marketing.runner.reconcile import reconcile
from haven_marketing.state import layout
from haven_marketing.state.workspace import StateError


def test_a_review_that_does_not_finish_in_time_goes_up_with_no_opinion_and_a_late_verdict_changes_nothing(acme, board):
    run = to_review(board)
    review = open_review(run)
    assert reconcile(board, now=datetime.now(timezone.utc) + timedelta(seconds=30)) == []  # 한도 전에는 그대로

    (moved,) = reconcile(board, now=datetime.now(timezone.utc) + timedelta(seconds=601))

    assert (moved["status"], moved["reason"]["kind"]) == ("waiting_human", "approval")
    lapsed = engine.get("acme", run["id"])["reviews"][0]
    assert (lapsed["status"], lapsed["outcome"], lapsed["verdict"], lapsed["comment"]) == ("lapsed", "forwarded", None, None)
    assert lapsed["close_reason"]["kind"] == "timeout" and board.cards[review["task_id"]]["status"] == "done"
    before = (read_log()[-1]["seq"], cards.open_cards(acme))
    with pytest.raises(RunError, match="이미 끝났다"):
        controls.decide_review("acme", review["id"], "redo", REDO,
                               Caller(actor="agent", agent="haven-cmo", worker_task=review["task_id"]), board)
    assert (read_log()[-1]["seq"], cards.open_cards(acme)) == before
    assert engine.get("acme", run["id"])["review"]["redo_used"] == 0


class _Later:
    """검수 모듈이 보는 지금을 한도 뒤로 옮긴다(조회 없이 시간만 흐른 것)."""

    def __init__(self, monkeypatch, seconds: int) -> None:
        from haven_marketing.runner import review as module

        real = module.datetime

        class Later(real):
            @classmethod
            def now(cls, tz=None):
                return real.now(tz) + timedelta(seconds=seconds)

        monkeypatch.setattr(module, "datetime", Later)


def test_a_verdict_after_the_limit_is_refused_even_if_nothing_read_in_between(acme, board, monkeypatch):
    run = to_review(board)
    found = open_review(run)
    caller = reviewer(board, run)
    _Later(monkeypatch, 601)
    with pytest.raises(RunError, match="이미 끝났다"):
        controls.decide_review("acme", found["id"], "redo", REDO, caller, board)
    after = engine.get("acme", run["id"])
    assert (after["status"], after["reason"]["kind"]) == ("waiting_human", "approval")
    assert (after["reviews"][0]["status"], after["reviews"][0]["close_reason"]["kind"], after["review"]["redo_used"]) == (
        "lapsed", "timeout", 0)
    assert board.cards[found["task_id"]]["status"] == "done"


def test_a_card_error_after_the_verdict_does_not_strand_the_run_and_reconcile_carries_a_stuck_one_on(acme, board, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("칸반 오류")

    run = to_review(board)
    with monkeypatch.context() as patched:
        patched.setattr(board, "complete_own_card", broken)
        assert decide(board, run, "pass", PASS)["status"] == "waiting_human"  # 카드 정리가 실패해도 게이트는 열린다
    lapsing = to_review(board)
    with monkeypatch.context() as patched:
        patched.setattr(board, "close_card", broken)
        (moved,) = reconcile(board, now=datetime.now(timezone.utc) + timedelta(seconds=601))
    assert moved["status"] == "waiting_human" and engine.get("acme", lapsing["id"])["reviews"][0]["status"] == "lapsed"
    # 판정을 기록한 뒤 잇기 전에 프로세스가 끝나 게이트 앞에 남은 실행: 끊김 판정이 다시 잇는다(모델을 부르지 않는다)
    stuck = to_review(board)
    with monkeypatch.context() as patched:
        patched.setattr(controls, "_carry_on", lambda *_args: engine.get("acme", stuck["id"]))
        decide(board, stuck, "pass", PASS)
    assert engine.get("acme", stuck["id"])["status"] == "running"
    assert reconcile(board, now=datetime.now(timezone.utc) + timedelta(seconds=30)) == []  # 막 이은 실행은 건드리지 않는다
    (carried,) = reconcile(board, now=datetime.now(timezone.utc) + timedelta(hours=1))
    assert (carried["status"], carried["reason"]["kind"]) == ("waiting_human", "approval")


def test_with_no_cmo_in_the_roster_the_result_goes_up_with_no_opinion(acme, board, monkeypatch):
    from haven_marketing import agents

    real = agents.find

    def find(agent_id):
        if agent_id == "cmo":
            raise StateError("로스터에 없는 에이전트: cmo")
        return real(agent_id)

    monkeypatch.setattr(agents, "find", find)
    monkeypatch.setattr(agents, "require_enabled", lambda agent_id: find(agent_id))
    approved_brief(acme)
    started = engine.start("tracking.build", "acme", {"items": ITEMS}, engine.USER, board=board)
    reply = engine.next_step("acme", started["run_id"], worker(board, started["kanban_task_id"], "haven-performance"), board)
    assert (reply["status"], reply["reason"]["kind"]) == ("waiting_human", "approval")
    (lapsed,) = engine.get("acme", started["run_id"])["reviews"]
    assert (lapsed["status"], lapsed["close_reason"]["kind"], lapsed["reviewer"]) == ("lapsed", "no_reviewer", None)


def test_a_review_card_given_up_or_closed_goes_up_with_no_opinion_at_once(acme, board):
    run = to_review(board)
    board.cards[open_review(run)["task_id"]].update(status="blocked", block_kind=None)  # Hermes가 검수 작업자를 포기했다
    (moved,) = reconcile(board)
    assert moved["status"] == "waiting_human"
    assert engine.get("acme", run["id"])["reviews"][0]["close_reason"]["kind"] == "worker_gave_up"


def test_with_the_cmo_turned_off_the_result_goes_up_with_no_opinion(acme, board, monkeypatch):
    from haven_marketing import agents

    def off(agent_id):
        raise StateError("담당 에이전트(cmo)가 꺼져 있다")

    queued = engine.start("brief.create", "acme", {"request": ORIGINAL}, CMO, board=board)
    caller = worker(board, queued["kanban_task_id"])
    engine.next_step("acme", queued["run_id"], caller, board)
    monkeypatch.setattr(agents, "require_enabled", off)
    up = engine.submit("acme", queued["run_id"], DRAFT, caller, board)
    assert up["status"] == "waiting_human"
    (item,) = engine.get("acme", queued["run_id"])["reviews"]
    assert (item["status"], item["close_reason"]["kind"], item["task_id"]) == ("lapsed", "no_reviewer", None)


def test_a_run_without_a_kanban_card_records_that_no_reviewer_was_started(acme):
    """설치 샘플·판단 없는 예약 실행: 카드도 모델 호출도 없다(AC14). 검수 의견 없음과 까닭을 사실대로 남긴다."""
    approved_brief(acme)
    waiting = engine.start("tracking.build", "acme", {"items": ITEMS}, Caller(actor="system"), origin="routine")
    assert waiting["status"] == "waiting_human" and waiting["kanban_task_id"] is None
    (item,) = engine.get("acme", waiting["run_id"])["reviews"]
    assert (item["status"], item["close_reason"]["kind"]) == ("lapsed", "unattended")
    assert "review_opened" not in [line["detail"].get("cause") for line in read_log() if line["action"] == "run.updated"]


def test_a_run_under_review_can_be_cancelled_and_its_review_card_closes(acme, board):
    run = to_review(board)
    review = open_review(run)
    done = controls.cancel("acme", run["id"], board)
    assert done["status"] == "cancelled" and board.cards[review["task_id"]]["status"] == "done"
    (item,) = engine.get("acme", run["id"])["reviews"]
    assert (item["status"], item["outcome"], item["close_reason"]["kind"]) == ("cancelled", None, "run_cancelled")


def test_review_seconds_has_a_floor_so_review_cannot_be_turned_off_and_a_bad_value_blocks_no_read(acme, board):
    from haven_marketing import settings

    path = layout.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    for value in (0, -1, 59, True, "600", 86_401, 10**15):
        path.write_text(json.dumps({"review_seconds": value}), encoding="utf-8")
        assert settings.review_seconds() == 600  # 끄는 값·잘못 적은 값은 기본값이다
    run = to_review(board)
    path.write_text(json.dumps({"review_seconds": 10**15}), encoding="utf-8")
    assert reconcile(board) == [] and engine.get("acme", run["id"])["status"] == "reviewing"  # 조회가 막히지 않는다
    for value in (60, 86_400):
        path.write_text(json.dumps({"review_seconds": value}), encoding="utf-8")
        assert settings.review_seconds() == value
