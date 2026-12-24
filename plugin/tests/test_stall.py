"""정체 판정(부록 C.1, AC12): 기척이 없으면 한 번 다시 시키고, 그래도 그대로면 인박스에 `stalled` 로 올린다."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from conftest import delete_index, dump_index, pass_review, read_log

from haven_marketing import playbooks, settings
from haven_marketing.runner import controls, engine, inbox
from haven_marketing.runner.engine import Caller, RunError
from haven_marketing.runner.playbook import Playbook, Step
from haven_marketing.runner.reconcile import reconcile
from haven_marketing.runner.records import move_run, run_in
from haven_marketing.state import index, layout
from haven_marketing.state.transitions import STALL_SECONDS
from haven_marketing.state.workspace import Workspace

CMO = Caller(actor="agent", agent="haven-cmo")
MINUTE = timedelta(minutes=1)


def later(minutes: float) -> datetime:
    return datetime.now(timezone.utc) + minutes * MINUTE


def working(board, **args) -> tuple[dict, Caller]:
    """작업자가 judge 단계(브리프 초안)를 받아 쥐고 있는 실행."""
    started = engine.start("brief.create", "acme", {"request": "가을 캠페인", **args}, CMO, board=board)
    board.claim(started["kanban_task_id"])
    caller = Caller(actor="agent", agent="haven-cmo", worker_task=started["kanban_task_id"])
    engine.next_step("acme", started["run_id"], caller, board)
    return started, caller


def stalls() -> list[tuple]:
    return [(line["detail"]["stage"], line["detail"]["step_type"], line["detail"]["stall_retry_done"], line["actor"])
            for line in read_log() if line["action"] == "task.stalled"]


def test_the_thresholds_are_the_appendix_ones_and_can_be_changed_in_settings(home):
    from appendix import section

    assert STALL_SECONDS == {"code": 120, "call": 300, "judge": 600} == settings.stall_seconds()
    assert "정체 임계치(단계 유형별 무응답): `code` 2분, `call` 5분, `judge` 10분." in section("### C.1")
    layout.settings_file().parent.mkdir(parents=True, exist_ok=True)
    layout.settings_file().write_text(json.dumps({"stall_seconds": {"judge": 30}}), encoding="utf-8")
    assert settings.stall_seconds() == {"code": 120, "call": 300, "judge": 30}
    for bad in ({"judge": 0}, {"judge": "10"}, {"gate": 5}, {"judge": True}, [10]):
        layout.settings_file().write_text(json.dumps({"stall_seconds": bad}), encoding="utf-8")
        with pytest.raises(ValueError):
            settings.stall_seconds()


def test_a_silent_step_is_retried_once_and_then_handed_to_the_person(acme, board):
    """AC12: 정체하면 한 번 다시 시키고, 다시 시킨 뒤에도 그대로면 인박스에 정체 카드가 생긴다."""
    started, _ = working(board)
    task_id = started["kanban_task_id"]

    assert reconcile(board, now=later(9)) == [] and stalls() == []  # 아직 임계치(judge 10분) 안이다

    (first,) = reconcile(board, now=later(11))
    assert (first["run_id"], first["status"], first["stalled"]) == (started["run_id"], "running", {"step": "draft", "retried": False})
    assert stalls() == [("draft", "judge", False, "system")]
    assert ("reclaim", task_id) in board.calls and board.cards[task_id]["status"] == "ready"  # 작업자를 끝내고 다시 줄 세운다
    assert inbox.items("acme") == []  # 다시 시키는 동안은 사람의 차례가 아니다
    assert reconcile(board, now=later(60)) == []  # 새 작업자가 뜨기 전에는(카드 ready) 재지 않는다

    board.claim(task_id)  # 디스패처가 새 작업자를 띄웠고, 그 작업자도 응답이 없다
    (second,) = reconcile(board, now=later(11))
    assert second["stalled"] == {"step": "draft", "retried": True}
    assert stalls() == [("draft", "judge", False, "system"), ("draft", "judge", True, "system")]
    assert board.calls.count(("reclaim", task_id)) == 1, "자동 재시도는 한 번뿐이다"
    assert engine.get("acme", started["run_id"])["status"] == "running"

    (item,) = inbox.items("acme")
    assert (item["tag"], item["ref"], item["status"], item["step"], item["reason"]) == (
        "stalled", {"kind": "run", "id": started["run_id"]}, "running", "draft", None)
    assert item["actions"] == ["retry-step", "cancel"] and item["stall"] == {"step_type": "judge", "threshold_seconds": 600}
    assert item["since"] == read_log()[-2]["detail"]["stalled_since"] == read_log()[-1]["detail"]["stalled_since"]
    assert reconcile(board, now=later(600)) == [] and len(stalls()) == 2  # 사람을 기다리는 동안 줄을 더 남기지 않는다


@pytest.mark.parametrize("failure", ["refused", "raises"])
def test_a_retry_that_could_not_be_started_goes_straight_to_the_person(acme, board, monkeypatch, failure):
    """검토 사소 3: 카드를 다시 줄 세우지 못했는데 "한 번 다시 시켰다"고만 적어 두면 다음 판정까지 아무도 모른다."""
    started, _ = working(board)

    def reclaim(task_id, reason):
        if failure == "raises":
            raise RuntimeError("kanban.db 가 잠겨 있다")
        return False

    monkeypatch.setattr(board, "reclaim_card", reclaim)

    (reply,) = reconcile(board, now=later(11))

    assert reply["stalled"] == {"step": "draft", "retried": True}
    assert [done for _, _, done, _ in stalls()] == [False, True]
    (item,) = inbox.items("acme")
    assert (item["tag"], item["ref"]["id"], item["actions"]) == ("stalled", started["run_id"], ["retry-step", "cancel"])
    assert reconcile(board, now=later(60)) == [] and len(stalls()) == 2


def test_a_sign_of_life_restarts_the_clock(acme, board, hermes, tools, fake_cdp):
    """오래 걸리는 단계는 정체가 아니다: 그 실행의 로그 줄과 Hermes 카드의 하트비트가 기척이다."""
    started, _ = working(board)
    task_id = started["kanban_task_id"]
    board.cards[task_id]["heartbeat_at"] = later(8).isoformat()  # 작업자가 8분 뒤에도 모델과 주고받고 있다
    assert reconcile(board, now=later(15)) == []
    (stalled,) = reconcile(board, now=later(19))
    assert stalled["stalled"]["retried"] is False

    # 그 실행의 작업자가 도구를 부르면(거부되더라도 실행이 실린 줄이 남는다) 그때부터 다시 잰다.
    board.claim(task_id)
    board.cards[task_id]["heartbeat_at"] = None  # 새 작업자다
    hermes.profile, hermes.worker_task = "haven-cmo", task_id
    tools("haven_research_open", {"project": "acme", "url": "https://example.com/"}, session="w2")
    seen = engine.get("acme", started["run_id"])["active_at"]
    assert seen == [line for line in read_log() if line["action"] == "tool.denied"][-1]["ts"]
    assert reconcile(board, now=datetime.fromisoformat(seen) + 9 * MINUTE) == []
    assert len(reconcile(board, now=datetime.fromisoformat(seen) + 11 * MINUTE)) == 1


def test_the_time_a_retried_card_waits_for_a_new_worker_is_not_silence(acme, board):
    """다시 줄 선 카드가 작업자를 기다린 시간은 무응답이 아니다: 새 작업자가 카드를 잡은 때부터 다시 잰다."""
    started, _ = working(board)
    task_id = started["kanban_task_id"]
    reconcile(board, now=later(11))  # 한 번 다시 시켰다: 카드는 ready
    board.claim(task_id)
    board.cards[task_id]["claimed_at"] = later(55).isoformat()  # 55분 뒤에야 새 작업자가 떴다
    assert reconcile(board, now=later(60)) == [] and len(stalls()) == 1
    assert reconcile(board, now=later(66))[0]["stalled"] == {"step": "draft", "retried": True}


def test_progress_clears_the_stall_so_the_next_step_gets_its_own_retry(acme, board):
    started, caller = working(board)
    task_id = started["kanban_task_id"]
    reconcile(board, now=later(11))
    board.claim(task_id)

    draft = {"goal": {"statement": "전환을 늘린다"}, "period": {"start": "2026-12-15", "end": "2027-01-15"},
             "budget": {"amount": 30000000, "currency": "KRW"}, "market": "KR", "constraints": []}
    assert engine.submit("acme", started["run_id"], draft, caller, board)["status"] == "reviewing"  # 새 작업자가 결과를 냈다
    waiting = pass_review("acme", started["run_id"], board)

    assert waiting["status"] == "waiting_human"
    assert dump_index()["task_extra"][0][-2:] == (None, 0), "실행이 움직이면 정체 기록이 지워진다"
    assert [item["tag"] for item in inbox.items("acme")] == ["approval"]
    assert reconcile(board, now=later(600)) == []  # 사람을 기다리는 실행은 정체가 아니다


def test_a_stalled_run_can_be_retried_or_cancelled_by_the_person(acme, board):
    started, caller = working(board)
    task_id = started["kanban_task_id"]
    with pytest.raises(RunError, match="재시도할 수 있는 상태가 아니다"):
        controls.retry_step("acme", started["run_id"], board)  # 멀쩡히 도는 실행은 다시 시키지 못한다
    reconcile(board, now=later(11))
    board.claim(task_id)
    reconcile(board, now=later(11))

    retried = controls.retry_step("acme", started["run_id"], board)

    assert (retried["status"], retried["step"]) == ("running", "draft")
    assert board.calls.count(("reclaim", task_id)) == 2 and board.cards[task_id]["status"] == "ready"
    assert inbox.items("acme") == []
    causes = [line["detail"]["cause"] for line in read_log() if line["action"] == "run.updated"]
    assert causes[-1] == "retried" and read_log()[-1]["actor"] == "user"
    board.claim(task_id)
    again = engine.next_step("acme", started["run_id"], caller, board)
    assert (again["type"], again["attempt"]) == ("judge", 1)  # 새 예산으로 다시 연다

    # 다시 정체하면 자동 재시도부터 다시 한다.
    assert reconcile(board, now=later(11))[0]["stalled"] == {"step": "draft", "retried": False}
    board.claim(task_id)
    reconcile(board, now=later(11))
    cancelled = controls.cancel("acme", started["run_id"], board)
    assert cancelled["status"] == "cancelled" and board.cards[task_id]["status"] == "done" and inbox.items("acme") == []


def test_a_stalled_step_is_skipped_only_when_it_is_skippable(acme, board, monkeypatch):
    calls = []
    steps = (Step("fetch", "call", run=lambda context: calls.append("fetch") or {}, skippable=True),
             Step("strict", "code", run=lambda context: calls.append("strict") or {}))
    playbook = Playbook(id="test.flow", version="1", title="시험", agent="content", produces=(), requires=(),
                        args_schema={"type": "object"}, steps=steps)
    monkeypatch.setattr(playbooks, "find", lambda playbook_id: playbook)
    started = engine.start("test.flow", "acme", {}, Caller(actor="user"), board=board)
    task_id = started["kanban_task_id"]
    board.claim(task_id)
    # 작업자가 첫 단계를 돌리다가 멈춘 것을 흉내 낸다: 실행은 running, 단계는 끝나지 않았다.
    with Workspace("acme").write(Caller(actor="agent", agent="haven-content").ctx({"id": started["run_id"], "origin": "user"})) as tx:
        move_run(tx, run_in(tx.db, "acme", started["run_id"]), "started", step="fetch")

    assert reconcile(board, now=later(4)) == []  # call 단계의 임계치는 5분이다
    reconcile(board, now=later(6))
    board.claim(task_id)
    reconcile(board, now=later(6))
    (item,) = inbox.items("acme")
    assert (item["tag"], item["actions"], item["stall"]["step_type"]) == ("stalled", ["retry-step", "skip-step", "cancel"], "call")

    skipped = controls.skip_step("acme", started["run_id"], board)
    assert (skipped["status"], skipped["step"]) == ("running", "strict")
    assert engine.get("acme", started["run_id"])["steps"][0]["status"] == "skipped" and calls == []
    assert board.cards[task_id]["status"] == "ready" and inbox.items("acme") == []

    board.claim(task_id)
    reconcile(board, now=later(3))
    board.claim(task_id)
    reconcile(board, now=later(3))  # code 단계(2분)에서 다시 정체했다
    assert inbox.items("acme")[0]["actions"] == ["retry-step", "cancel"]
    with pytest.raises(RunError, match="건너뛸 수 없다"):
        controls.skip_step("acme", started["run_id"], board)


def test_runs_without_a_card_or_without_a_running_card_are_not_judged_stalled(acme, board):
    started = engine.start("brief.create", "acme", {"request": "가을 캠페인"}, CMO, board=board)
    assert reconcile(board, now=later(600)) == []  # 아직 줄 서 있는 카드(ready): 디스패처의 몫이다
    cardless = engine.start("brief.create", "acme", {"request": "봄 캠페인"}, CMO)
    (lost,) = reconcile(board, now=later(11))
    assert (lost["run_id"], lost["status"], lost["reason"]["kind"]) == (cardless["run_id"], "interrupted", "no_progress")
    assert stalls() == [] and engine.get("acme", started["run_id"])["status"] == "queued"


def test_the_stall_record_is_rebuilt_from_the_log(acme, board):
    started, _ = working(board)
    reconcile(board, now=later(11))
    board.claim(started["kanban_task_id"])
    reconcile(board, now=later(11))
    before = dump_index()
    assert before["task_extra"][0][-1] == 1 and before["task_extra"][0][-2]

    delete_index()
    index.reindex()
    assert dump_index() == before
    assert inbox.items("acme")[0]["tag"] == "stalled"


def test_a_heartbeat_during_the_stall_check_prevents_reclaim(acme, board, monkeypatch):
    started, _ = working(board)
    task_id = started["kanban_task_id"]
    now = later(11)
    read = board.card_status
    calls = 0

    def status(card_id):
        nonlocal calls
        calls += 1
        result = dict(read(card_id))
        if calls == 2:
            board.cards[card_id]["heartbeat_at"] = now.isoformat()
        return result

    monkeypatch.setattr(board, "card_status", status)
    assert reconcile(board, now=now) == [] and not stalls()
    assert ("reclaim", task_id) not in board.calls
