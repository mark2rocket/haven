"""실행기(부록 C.4): 단계 4종, 재시도 예산, 게이트와 승인, 재개·재시도·건너뛰기·취소, 칸반과 맞춰 보기."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from conftest import approved_brief, brief_data, delete_index, dump_index, pass_review, read_log

from haven_marketing import playbooks
from haven_marketing.approvals import cards
from haven_marketing.contracts import changes
from haven_marketing.runner import controls, engine, inbox
from haven_marketing.runner.engine import Caller, RunError
from haven_marketing.runner.playbook import Playbook, Step, StepFailed, Transient
from haven_marketing.runner.reconcile import reconcile
from haven_marketing.state import index, versions
from haven_marketing.state.workspace import Ctx, StateError

USER = Ctx(actor="user")
CMO = Caller(actor="agent", agent="haven-cmo")
PERFORMANCE_AGENT = Caller(actor="agent", agent="haven-performance")
SYSTEM = Caller(actor="system")
DRAFT = {key: value for key, value in brief_data().items() if key not in ("schema_version", "playbook_version")}
ITEMS = [
    {"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"},
     "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"},
    {"level": "campaign", "tokens": {"brand": "acme", "channel": "google", "objective": "traffic", "date": "261215"},
     "landing_url": "https://acme.example/fall?ref=search", "utm_source": "google", "utm_medium": "cpc"},
    {"level": "ad_set", "tokens": {"audience": "women30", "placement": "feed", "date": "261215"}},
]


def worker(board, task_id, agent="haven-performance") -> Caller:
    board.claim(task_id)
    return Caller(actor="agent", agent=agent, worker_task=task_id)


def approve(acme, reply, board=None) -> dict:
    """그 실행이 기다리는 카드를 모두 승인하고 마지막 결과를 돌려준다."""
    for approval_id in reply["reason"]["approval_ids"]:
        cards.approve(acme, USER, approval_id)
        result = controls.after_decision("acme", approval_id, board)
    return result


# ---- 줄기: 브리프, 추적 표 ----


def test_brief_create_runs_judge_then_code_and_stops_at_the_gate_until_approved(acme):
    opened = engine.start("brief.create", "acme", {"request": "가을 신제품 전환 캠페인. 12/15~1/15, 3천만 원. 할인 문구 금지."}, CMO)
    assert (opened["status"], opened["step"], opened["type"], opened["attempt"]) == ("running", "draft", "judge", 1)
    assert opened["input"]["request"].startswith("가을 신제품") and opened["input"]["project"]["currency"] == "KRW"
    assert "schema_version" not in opened["schema"]["properties"] and "goal" in opened["schema"]["required"]
    assert "지어내지 않는다" in opened["instruction"]

    waiting = engine.submit("acme", opened["run_id"], DRAFT, CMO)

    assert (waiting["status"], waiting["step"], waiting["reason"]["kind"]) == ("waiting_human", "approve", "approval")
    card = cards.get(acme, waiting["reason"]["approval_ids"][0])
    brief = versions.get(acme, card["artifact_id"], 1)
    assert (card["status"], card["origin"], brief["status"], brief["type"]) == ("pending", "user", "in_review", "brief")
    assert brief["run_id"] == opened["run_id"]
    assert versions.read_data(acme, card["artifact_id"], 1)["playbook_version"] == "brief.create@1.0.1"

    done = approve(acme, waiting)

    assert done["status"] == "succeeded" and versions.get(acme, card["artifact_id"])["status"] == "approved"
    run = engine.get("acme", opened["run_id"])
    assert [(step["step_key"], step["type"], step["status"]) for step in run["steps"]] == [
        ("draft", "judge", "succeeded"), ("save", "code", "succeeded"), ("approve", "gate", "succeeded")]
    assert run["ended_at"] is not None and run["agent"] == "cmo"


def test_a_routine_run_given_only_arguments_stops_at_the_gate_with_cards_marked_routine(acme):
    """AC14(c2): 인자만으로 시작한 `origin=routine` 실행은 모델 없이 돌고, 게이트에서 멈추고, 카드에 출처가 남는다."""
    brief = approved_brief(acme)

    waiting = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM, origin="routine")

    assert (waiting["status"], waiting["step"], waiting["kanban_task_id"]) == ("waiting_human", "approve", None)
    opened = [cards.get(acme, approval_id) for approval_id in waiting["reason"]["approval_ids"]]
    assert [(card["status"], card["origin"]) for card in opened] == [("pending", "routine"), ("pending", "routine")]
    tables = {versions.get(acme, card["artifact_id"], 1)["type"]: card["artifact_id"] for card in opened}
    assert set(tables) == {"naming_table", "utm_table"}
    naming, utm = (versions.read_data(acme, tables[name], 1) for name in ("naming_table", "utm_table"))
    assert [row["name"] for row in naming["rows"]] == ["acme_meta_conv_261215", "acme_google_traffic_261215", "women30_feed_261215"]
    assert [row["final_url"] for row in utm["rows"]] == [
        "https://acme.example/fall?utm_source=meta&utm_medium=paid_social&utm_campaign=acme_meta_conv_261215",
        "https://acme.example/fall?ref=search&utm_source=google&utm_medium=cpc&utm_campaign=acme_google_traffic_261215"]
    assert naming["brief_id"] == utm["brief_id"] == brief
    assert set(versions.get(acme, tables["naming_table"], 1)["deps_hash_map"]) == {f"{brief}#/goal", f"{brief}#/period"}
    lines = [line for line in read_log() if line["run_id"] == waiting["run_id"]]
    assert {line["origin"] for line in lines} == {"routine"} and {line["actor"] for line in lines} == {"system"}

    # 게이트는 스스로 지나가지 않는다. 한 장만 승인하면 계속 기다린다.
    cards.approve(acme, USER, opened[0]["id"])
    assert controls.after_decision("acme", opened[0]["id"])["status"] == "waiting_human"
    cards.approve(acme, USER, opened[1]["id"])
    assert controls.after_decision("acme", opened[1]["id"])["status"] == "succeeded"


def test_a_run_does_not_start_without_what_it_requires(acme):
    with pytest.raises(RunError, match="승인된 brief 이 없다|brief 산출물의 유효 버전이 없다"):
        engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM)
    saved = versions.save_draft(acme, Ctx(actor="agent"), artifact_type="brief", title="브리프", data=brief_data())
    versions.mark_checked(acme, Ctx(actor="agent"), saved["artifact_id"], 1)  # 검사만 통과했고 승인은 아니다
    with pytest.raises(RunError, match="brief"):
        engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM)
    with pytest.raises(RunError, match="인자가 맞지 않는다"):
        engine.start("tracking.build", "acme", {"items": []}, SYSTEM)
    with pytest.raises(RunError, match="없는 플레이북"):
        engine.start("nope.run", "acme", {}, SYSTEM)
    with pytest.raises(StateError, match="없는 프로젝트"):
        engine.start("brief.create", "ghost", {"request": "x"}, CMO)
    assert engine.list_runs("acme") == []


# ---- 재시도 예산 ----


def test_a_judge_result_that_fails_checks_is_returned_twice_then_goes_to_a_person(acme):
    opened = engine.start("brief.create", "acme", {"request": "요청"}, CMO)
    bad = {**DRAFT, "period": {"start": "2027-01-15", "end": "2026-12-15"}}  # 종료일이 시작일보다 앞선다

    first = engine.submit("acme", opened["run_id"], {**DRAFT, "extra": 1}, CMO)  # 스키마 위반
    second = engine.submit("acme", opened["run_id"], bad, CMO)  # 계약 검사 위반: 합산한다
    assert [(reply["status"], reply["attempts_left"]) for reply in (first, second)] == [("rejected", 2), ("rejected", 1)]
    assert first["violations"][0]["kind"] == "schema" and second["violations"][0]["field"] == "/period/end"
    assert engine.next_step("acme", opened["run_id"], CMO)["feedback"]["violations"] == second["violations"]

    third = engine.submit("acme", opened["run_id"], bad, CMO)

    assert (third["status"], third["reason"]["kind"], third["step"]) == ("waiting_human", "budget_exhausted", "draft")
    assert third["reason"]["violations"][0]["field"] == "/period/end"
    assert [line["action"] for line in read_log()].count("check.failed") == 3
    assert versions.list_versions(acme) == []  # 검사를 통과하지 못한 결과는 버전으로 남지 않는다
    with pytest.raises(RunError, match="결과를 받는 단계가 아니다"):
        engine.submit("acme", opened["run_id"], DRAFT, CMO)

    again = controls.retry_step("acme", opened["run_id"])  # 사람이 재시도: 새 예산, 지난 위반 내용은 그대로 전한다
    assert (again["status"], again["attempt"], again["attempts_left"]) == ("running", 1, 3)
    assert again["feedback"]["violations"][0]["field"] == "/period/end"
    assert engine.submit("acme", opened["run_id"], DRAFT, CMO)["status"] == "waiting_human"


def _fake(monkeypatch, *steps: Step, requires=()) -> None:
    playbook = Playbook(id="test.flow", version="1", title="시험", agent="performance", produces=(), requires=tuple(requires),
                        args_schema={"type": "object"}, steps=tuple(steps))
    monkeypatch.setattr(playbooks, "find", lambda playbook_id: playbook if playbook_id == "test.flow" else None)


def test_a_failed_code_step_goes_back_to_the_judge_that_made_its_input_and_spends_its_budget(acme, monkeypatch):
    def verify(context):
        if context.outputs["write"]["n"] < 3:
            raise StepFailed("3 이상이어야 한다", [{"field": "/n", "kind": "range", "message": "3 이상"}])
        return {"ok": True}

    _fake(monkeypatch, Step("write", "judge", schema=lambda context: {"type": "object", "required": ["n"]}), Step("verify", "code", run=verify))
    opened = engine.start("test.flow", "acme", {}, PERFORMANCE_AGENT)

    back = engine.submit("acme", opened["run_id"], {"n": 1}, PERFORMANCE_AGENT)
    assert (back["status"], back["step"], back["attempt"], back["feedback"]["step"]) == ("running", "write", 2, "verify")
    assert back["feedback"]["violations"][0]["field"] == "/n"
    engine.submit("acme", opened["run_id"], {"n": 2}, PERFORMANCE_AGENT)
    exhausted = engine.submit("acme", opened["run_id"], {"n": 2}, PERFORMANCE_AGENT)  # 세 번째도 실패: 예산(2회 재시도)이 다했다
    assert (exhausted["status"], exhausted["reason"]["kind"], exhausted["step"]) == ("waiting_human", "budget_exhausted", "verify")

    controls.retry_step("acme", opened["run_id"])  # verify 를 다시 돌려도 입력이 같으니 또 실패하고, judge 로 되돌아가지는 못한다
    assert engine.get("acme", opened["run_id"])["status"] == "waiting_human"


def test_a_code_failure_with_no_judge_before_it_waits_for_input_and_continues_after_the_fix(acme):
    approved_brief(acme)
    items = [{**ITEMS[0], "tokens": {**ITEMS[0]["tokens"], "channel": "tiktok"}, "utm_source": "tiktok"}]

    stuck = engine.start("tracking.build", "acme", {"items": items}, SYSTEM, origin="routine")

    assert (stuck["status"], stuck["step"], stuck["reason"]["kind"]) == ("waiting_human", "lint", "check_failed")
    assert [(item["table"], item["field"], item["value"], item["kind"]) for item in stuck["reason"]["violations"]] == [
        ("naming_table", "/rows/0/tokens/channel", "tiktok", "vocab"), ("utm_table", "/rows/0/utm_source", "tiktok", "vocab")]
    assert [item["type"] for item in versions.list_versions(acme)] == ["brief"]  # 표는 저장되지 않았다

    changes.add_vocab("naming_rules", "/codes/channel", "tiktok", USER, project="acme")  # 어휘를 더하고 재시도
    still = controls.retry_step("acme", stuck["run_id"])
    assert [item["field"] for item in still["reason"]["violations"]] == ["/rows/0/utm_source"]  # 이름은 통과했고 UTM 이 남았다

    fixed = [{**items[0], "utm_source": "meta"}]
    waiting = controls.resume("acme", stuck["run_id"], args={"items": fixed})  # 인자를 고쳐 재개
    assert (waiting["status"], waiting["step"]) == ("waiting_human", "approve")
    assert engine.get("acme", stuck["run_id"])["args"] == {"items": fixed}


def test_a_call_step_is_retried_once_and_can_be_skipped_only_when_declared_skippable(acme, monkeypatch):
    calls = {"flaky": 0, "down": 0, "strict": 0}

    def flaky(context):
        calls["flaky"] += 1
        if calls["flaky"] == 1:
            raise Transient("시간 초과")
        return {"fetched": True}

    def down(name):
        def call(context):
            calls[name] += 1
            raise Transient("연결할 수 없다")
        return call

    _fake(monkeypatch, Step("flaky", "call", run=flaky), Step("down", "call", run=down("down"), skippable=True),
          Step("strict", "call", run=down("strict")))

    stuck = engine.start("test.flow", "acme", {}, SYSTEM)

    assert calls == {"flaky": 2, "down": 2, "strict": 0}  # 일시 오류는 한 번만 다시 부른다
    assert (stuck["status"], stuck["step"], stuck["reason"]["kind"]) == ("waiting_human", "down", "call_failed")
    steps = {step["step_key"]: step for step in engine.get("acme", stuck["run_id"])["steps"]}
    assert (steps["flaky"]["status"], steps["flaky"]["attempt"], steps["down"]["status"]) == ("succeeded", 2, "failed")

    # 인박스는 건너뛰기를 그 단계가 skippable 일 때만 내놓는다(m1-ui 요청).
    assert inbox.items("acme")[0]["actions"] == ["retry-step", "resume", "skip-step", "cancel"]
    skipped = controls.skip_step("acme", stuck["run_id"])
    assert (skipped["status"], skipped["step"]) == ("waiting_human", "strict")
    assert inbox.items("acme")[0]["actions"] == ["retry-step", "resume", "cancel"]
    assert engine.get("acme", stuck["run_id"])["steps"][1]["status"] == "skipped"
    with pytest.raises(RunError, match="건너뛸 수 없다"):
        controls.skip_step("acme", stuck["run_id"])
    assert calls["flaky"] == 2  # 끝난 단계는 다시 돌지 않았다


def test_finished_steps_are_reused_when_their_input_is_the_same(acme, monkeypatch):
    ran = []

    def step(name, fail_until=0):
        def run(context):
            ran.append(name)
            if ran.count(name) <= fail_until:
                raise StepFailed(f"{name} 실패")
            return {"name": name, "n": context.args.get("n")}
        return run

    _fake(monkeypatch, Step("a", "code", run=step("a")), Step("b", "code", run=step("b", fail_until=1)), Step("c", "code", run=step("c")))
    stuck = engine.start("test.flow", "acme", {"n": 1}, SYSTEM)
    assert (stuck["status"], stuck["step"], ran) == ("waiting_human", "b", ["a", "b"])

    assert controls.retry_step("acme", stuck["run_id"])["status"] == "succeeded"
    assert ran == ["a", "b", "b", "c"]  # a 는 다시 돌지 않았다


def test_an_error_in_step_code_goes_to_a_person_instead_of_retrying_by_itself(acme, monkeypatch):
    ran = []

    def broken(context):
        ran.append(1)
        raise ZeroDivisionError("division by zero")

    _fake(monkeypatch, Step("broken", "code", run=broken))
    stuck = engine.start("test.flow", "acme", {}, SYSTEM)
    assert (stuck["status"], stuck["reason"]["kind"], len(ran)) == ("waiting_human", "error", 1)
    assert "division by zero" in stuck["reason"]["message"]
    assert controls.retry_step("acme", stuck["run_id"])["status"] == "waiting_human" and len(ran) == 2  # 사람이 누른 만큼만 다시 돈다
    assert controls.cancel("acme", stuck["run_id"])["status"] == "cancelled"


def test_a_run_whose_playbook_is_gone_fails(acme, monkeypatch):
    opened = engine.start("brief.create", "acme", {"request": "x"}, CMO)
    monkeypatch.setattr(playbooks, "find", lambda playbook_id: None)
    failed = engine.next_step("acme", opened["run_id"], CMO)
    assert (failed["status"], failed["reason"]["kind"]) == ("failed", "error")


# ---- 수정 요청, drifted ----


def test_requesting_changes_sends_the_run_back_to_the_judge_with_the_comment(acme):
    opened = engine.start("brief.create", "acme", {"request": "요청"}, CMO)
    waiting = engine.submit("acme", opened["run_id"], DRAFT, CMO)
    card = waiting["reason"]["approval_ids"][0]

    cards.request_changes(acme, USER, card, "예산을 5천만 원으로")
    back = controls.after_decision("acme", card)

    assert (back["status"], back["step"], back["attempt"], back["attempts_left"]) == ("running", "draft", 1, 3)
    assert back["feedback"]["comment"] == "예산을 5천만 원으로"
    revised = engine.submit("acme", opened["run_id"], {**DRAFT, "budget": {"amount": 50000000, "currency": "KRW"}}, CMO)
    new_card = cards.get(acme, revised["reason"]["approval_ids"][0])
    assert (new_card["version"], new_card["status"], new_card["artifact_id"]) == (2, "pending", cards.get(acme, card)["artifact_id"])


def test_requesting_changes_where_no_judge_exists_waits_for_new_arguments(acme):
    approved_brief(acme)
    waiting = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM)
    naming_card, utm_card = waiting["reason"]["approval_ids"]

    cards.approve(acme, USER, naming_card)
    controls.after_decision("acme", naming_card)
    cards.request_changes(acme, USER, utm_card, "구글은 display 로")
    stuck = controls.after_decision("acme", utm_card)

    assert (stuck["status"], stuck["reason"]["kind"], stuck["reason"]["comment"]) == ("waiting_human", "changes_requested", "구글은 display 로")
    fixed = [ITEMS[0], {**ITEMS[1], "utm_medium": "display"}, ITEMS[2]]
    again = controls.resume("acme", waiting["run_id"], args={"items": fixed})

    # 이름은 그대로라 네이밍 표는 승인된 채로 남고, UTM 표만 새 버전과 새 카드가 생긴다.
    assert again["status"] == "waiting_human" and len(again["reason"]["approval_ids"]) == 1
    new_card = cards.get(acme, again["reason"]["approval_ids"][0])
    assert (versions.get(acme, new_card["artifact_id"], new_card["version"])["type"], new_card["version"]) == ("utm_table", 2)
    assert approve(acme, again)["status"] == "succeeded"


def test_retrying_a_run_whose_card_drifted_builds_new_versions_on_the_new_basis(acme):
    brief = approved_brief(acme)
    waiting = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM)
    # 브리프의 기간이 바뀌어 승인됐다: 대기 카드 두 장이 drifted 가 된다.
    saved = versions.save_draft(acme, Ctx(actor="agent"), artifact_type="brief", artifact_id=brief,
                                data=brief_data(period={"start": "2027-01-01", "end": "2027-01-31"}))
    versions.mark_checked(acme, Ctx(actor="agent"), brief, saved["version"])
    cards.approve(acme, USER, cards.create(acme, Ctx(actor="agent"), brief, saved["version"])["id"])
    assert {cards.get(acme, item)["status"] for item in waiting["reason"]["approval_ids"]} == {"drifted"}

    rebuilt = controls.retry_step("acme", waiting["run_id"])  # "다시 만들기"

    fresh = [cards.get(acme, item) for item in rebuilt["reason"]["approval_ids"]]
    assert [(card["status"], card["version"]) for card in fresh] == [("pending", 2), ("pending", 2)]
    assert {cards.get(acme, item)["status"] for item in waiting["reason"]["approval_ids"]} == {"superseded"}
    assert approve(acme, rebuilt)["status"] == "succeeded"


# ---- 칸반 결합 ----


def test_a_user_run_rides_a_kanban_card_and_the_worker_drives_it(acme, board):
    approved_brief(acme)

    queued = engine.start("tracking.build", "acme", {"items": ITEMS}, CMO, board=board)

    task_id = queued["kanban_task_id"]
    assert queued["status"] == "queued" and board.cards[task_id]["assignee"] == "haven-performance"
    assert board.cards[task_id]["key"] == queued["run_id"] and "haven_next" in board.cards[task_id]["body"]

    reviewing = engine.next_step("acme", queued["run_id"], worker(board, task_id), board)
    assert reviewing["status"] == "reviewing" and board.cards[task_id]["status"] == "blocked"  # CMO 검수 동안 작업자 카드는 막힌다
    assert board.calls[-1][:2] == ("block", task_id)
    waiting = pass_review("acme", queued["run_id"], board)
    assert waiting["status"] == "waiting_human" and board.cards[task_id]["status"] == "blocked"
    with index.connect() as db:
        extra = dict(db.execute("SELECT * FROM task_extra WHERE kanban_task_id=?", (task_id,)).fetchone())
    assert (extra["run_id"], extra["stage"], extra["approval_id"]) == (queued["run_id"], "approve", waiting["reason"]["approval_ids"][0])

    done = approve(acme, waiting, board)  # 마지막 단계가 게이트다: 작업자를 다시 띄우지 않고 카드를 닫는다
    assert done["status"] == "succeeded" and board.cards[task_id]["status"] == "done"
    assert board.calls[-1][:2] == ("close", task_id) and ("release", task_id) not in board.calls


def test_after_approval_the_card_is_released_and_a_new_worker_finishes_the_remaining_steps(acme, board, monkeypatch):
    saved = {}

    def make(context):
        result = versions.save_draft(context.workspace, context.ctx, artifact_type="brief", title="브리프", data=brief_data())
        versions.mark_checked(context.workspace, context.ctx, result["artifact_id"], 1)
        saved.update(result)
        return {"artifact_id": result["artifact_id"], "version": 1}

    _fake(monkeypatch, Step("make", "code", run=make),
          Step("approve", "gate", cards=lambda context: [(context.outputs["make"]["artifact_id"], 1)]),
          Step("after", "code", run=lambda context: {"done": True}))
    queued = engine.start("test.flow", "acme", {}, CMO, board=board)
    task_id = queued["kanban_task_id"]
    engine.next_step("acme", queued["run_id"], worker(board, task_id), board)
    waiting = pass_review("acme", queued["run_id"], board)

    running = approve(acme, waiting, board)

    assert running["status"] == "running" and board.cards[task_id]["status"] == "ready"
    finished = engine.next_step("acme", queued["run_id"], worker(board, task_id), board)  # 새 작업자 세션
    assert finished["status"] == "succeeded" and board.calls[-1][:2] == ("complete", task_id)


def test_a_routine_run_with_a_judge_step_gets_a_card_but_one_without_does_not(acme, board):
    approved_brief(acme)
    assert engine.start("brief.create", "acme", {"request": "x"}, SYSTEM, origin="routine", board=board)["status"] == "queued"
    inline = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM, origin="routine", board=board)
    assert (inline["status"], inline["kanban_task_id"]) == ("waiting_human", None)
    assert len(board.cards) == 1


def test_a_run_whose_card_cannot_be_made_fails_and_says_why(acme, board, monkeypatch):
    def refuse(**_):
        raise RuntimeError("kanban.db 잠김")

    monkeypatch.setattr(board, "create_card", refuse)
    with pytest.raises(RunError, match="칸반 카드를 만들지 못했다: kanban.db 잠김"):
        engine.start("brief.create", "acme", {"request": "x"}, CMO, board=board)
    (run,) = engine.list_runs("acme")
    assert (run["status"], run["reason"]["kind"]) == ("failed", "error")


# ---- 끊김, 재개, 취소 ----


def test_reconcile_marks_runs_whose_worker_gave_up_or_whose_card_was_closed_as_interrupted(acme, board):
    """부록 C.1: 사유 없는 blocked(Hermes 가 포기한 카드)와 실행 밖에서 닫힌 카드는 실행을 interrupted 로 만든다."""
    gave_up = engine.start("brief.create", "acme", {"request": "x"}, CMO, board=board)
    closed = engine.start("brief.create", "acme", {"request": "y"}, CMO, board=board)
    healthy = engine.start("brief.create", "acme", {"request": "z"}, CMO, board=board)
    engine.next_step("acme", gave_up["run_id"], worker(board, gave_up["kanban_task_id"], "haven-cmo"), board)
    board.cards[gave_up["kanban_task_id"]].update(status="blocked", block_kind=None)  # gave_up: 사유 없는 blocked
    board.cards[closed["kanban_task_id"]].update(status="done")

    changed = reconcile(board)

    assert {(item["run_id"], item["status"], item["reason"]["kind"]) for item in changed} == {
        (gave_up["run_id"], "interrupted", "worker_gave_up"), (closed["run_id"], "interrupted", "card_closed")}
    assert engine.get("acme", healthy["run_id"])["status"] == "queued"
    assert reconcile(board) == []  # 두 번 해도 같다

    resumed = controls.resume("acme", gave_up["run_id"], board)  # 재개: 카드를 풀어 작업자를 다시 부른다
    assert resumed["status"] == "running" and board.cards[gave_up["kanban_task_id"]]["status"] == "ready"
    again = engine.next_step("acme", gave_up["run_id"], worker(board, gave_up["kanban_task_id"], "haven-cmo"), board)
    assert (again["step"], again["type"]) == ("draft", "judge")  # 현재 단계부터 잇는다

    relinked = controls.resume("acme", closed["run_id"], board)  # 닫힌 카드는 풀 수 없다: 새 카드로 잇는다
    assert relinked["kanban_task_id"] != closed["kanban_task_id"] and board.cards[relinked["kanban_task_id"]]["status"] == "ready"


def test_a_cardless_run_that_stopped_moving_is_interrupted_and_resumes_at_its_step(acme):
    opened = engine.start("brief.create", "acme", {"request": "x"}, CMO)  # judge 에서 에이전트를 기다린다
    assert reconcile() == []
    later = datetime.now(timezone.utc) + timedelta(minutes=11)

    (lost,) = reconcile(now=later)

    assert (lost["status"], lost["reason"]["kind"]) == ("interrupted", "no_progress")
    resumed = controls.resume("acme", opened["run_id"])
    assert (resumed["status"], resumed["step"], resumed["type"]) == ("running", "draft", "judge")


def test_a_run_waiting_on_a_card_that_another_run_replaced_is_cancelled(acme):
    approved_brief(acme)
    first = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM)
    second = engine.start("tracking.build", "acme", {"items": ITEMS[:2]}, SYSTEM)  # 같은 브리프의 표: 새 카드가 앞 카드를 대체한다

    (cancelled,) = reconcile()

    assert (cancelled["run_id"], cancelled["status"], cancelled["reason"]["kind"]) == (first["run_id"], "cancelled", "card_superseded")
    assert engine.get("acme", second["run_id"])["status"] == "waiting_human"


def test_cancel_ends_the_run_and_closes_its_card(acme, board):
    queued = engine.start("brief.create", "acme", {"request": "x"}, CMO, board=board)
    cancelled = controls.cancel("acme", queued["run_id"], board)
    assert cancelled["status"] == "cancelled" and board.cards[queued["kanban_task_id"]]["status"] == "done"
    with pytest.raises(RunError):
        controls.cancel("acme", queued["run_id"], board)
    with pytest.raises(RunError):
        controls.resume("acme", queued["run_id"], board)


# ---- 로그가 원본 ----


def test_runs_steps_and_task_links_come_back_from_the_log_alone(acme, board):
    approved_brief(acme)
    queued = engine.start("tracking.build", "acme", {"items": ITEMS}, CMO, board=board)
    engine.next_step("acme", queued["run_id"], worker(board, queued["kanban_task_id"]), board)  # 열린 CMO 검수도 재생된다
    engine.start("brief.create", "acme", {"request": "x"}, CMO)
    before = dump_index()
    assert before["run"] and before["step_result"] and before["task_extra"] and before["review"]

    delete_index()
    index.reindex()

    assert dump_index() == before
    assert engine.find_by_task(queued["kanban_task_id"])[1]["id"] == queued["run_id"]
    waiting = pass_review("acme", queued["run_id"], board)
    assert engine.locate(queued["run_id"]) == "acme" and approve(acme, waiting, board)["status"] == "succeeded"


def test_a_run_line_outside_the_table_is_refused(acme):
    opened = engine.start("brief.create", "acme", {"request": "x"}, CMO)
    target = {"kind": "run", "id": opened["run_id"]}
    for detail in (
        {"from": "running", "to": "succeeded", "cause": "gate_approved"},  # 원인과 맞지 않는 도착
        {"from": "queued", "to": "running", "cause": "started"},  # 출발 상태가 지금과 다르다
        {"from": "running", "to": "waiting_human", "cause": "paused"},  # 없는 원인
        {"from": "running", "to": "waiting_human", "cause": "input_needed", "reason": {"kind": "mood"}},  # 없는 사유
    ):
        with pytest.raises(StateError), acme.write(Ctx(actor="system")) as tx:
            tx.emit("run.updated", target, detail={"current_step": "draft", "reason": None, **detail})
    with pytest.raises(StateError), acme.write(Ctx(actor="system")) as tx:
        tx.emit("step.updated", {"kind": "step", "id": f"{opened['run_id']}/draft"}, detail={"type": "judge", "status": "done"})
    assert engine.get("acme", opened["run_id"])["status"] == "running"


# ---- M1 검토에서 넘어온 것 ----


def test_every_run_waiting_on_the_same_cards_continues_when_they_are_approved(acme):
    """보통 3: 승인 전에 같은 루틴이 다시 뜨면 두 실행이 같은 카드를 기다린다. 승인하면 둘 다 이어진다(하나가 영원히 남지 않는다)."""
    approved_brief(acme)
    first = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM, origin="routine")
    second = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM, origin="routine")
    assert first["reason"]["approval_ids"] == second["reason"]["approval_ids"] and first["run_id"] != second["run_id"]

    approve(acme, first)

    assert [engine.get("acme", run["run_id"])["status"] for run in (first, second)] == ["succeeded", "succeeded"]
    assert reconcile() == [] and inbox.items("acme") == []
    # 묶음 승인처럼 같은 카드로 한 번 더 불러도 아무것도 바뀌지 않는다.
    assert controls.after_decision("acme", first["reason"]["approval_ids"][0]) is None


def test_requesting_changes_reaches_every_run_waiting_on_that_card(acme):
    approved_brief(acme)
    first = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM, origin="routine")
    second = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM, origin="routine")
    rejected = first["reason"]["approval_ids"][0]

    cards.request_changes(acme, USER, rejected, "채널 코드를 다시 본다")
    controls.after_decision("acme", rejected)

    for run in (first, second):
        current = engine.get("acme", run["run_id"])
        assert (current["status"], current["reason"]["kind"]) == ("waiting_human", "changes_requested")


def test_a_gate_that_names_no_version_does_not_pass_without_approval(acme, monkeypatch):
    """사소 5: 카드가 0장인 게이트는 승인 없이 지나가지 않는다. 승인받을 것이 전부 이미 승인된 게이트와는 다르다."""
    _fake(monkeypatch, Step(key="approve", type="gate", cards=lambda context: []))

    stopped = engine.start("test.flow", "acme", {}, SYSTEM, origin="routine")

    assert (stopped["status"], stopped["step"], stopped["reason"]["kind"]) == ("waiting_human", "approve", "error")
    assert "승인받을 버전" in stopped["reason"]["message"]


def test_a_decision_on_a_run_whose_playbook_is_gone_fails_the_run_instead_of_raising(acme, monkeypatch):
    """사소 6: 승인은 이미 확정됐다. 플레이북 정의가 사라진 실행은 예외 없이 `failed` 로 끝난다."""
    approved_brief(acme)
    waiting = engine.start("tracking.build", "acme", {"items": ITEMS}, SYSTEM, origin="routine")
    for approval_id in waiting["reason"]["approval_ids"]:
        cards.approve(acme, USER, approval_id)
    monkeypatch.setattr(playbooks, "find", lambda playbook_id: None)

    ended = controls.after_decision("acme", waiting["reason"]["approval_ids"][0])

    assert (ended["status"], ended["reason"]["kind"]) == ("failed", "error")
    assert controls.after_decision("acme", waiting["reason"]["approval_ids"][1]) is None


def _interleave_second_submit(monkeypatch, run_id: str, second: dict, seen: list) -> None:
    """첫 submit 이 검사하는 동안(잠금 밖) 같은 실행에 둘째 submit 이 끝까지 들어온다: 모델이 한 턴에 두 번 낸 경우."""
    check, nested = engine._judge_violations, []

    def checking(step, context, result):
        if not nested:
            nested.append(True)
            seen.append(engine.submit("acme", run_id, second, CMO))
        return check(step, context, result)

    monkeypatch.setattr(engine, "_judge_violations", checking)


def test_two_rejections_that_overlap_each_spend_an_attempt(acme, monkeypatch):
    """m1-runner 검토 사소 4: 겹친 반려 둘이 시도 수를 한 칸만 올리지 않는다. 늦은 쪽은 잠금 안에서 다시 보고 받지 않는다."""
    opened = engine.start("brief.create", "acme", {"request": "가을 캠페인"}, CMO)
    inner: list = []
    _interleave_second_submit(monkeypatch, opened["run_id"], {"goal": {}}, inner)

    with pytest.raises(RunError, match="haven_next"):
        engine.submit("acme", opened["run_id"], {"goal": {}}, CMO)

    assert inner[0]["status"] == "rejected"
    step = engine.get("acme", opened["run_id"])["steps"][0]
    assert (step["step_key"], step["status"], step["attempt"]) == ("draft", "running", 2), "받은 반려는 하나고 시도도 하나 늘었다"


def test_a_late_passing_result_does_not_overwrite_the_output_that_was_saved(acme, monkeypatch):
    """m1-runner 검토 사소 4: 통과한 결과 둘이 겹치면 늦은 쪽은 거부되고, 단계 출력 파일은 저장된 버전의 내용 그대로다."""
    opened = engine.start("brief.create", "acme", {"request": "가을 캠페인"}, CMO)
    inner: list = []
    first = {**DRAFT, "constraints": ["먼저 낸 결과"]}
    _interleave_second_submit(monkeypatch, opened["run_id"], first, inner)

    with pytest.raises(RunError, match="haven_next"):
        engine.submit("acme", opened["run_id"], {**DRAFT, "constraints": ["늦게 낸 결과"]}, CMO)

    assert inner[0]["status"] == "waiting_human"
    (artifact_id,) = inner[0]["reason"]["artifact_ids"]
    assert versions.read_data(acme, artifact_id, 1)["constraints"] == ["먼저 낸 결과"]
    assert engine.read_output("acme", opened["run_id"], "draft")["output"]["constraints"] == ["먼저 낸 결과"]


def test_one_project_with_a_broken_log_does_not_stop_the_others_from_being_reconciled(acme):
    """m1-runner 검토 사소 11: 끊김 판정은 프로젝트마다 따로 한다. 한 프로젝트의 깨진 로그가 다른 프로젝트의 판정을 막지 않는다."""
    from haven_marketing.state import layout, projects

    projects.create("broken", "깨진 프로젝트", USER)
    with layout.state_log_file("broken").open("a", encoding="utf-8") as stream:
        stream.write("{이 줄은 JSON 이 아니다\n")
    cardless = engine.start("brief.create", "acme", {"request": "가을 캠페인"}, CMO)

    changed = reconcile(now=datetime.now(timezone.utc) + timedelta(minutes=11))

    assert [(run["run_id"], run["status"]) for run in changed] == [(cardless["run_id"], "interrupted")]
