"""PoC 실행기: 작업자 세션이 바뀌어도 Haven이 쥔 상태에서 현재 단계가 나온다."""
from __future__ import annotations

import pytest

from haven_marketing.runner import poc


class FakeBoard:
    def __init__(self) -> None:
        self.cards: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.own: str | None = None
        self.refusing: set[str] = set()  # Hermes가 받아들이지 않는 동작: "block" | "complete" | "release"

    def create_card(self, *, title, body, assignee, idempotency_key) -> str:
        task_id = f"t_{len(self.cards) + 1}"
        self.cards[task_id] = {"status": "ready", "block_kind": None, "assignee": assignee, "body": body}
        self.own = task_id
        return task_id

    def card_status(self, task_id):
        card = self.cards[task_id]
        return {"status": card["status"], "block_kind": card["block_kind"]}

    def release_card(self, task_id) -> bool:
        if "release" in self.refusing:
            return False
        self.cards[task_id]["status"] = "ready"
        self.calls.append(("release", task_id))
        return True

    def block_own_card(self, reason) -> None:
        self._refuse_if_told("block")
        self.cards[self.own].update(status="blocked", block_kind="needs_input")
        self.calls.append(("block", reason))

    def complete_own_card(self, summary) -> None:
        self._refuse_if_told("complete")
        self.cards[self.own]["status"] = "done"
        self.calls.append(("complete", summary))

    def _refuse_if_told(self, action: str) -> None:
        if action in self.refusing:
            raise RuntimeError(f"kanban_{action}: task is not running")


@pytest.fixture
def board() -> FakeBoard:
    return FakeBoard()


def _start(board, playbook="poc.two_step") -> dict:
    return poc.start_run(playbook, {}, "demo", "haven-producer", board)


def _reload(run) -> dict:
    return poc.load_run(run["project_id"], run["id"])


def test_start_creates_a_queued_run_and_a_card_for_the_assignee(board):
    run = _start(board)
    assert run["status"] == "queued"
    assert run["current_step"] == "draft"
    assert run["origin"] == "user"
    assert board.cards[run["kanban_task_id"]]["assignee"] == "haven-producer"
    assert poc.find_run_by_task(run["kanban_task_id"])["id"] == run["id"]


def test_the_whole_run_judge_then_gate_then_done(board):
    run = _start(board)

    step = poc.next_step(_reload(run), board)
    assert (step["status"], step["step_key"], step["type"]) == ("running", "draft", "judge")
    assert step["schema"]["required"] == ["title"]

    waiting = poc.submit(_reload(run), {"title": "봄 캠페인"}, board)
    assert waiting["status"] == "waiting_human"
    assert _reload(run)["status"] == "waiting_human"
    assert board.card_status(run["kanban_task_id"]) == {"status": "blocked", "block_kind": "needs_input"}

    approved = poc.approve_gate("demo", run["id"], board)
    assert approved["released"] is True
    assert _reload(run)["status"] == "running"

    # 막힘을 풀면 Hermes는 새 작업자 세션을 띄운다. 새 세션은 haven_next 부터 다시 부른다.
    done = poc.next_step(_reload(run), board)
    assert done["status"] == "succeeded"
    finished = _reload(run)
    assert finished["status"] == "succeeded" and finished["ended_at"]
    assert board.card_status(run["kanban_task_id"])["status"] == "done"
    assert [call[0] for call in board.calls] == ["block", "release", "complete"]


def test_a_result_that_breaks_the_schema_is_returned_with_the_violations(board):
    run = _start(board)
    poc.next_step(_reload(run), board)

    rejected = poc.submit(_reload(run), {"name": "틀린 필드"}, board)

    assert rejected["status"] == "rejected"
    assert rejected["attempt"] == 2
    assert any("title" in violation for violation in rejected["violations"])
    assert _reload(run)["current_step"] == "draft"  # 단계는 넘어가지 않는다


def test_the_retry_budget_runs_out_into_waiting_for_a_human(board):
    run = _start(board)
    poc.next_step(_reload(run), board)
    replies = [poc.submit(_reload(run), {}, board) for _ in range(poc.JUDGE_RETRY_BUDGET + 1)]

    assert [reply["status"] for reply in replies] == ["rejected", "rejected", "waiting_human"]
    assert _reload(run)["status"] == "waiting_human"
    assert board.card_status(run["kanban_task_id"])["status"] == "blocked"


def test_submit_is_refused_until_the_step_instruction_was_fetched(board):
    run = _start(board)
    with pytest.raises(poc.RunError, match="haven_next"):
        poc.submit(_reload(run), {"title": "순서 건너뛰기"}, board)


def test_submit_is_refused_while_waiting_at_a_gate(board):
    run = _start(board)
    poc.next_step(_reload(run), board)
    poc.submit(_reload(run), {"title": "봄 캠페인"}, board)
    with pytest.raises(poc.RunError):
        poc.submit(_reload(run), {"title": "게이트 우회"}, board)


def test_asking_again_at_an_unapproved_gate_stays_waiting(board):
    run = _start(board)
    poc.next_step(_reload(run), board)
    poc.submit(_reload(run), {"title": "봄 캠페인"}, board)
    assert poc.next_step(_reload(run), board)["status"] == "waiting_human"
    assert _reload(run)["current_step"] == "confirm"


def test_approving_a_run_that_is_not_waiting_is_refused(board):
    run = _start(board)
    with pytest.raises(poc.RunError, match="승인을 기다리는 실행이 아니다"):
        poc.approve_gate("demo", run["id"], board)


def test_a_playbook_with_two_gates_stops_twice(board):
    run = _start(board, "poc.two_gates")
    poc.next_step(_reload(run), board)
    poc.submit(_reload(run), {"title": "초안"}, board)
    poc.approve_gate("demo", run["id"], board)
    assert poc.next_step(_reload(run), board)["step_key"] == "revise"
    assert poc.submit(_reload(run), {"title": "수정안"}, board)["status"] == "waiting_human"
    poc.approve_gate("demo", run["id"], board)
    assert poc.next_step(_reload(run), board)["status"] == "succeeded"


@pytest.mark.parametrize("project", ["../escape", "a/b", "", "UPPER", ".hidden"])
def test_project_names_cannot_leave_the_workspace(board, project):
    with pytest.raises(poc.RunError, match="프로젝트"):
        poc.start_run("poc.two_step", {}, project, "haven-producer", board)
    assert board.cards == {}


def test_an_unknown_playbook_is_refused(board):
    with pytest.raises(poc.RunError, match="없는 플레이북"):
        poc.start_run("brief.create", {}, "demo", "haven-producer", board)


def test_changed_runs_reports_runs_touched_after_the_cursor(board):
    cursor = poc.now_ns()
    run = _start(board)
    newest, changed = poc.changed_runs(cursor)
    assert [item["id"] for item in changed] == [run["id"]]
    assert poc.changed_runs(newest) == (newest, [])


def test_a_card_hermes_refuses_to_block_is_reported_and_blocked_on_the_next_call(board):
    run = _start(board)
    poc.next_step(_reload(run), board)
    board.refusing = {"block"}

    with pytest.raises(poc.RunError, match="칸반 카드를 바꾸지 못했다: kanban_block"):
        poc.submit(_reload(run), {"title": "봄 캠페인"}, board)
    assert _reload(run)["status"] == "waiting_human"  # 게이트에 닿은 사실은 Haven이 쥔다
    assert board.card_status(run["kanban_task_id"])["status"] == "ready"

    board.refusing = set()
    assert poc.next_step(_reload(run), board)["status"] == "waiting_human"
    assert board.card_status(run["kanban_task_id"])["status"] == "blocked"


def test_a_card_hermes_refuses_to_complete_is_reported_and_completed_on_the_next_call(board):
    run = _start(board)
    poc.next_step(_reload(run), board)
    poc.submit(_reload(run), {"title": "봄 캠페인"}, board)
    poc.approve_gate("demo", run["id"], board)
    board.refusing = {"complete"}

    with pytest.raises(poc.RunError, match="칸반 카드를 바꾸지 못했다: kanban_complete"):
        poc.next_step(_reload(run), board)
    assert _reload(run)["status"] == "succeeded"
    assert board.card_status(run["kanban_task_id"])["status"] != "done"

    board.refusing = set()
    assert poc.next_step(_reload(run), board)["status"] == "succeeded"
    assert board.card_status(run["kanban_task_id"])["status"] == "done"


def test_an_approval_is_not_recorded_when_the_card_cannot_be_released(board):
    run = _start(board)
    poc.next_step(_reload(run), board)
    poc.submit(_reload(run), {"title": "봄 캠페인"}, board)
    board.refusing = {"release"}

    with pytest.raises(poc.RunError, match="칸반 카드를 풀지 못해"):
        poc.approve_gate("demo", run["id"], board)

    waiting = _reload(run)
    assert (waiting["status"], waiting["current_step"]) == ("waiting_human", "confirm")


def test_an_approval_goes_through_when_the_card_was_already_moved_on(board):
    """사용자가 Hermes 화면에서 카드를 직접 풀었으면 풀 것이 없다. 승인은 반영한다."""
    run = _start(board)
    poc.next_step(_reload(run), board)
    poc.submit(_reload(run), {"title": "봄 캠페인"}, board)
    board.cards[run["kanban_task_id"]]["status"] = "ready"
    board.refusing = {"release"}

    assert poc.approve_gate("demo", run["id"], board)["status"] == "running"
