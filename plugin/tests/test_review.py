"""CMO 검수(6단계): 엔진이 거는 검수 단계, 판정 둘, 다시 요청 1회, 판에 묶인 의견.
의견 없음은 test_review_lapse.py, 읽기는 test_review_reads.py 에 있다."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import approved_brief, brief_data, read_log

from haven_marketing import playbooks
from haven_marketing.approvals import cards
from haven_marketing.runner import controls, engine
from haven_marketing.runner.engine import Caller, RunError
from haven_marketing.runner.playbook import Playbook, Step
from haven_marketing.state import versions
from haven_marketing.state.transitions import REVIEW_COMMENT_LIMIT
from haven_marketing.state.workspace import Ctx, StateError, Workspace

USER = Ctx(actor="user")
CMO = Caller(actor="agent", agent="haven-cmo")
DRAFT = {key: value for key, value in brief_data().items() if key not in ("schema_version", "playbook_version")}
ORIGINAL = "가을 신제품 전환 캠페인. 12/15~1/15, 3천만 원. 할인 문구 금지."
ITEMS = [{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"},
          "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"}]
REDO = "핵심 메시지가 할인 문구 금지를 지키는지 분명히 해 주세요."
PASS = "원문과 대조했고 맞습니다."


def worker(board, task_id, profile="haven-cmo") -> Caller:
    board.claim(task_id)
    return Caller(actor="agent", agent=profile, worker_task=task_id)


def to_review(board, project="acme", *, playbook="brief.create", args=None, profile="haven-cmo", result=DRAFT) -> dict:
    """실행을 만들고 작업자가 결과를 내 검수에 닿게 한다. 검수 중인 실행을 돌려준다."""
    queued = engine.start(playbook, project, args if args is not None else {"request": ORIGINAL}, engine.USER, board=board)
    caller = worker(board, queued["kanban_task_id"], profile)
    reply = engine.next_step(project, queued["run_id"], caller, board)
    if reply.get("type") == "judge":
        reply = engine.submit(project, queued["run_id"], result, caller, board)
    assert reply["status"] == "reviewing", reply
    return engine.get(project, queued["run_id"])


def open_review(run: dict) -> dict:
    (item,) = [item for item in run["reviews"] if item["status"] == "open"]
    return item


def reviewer(board, run: dict) -> Caller:
    return worker(board, open_review(run)["task_id"])


def decide(board, run, verdict, comment) -> dict:
    return controls.decide_review("acme", open_review(run)["id"], verdict, comment, reviewer(board, run), board)


# ---- 줄기: 다시 요청 → 다시 만든 판 → 그대로 올림 → 사람 ----


def test_a_result_goes_to_a_cmo_review_card_before_the_gate_and_comes_back_once_for_a_redo(acme, board):
    run = to_review(board)
    worker_card = run["kanban_task_id"]
    review = open_review(run)

    # 검수는 실행 카드와 별개인 CMO 프로필의 카드에 걸린다. 실행 카드는 그대로이고 게이트처럼 막혀 있다.
    assert board.cards[review["task_id"]]["assignee"] == "haven-cmo" and review["task_id"] != worker_card
    assert board.cards[worker_card]["status"] == "blocked" and run["kanban_task_id"] == worker_card
    assert (run["status"], run["reason"]["kind"], run["current_step"]) == ("reviewing", "review", "approve")
    assert review["versions"] == [{"artifact_id": run["reason"]["artifact_ids"][0], "version": 1}] and review["self_review"]
    assert cards.open_cards(acme) == []  # 아직 사람에게 올라가지 않았다

    back = decide(board, run, "redo", REDO)

    assert (back["status"], back["step"], back["review"]["outcome"]) == ("running", "draft", "returned")
    assert board.cards[review["task_id"]]["status"] == "done" and board.cards[worker_card]["status"] == "ready"
    again = engine.next_step("acme", run["id"], worker(board, worker_card), board)
    assert (again["attempt"], again["attempts_left"]) == (1, 3)  # 사람의 수정 요청처럼 새 예산으로 연다
    assert again["request_origin"]["text"] == ORIGINAL  # 원문이 그대로 함께 간다
    fixed, _, section = again["instruction"].partition("## CMO 검수 의견 (다시 요청)")
    assert REDO not in fixed and section.splitlines()[1].startswith("사용자 원문(request_origin)이 우선한다")
    assert section.rstrip().endswith(REDO) and again["feedback"]["review_comment"] == REDO

    second = engine.submit("acme", run["id"], {**DRAFT, "constraints": [*DRAFT["constraints"], "할인 문구 금지"]},
                           Caller(actor="agent", agent="haven-cmo", worker_task=worker_card), board)
    assert second["status"] == "reviewing"
    run = engine.get("acme", run["id"])
    assert open_review(run)["round"] == 2 and open_review(run)["versions"][0]["version"] == 2

    up = decide(board, run, "pass", PASS)

    assert (up["status"], up["reason"]["kind"]) == ("waiting_human", "approval")
    (card,) = cards.open_cards(acme)
    assert (card["version"], card["status"], versions.get(acme, card["artifact_id"], 2)["status"]) == (2, "pending", "in_review")
    final = engine.get("acme", run["id"])
    assert [(r["round"], r["verdict"], r["outcome"]) for r in final["reviews"]] == [(1, "redo", "returned"), (2, "pass", "forwarded")]
    assert final["review"]["redo_used"] == 1 and final["review"]["redo_left"] == 0
    cards.approve(acme, USER, card["id"])
    assert controls.after_decision("acme", card["id"], board)["status"] == "succeeded"


def test_comments_are_required_and_bounded_and_the_verdict_is_one_of_two(acme, board):
    run = to_review(board)
    for verdict, comment, message in (("pass", "  ", "비어"), ("redo", None, "비어"),
                                      ("pass", "가" * (REVIEW_COMMENT_LIMIT + 1), "이내"), ("approve", PASS, "pass")):
        with pytest.raises(RunError, match=message):
            controls.decide_review("acme", open_review(run)["id"], verdict, comment,
                                   Caller(actor="agent", agent="haven-cmo", worker_task=open_review(run)["task_id"]), board)
    assert engine.get("acme", run["id"])["status"] == "reviewing"
    decide(board, run, "pass", "가" * REVIEW_COMMENT_LIMIT)
    assert engine.get("acme", run["id"])["reviews"][0]["comment"] == "가" * REVIEW_COMMENT_LIMIT


def test_a_second_redo_is_refused_by_the_engine_and_goes_up_with_its_comment(acme, board):
    run = to_review(board)
    decide(board, run, "redo", REDO)
    caller = worker(board, run["kanban_task_id"])
    engine.next_step("acme", run["id"], caller, board)
    engine.submit("acme", run["id"], DRAFT, caller, board)  # 같은 결과: 저장 입력이 같아 같은 판(v1)이 다시 검수에 온다
    run = engine.get("acme", run["id"])
    assert open_review(run)["round"] == 2

    up = decide(board, run, "redo", "또 다시 해 주세요.")

    assert up["status"] == "waiting_human" and up["review"]["outcome"] == "forwarded" and "1회" in up["review"]["refusal"]
    final = engine.get("acme", run["id"])
    assert final["reviews"][1]["comment"] == "또 다시 해 주세요." and final["review"]["redo_used"] == 1
    approval = cards.open_cards(acme)[0]
    assert engine.review_of_version("acme", run["id"], approval["artifact_id"], approval["version"])["current"]["refusal"]


def test_the_reducer_refuses_a_second_returned_review_even_if_written_directly(acme, board):
    run = to_review(board)
    decide(board, run, "redo", REDO)
    caller = worker(board, run["kanban_task_id"])
    engine.next_step("acme", run["id"], caller, board)
    engine.submit("acme", run["id"], DRAFT, caller, board)
    review_id = open_review(engine.get("acme", run["id"]))["id"]
    with pytest.raises(StateError, match="다시 요청을 더 할 수 없다"):
        with Workspace("acme").write(Ctx(actor="agent", agent="haven-cmo", run_id=run["id"])) as tx:
            tx.emit("review.decided", {"kind": "review", "id": review_id},
                    detail={"run_id": run["id"], "verdict": "redo", "outcome": "returned", "comment": "직접"})


def test_after_a_human_asks_for_changes_the_redo_count_does_not_come_back(acme, board):
    run = to_review(board)
    decide(board, run, "redo", REDO)
    caller = worker(board, run["kanban_task_id"])
    engine.next_step("acme", run["id"], caller, board)
    engine.submit("acme", run["id"], {**DRAFT, "constraints": ["다시 만든 판"]}, caller, board)
    up = decide(board, engine.get("acme", run["id"]), "pass", PASS)
    approval = up["reason"]["approval_ids"][0]

    cards.request_changes(acme, USER, approval, "경쟁사 언급 금지")
    controls.after_decision("acme", approval, board)
    caller = worker(board, run["kanban_task_id"])
    engine.next_step("acme", run["id"], caller, board)
    engine.submit("acme", run["id"], {**DRAFT, "constraints": ["경쟁사 언급 금지"]}, caller, board)
    run = engine.get("acme", run["id"])
    assert open_review(run)["round"] == 3  # 사람의 수정 뒤 결과도 검수는 받는다

    last = decide(board, run, "redo", "한 번 더")

    assert last["status"] == "waiting_human" and last["review"]["outcome"] == "forwarded" and last["review"]["refusal"]
    assert engine.get("acme", run["id"])["review"]["redo_used"] == 1


# ---- 승인 불가, 남의 실행 불가 ----


def test_the_review_path_never_approves_a_version_or_decides_a_card(acme, board):
    run = to_review(board)
    decide(board, run, "pass", PASS)

    (card,) = cards.open_cards(acme)
    assert card["status"] == "pending" and card["decided_by"] is None
    assert versions.get(acme, card["artifact_id"], 1)["status"] == "in_review"
    review_lines = [line for line in read_log() if line["action"].startswith("review.")]
    assert {line["action"] for line in review_lines} == {"review.opened", "review.decided"}
    assert not [line for line in read_log() if line["action"] == "approval.resolved"]
    assert not [line for line in read_log() if line["action"] == "artifact.status_changed" and line["detail"]["to"] == "approved"]
    with pytest.raises(StateError, match="사람만"):  # 검수 세션의 주체(에이전트)로는 카드를 결정할 수 없다
        cards.approve(acme, Ctx(actor="agent", agent="haven-cmo", run_id=run["id"]), card["id"])


def test_a_person_cannot_write_a_review_verdict(acme, board):
    run = to_review(board)
    with pytest.raises(StateError, match="에이전트만"):
        with Workspace("acme").write(USER) as tx:
            tx.emit("review.decided", {"kind": "review", "id": open_review(run)["id"]},
                    detail={"run_id": run["id"], "verdict": "pass", "outcome": "forwarded", "comment": PASS})


def test_only_the_session_on_that_review_card_can_judge_it(acme, board):
    run = to_review(board)
    review_id = open_review(run)["id"]
    for stranger in (CMO, Caller(actor="agent", agent="haven-cmo", worker_task=run["kanban_task_id"]),
                     Caller(actor="agent", agent="haven-cmo", worker_task="t_9999")):
        with pytest.raises(RunError, match="검수 세션만"):
            controls.decide_review("acme", review_id, "pass", PASS, stranger, board)
    assert engine.get("acme", run["id"])["status"] == "reviewing"


def test_review_tools_show_only_in_the_review_session_and_judge_only_its_own_run(acme, tools, hermes):
    board = tools.board
    queued = engine.start("brief.create", "acme", {"request": ORIGINAL}, engine.USER, board=board)
    tools.as_worker("haven-cmo", queued["kanban_task_id"])
    assert tools.visible("haven_next") and not tools.visible("haven_review_read") and not tools.visible("haven_review_submit")
    assert tools("haven_next")["type"] == "judge"
    assert tools("haven_submit", {"result": DRAFT})["status"] == "reviewing"
    review = open_review(engine.get("acme", queued["run_id"]))

    tools.as_worker("haven-cmo", review["task_id"])  # 1인 모드처럼 같은 프로필이어도 카드가 검수 카드다
    assert tools.visible("haven_review_read") and tools.visible("haven_review_submit")
    assert not tools.visible("haven_next") and not tools.visible("haven_submit") and not tools.visible("haven_start")
    material = tools("haven_review_read")
    assert material["request_origin"]["text"] == ORIGINAL and material["results"][0]["data"]["goal"]
    assert (material["round"], material["redo_left"], material["redo_unavailable"]) == (1, 1, None)
    assert "승인" in material["instruction"] and material["checks"]
    assert "검수 카드" in tools("haven_next")["error"]  # 숨긴 도구를 불러도 실행을 몰 수 없다
    # 자료를 받은 표(read_token) 없이는 판정하지 않는다
    for token in (None, "guess"):
        assert "haven_review_read" in tools("haven_review_submit", {"verdict": "pass", "comment": PASS, "read_token": token})["error"]
    assert engine.get("acme", queued["run_id"])["status"] == "reviewing"
    assert tools("haven_review_submit", {"verdict": "pass", "comment": PASS, "read_token": material["read_token"]})[
        "status"] == "waiting_human"
    assert "이미 끝났다" in tools("haven_review_read")["error"]

    hermes.profile, hermes.worker_task = "haven-cmo", None  # 채팅의 CMO
    assert tools.visible("haven_start") and not tools.visible("haven_review_read") and not tools.visible("haven_review_submit")


# ---- 판에 묶인 의견, 판단 없는 작업, 게이트 없는 작업, 1인 모드 ----


def test_an_opinion_belongs_to_its_version_and_a_new_version_is_reviewed_again(acme, board):
    run = to_review(board)
    decide(board, run, "pass", PASS)
    (card,) = cards.open_cards(acme)
    retried = controls.retry_step("acme", run["id"], board)  # "다시 만들기": 입력이 같으면 같은 판, 이미 올라간 판은 다시 걸지 않는다
    assert retried["status"] in ("running", "queued")
    caller = worker(board, run["kanban_task_id"])
    engine.next_step("acme", run["id"], caller, board)
    reply = engine.submit("acme", run["id"], {**DRAFT, "constraints": ["바뀐 판"]}, caller, board)
    assert reply["status"] == "reviewing"  # 새 판은 새로 검수한다
    v1 = engine.review_of_version("acme", run["id"], card["artifact_id"], 1)
    v2 = engine.review_of_version("acme", run["id"], card["artifact_id"], 2)
    assert v1["current"]["verdict"] == "pass" and v2["current"]["status"] == "open" and v2["current"]["id"] != v1["current"]["id"]


def test_a_playbook_without_a_judge_tells_the_reviewer_redo_is_unavailable_and_does_not_record_a_redo(acme, board, tools):
    approved_brief(acme)
    queued = engine.start("tracking.build", "acme", {"items": ITEMS}, CMO, board=tools.board)
    tools.as_worker("haven-performance", queued["kanban_task_id"])
    assert tools("haven_next")["status"] == "reviewing"
    review = open_review(engine.get("acme", queued["run_id"]))
    assert not review["self_review"]
    tools.as_worker("haven-cmo", review["task_id"])
    material = tools("haven_review_read")
    assert material["redo_left"] == 0 and "판단 단계가 없는" in material["redo_unavailable"]

    up = tools("haven_review_submit", {"verdict": "redo", "comment": "표를 다시 보세요.", "read_token": material["read_token"]})

    assert up["status"] == "waiting_human" and up["review"]["outcome"] == "forwarded"
    summary = engine.get("acme", queued["run_id"])["review"]
    assert summary["redo"] is None and summary["redo_used"] == 0 and summary["current"]["comment"] == "표를 다시 보세요."
    assert summary["redo_left"] == 0  # 검수 자료·실행·보드·승인 카드가 같은 값이다(판단 단계가 없다)


def _gateless(monkeypatch) -> None:
    def save(context):
        saved = versions.save_draft(context.workspace, context.ctx, artifact_type="content_plan", title="기획",
                                    artifact_id=(context.previous or {}).get("artifact_id"), data={"schema_version": 1, "playbook_version": "test.flow@1", **context.outputs["write"]})
        versions.mark_checked(context.workspace, context.ctx, saved["artifact_id"], saved["version"])
        return {"artifact_id": saved["artifact_id"], "version": saved["version"]}

    playbook = Playbook(id="test.flow", version="1", title="시험", agent="content", produces=("content_plan",), requires=(),
                        args_schema={"type": "object"},
                        steps=(Step("write", "judge", schema=lambda context: {"type": "object"}), Step("save", "code", run=save)))
    real = playbooks.find
    monkeypatch.setattr(playbooks, "find", lambda playbook_id: playbook if playbook_id == "test.flow" else real(playbook_id))


def test_a_playbook_without_a_gate_is_reviewed_before_it_ends(acme, board, monkeypatch, loose_types):
    _gateless(monkeypatch)
    from haven_marketing.runner import inbox

    run = to_review(board, playbook="test.flow", args={}, profile="haven-content", result={"n": 1})
    assert run["current_step"] is None and open_review(run)["versions"][0]["version"] == 1
    assert inbox.unread("acme") == []  # 검수 중: 아직 사람에게 올라온 결과가 아니다
    back = decide(board, run, "redo", REDO)
    assert back["step"] == "write"
    assert inbox.unread("acme") == []  # 돌려보낸 판은 끝난 결과가 아니다
    caller = worker(board, run["kanban_task_id"], "haven-content")
    engine.next_step("acme", run["id"], caller, board)
    assert engine.submit("acme", run["id"], {"n": 2}, caller, board)["status"] == "reviewing"
    passed = open_review(engine.get("acme", run["id"]))["versions"]
    assert [ref["version"] for ref in passed] == [2]  # 다시 만든 판만 검수한다(실제 플레이북처럼 같은 산출물의 새 판)
    done = decide(board, engine.get("acme", run["id"]), "pass", PASS)
    assert done["status"] == "succeeded" and board.cards[run["kanban_task_id"]]["status"] == "done"
    assert [{"artifact_id": item["artifact_id"], "version": item["version"]} for item in inbox.unread("acme")] == passed


def test_a_gateless_result_cancelled_under_review_never_shows_as_finished(acme, board, monkeypatch, loose_types):
    from haven_marketing.runner import inbox

    _gateless(monkeypatch)
    run = to_review(board, playbook="test.flow", args={}, profile="haven-content", result={"n": 1})
    found = open_review(run)
    controls.cancel("acme", run["id"], board)
    assert inbox.unread("acme") == []
    with pytest.raises(RunError, match="이미 끝났다"):  # 늦은 판정도 거절된다
        controls.decide_review("acme", found["id"], "pass", PASS,
                               Caller(actor="agent", agent="haven-cmo", worker_task=found["task_id"]), board)
    assert inbox.unread("acme") == []


@pytest.mark.parametrize(("mode", "profile", "own"), [("solo", "haven-cmo", True), ("team", "haven-performance", False)])
def test_solo_mode_review_is_recorded_as_the_cmo_rereading_its_own_result(acme, board, mode, profile, own):
    from haven_marketing import settings

    settings.save_global({"team_mode": mode})
    approved_brief(acme)
    run = to_review(board, playbook="tracking.build", args={"items": ITEMS}, profile=profile)
    assert run["agent"] == ("cmo" if own else "performance")
    assert open_review(run)["self_review"] is own and open_review(run)["reviewer"] == "haven-cmo"


@pytest.mark.parametrize(("mode", "profile"), [("team", "haven-content"), ("solo", "haven-cmo")])
@pytest.mark.parametrize("book", ["content.plan", "copy.write", "creative.brief"])
def test_a_redo_of_an_edit_to_an_existing_result_saves_the_next_version_of_it(acme, board, mode, profile, book):
    """게이트 없는 기존 산출물 수정: 다시 요청 뒤 다시 저장은 이 실행이 앞서 저장한 판의 다음 판이다(다른 작성자와의 경합 검사는 그대로)."""
    from planning import approved_strategy
    from test_content import produce

    from haven_marketing import settings

    approved_strategy(acme)
    made = {name: produce(acme, name) for name in ("content.plan", "copy.write", "creative.brief")}
    settings.save_global({"team_mode": mode})
    queued = engine.start(book, "acme", {"artifact_id": made[book]}, engine.USER, board=board)
    caller = worker(board, queued["kanban_task_id"], profile)
    fixtures = json.loads((Path(__file__).resolve().parents[2] / "evals/judge-fixtures.json").read_text(encoding="utf-8"))
    reply = engine.next_step("acme", queued["run_id"], caller, board)
    while reply["status"] == "running":
        reply = engine.submit("acme", queued["run_id"], fixtures[book + "/" + reply["step"]], caller, board)
    assert reply["status"] == "reviewing", reply
    back = decide(board, engine.get("acme", queued["run_id"]), "redo", REDO)
    caller = worker(board, queued["kanban_task_id"], profile)
    reply = engine.next_step("acme", queued["run_id"], caller, board) if back["status"] == "running" else back
    while reply["status"] == "running":
        reply = engine.submit("acme", queued["run_id"], fixtures[book + "/" + reply["step"]], caller, board)
    assert reply["status"] == "reviewing", reply  # 예전에는 자기 v2 와 번호가 부딪혀 waiting_human/save 에 멈췄다
    run = engine.get("acme", queued["run_id"])
    assert [ref["artifact_id"] for ref in open_review(run)["versions"]] == [made[book]]
    assert decide(board, run, "pass", PASS)["status"] == "succeeded"


@pytest.mark.parametrize("other_writer", [True, False])
def test_after_a_redo_switching_the_edit_target_checks_the_new_target_as_read(acme, board, other_writer):
    """다시 요청 뒤 대상을 바꿔 이어 하면(resume 의 artifact_id) 새 대상을 읽은 때의 다음 판을 기대한다: 다른 작성자가 먼저
    저장했으면 덮지 않고 멈추고, 없으면 정상으로 저장한다."""
    from planning import approved_strategy
    from test_content import produce

    from haven_marketing.state import versions as stored

    approved_strategy(acme)
    produce(acme, "content.plan")
    first, second = produce(acme, "copy.write"), produce(acme, "copy.write")
    fixtures = json.loads((Path(__file__).resolve().parents[2] / "evals/judge-fixtures.json").read_text(encoding="utf-8"))
    queued = engine.start("copy.write", "acme", {"artifact_id": first}, engine.USER, board=board)
    caller = worker(board, queued["kanban_task_id"], "haven-content")
    reply = engine.next_step("acme", queued["run_id"], caller, board)
    while reply["status"] == "running":
        reply = engine.submit("acme", queued["run_id"], fixtures["copy.write/" + reply["step"]], caller, board)
    decide(board, engine.get("acme", queued["run_id"]), "redo", REDO)
    caller = worker(board, queued["kanban_task_id"], "haven-content")
    engine.next_step("acme", queued["run_id"], caller, board)
    for _ in range(3):
        reply = engine.submit("acme", queued["run_id"], {}, caller, board)
    assert (reply["status"], reply["reason"]["kind"]) == ("waiting_human", "budget_exhausted")
    controls.resume("acme", queued["run_id"], board, args={"artifact_id": second})
    caller = worker(board, queued["kanban_task_id"], "haven-content")
    reply = engine.next_step("acme", queued["run_id"], caller, board)  # 새 대상(second v1)을 읽었다
    if other_writer:
        produce(acme, "copy.write", artifact_id=second)  # 그 사이 다른 실행이 second v2 를 저장했다
    while reply["status"] == "running":
        reply = engine.submit("acme", queued["run_id"], fixtures["copy.write/" + reply["step"]], caller, board)
    latest = [item["version"] for item in stored.list_versions(acme, second)]
    if other_writer:
        assert reply["status"] == "waiting_human" and latest == [1, 2]  # 다른 작성자의 v2 를 덮지 않았다
    else:
        assert reply["status"] == "reviewing" and latest == [1, 2]  # 정상으로 second v2 를 저장했다
