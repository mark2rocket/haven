"""작업 보드의 열(부록 C.1 "작업 보드의 열"): 단계 → 열 표가 카탈로그 전체를 덮고, 실행 상태로 열·표시·내 차례가 정해진다."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from conftest import approved_brief
from test_rest_m2 import DRAFT

from haven_marketing import board_lanes, enums, playbooks
from haven_marketing.runner import engine
from haven_marketing.runner.reconcile import reconcile


def test_the_lane_table_covers_every_step_of_every_catalog_playbook_and_nothing_else():
    catalog = {(entry["id"], step["key"]) for entry in playbooks.catalog() for step in entry["steps"]}
    table = {(book, step) for book, steps in board_lanes.LANES.items() for step in steps}
    assert len(playbooks.catalog()) == 12
    assert table == catalog
    assert {lane for steps in board_lanes.LANES.values() for lane in steps.values()} <= set(enums.values("board_lane"))


def test_each_playbook_moves_forward_through_the_lanes_and_gates_wait_in_review():
    order = list(enums.values("board_lane"))
    for entry in playbooks.catalog():
        lanes = [board_lanes.LANES[entry["id"]][step["key"]] for step in entry["steps"]]
        assert lanes == sorted(lanes, key=order.index), entry["id"]
        assert all(board_lanes.LANES[entry["id"]][step["key"]] == "review" for step in entry["steps"] if step["type"] == "gate")
        if not any(step["type"] == "judge" for step in entry["steps"]):
            assert "planning" not in lanes, entry["id"]


def run(status: str, step: str = "fetch", reason: dict | None = None) -> dict:
    return {"status": status, "playbook_id": "research.run", "current_step": step, "reason": reason}


def card(status: str, kind: str | None = None) -> dict:
    return {"status": status, "block_kind": kind}


@pytest.mark.parametrize(("given", "kanban", "tag", "started", "expected"), [
    (run("succeeded", "save"), None, None, True, ("done", None, False)),
    (run("cancelled"), None, None, True, ("done", "cancelled", False)),
    (run("failed", "scope"), None, None, True, ("planning", "failed", False)),
    (run("failed", "load"), None, None, False, ("ready", "failed", False)),  # 단계를 하나도 실행하지 않았다
    (run("interrupted", "extract"), None, "input_needed", True, ("working", "interrupted", True)),  # 태그보다 상태가 먼저다
    (run("interrupted", "gone"), None, "input_needed", True, ("working", "interrupted", True)),  # 표에 없는 단계: 시작한 일
    (run("running", "gone"), card("running"), None, True, ("working", None, False)),
    (run("failed", "gone"), None, None, False, ("ready", "failed", False)),
    (run("succeeded", "gone"), None, None, True, ("done", None, False)),
    (run("cancelled", "gone"), None, None, True, ("done", "cancelled", False)),
    (run("waiting_human", "verify", {"kind": "approval"}), card("blocked", "needs_input"), "approval", True, ("review", None, True)),
    (run("waiting_human", "verify", {"kind": "check_failed"}), card("blocked", "needs_input"), "input_needed", True,
     ("planning", None, True)),
    (run("queued", "load"), card("ready"), None, False, ("ready", None, False)),
    (run("queued", "load"), card("blocked", "dependency"), None, False, ("ready", "dependency", False)),
    (run("running", "scope"), card("running"), None, True, ("planning", None, False)),
    (run("running", "fetch"), card("running"), None, True, ("working", None, False)),
    (run("running", "verify"), None, None, True, ("review", None, False)),
    (run("running", "fetch"), card("running"), "stalled", True, ("working", "stalled", True)),
    (run("running", "fetch"), card("blocked", "transient"), None, True, ("working", "blocked", False)),
    (run("running", "fetch"), card("blocked", "needs_input"), None, True, ("planning", None, True)),
    (run("running", "fetch"), card("review"), None, True, ("review", None, True)),
])
def test_a_run_is_placed_by_its_state_first_then_its_card(given, kanban, tag, started, expected):
    placed = board_lanes.place(given, card=kanban, tag=tag, started=started)
    assert (placed["lane"], placed["flag"], placed["turn"]) == expected
    # 표에 없는 단계로 열을 정했을 때만 단계 확인 불가다. 시작 전·끝난 일은 단계와 무관하다.
    assert placed["step_known"] == (given["current_step"] != "gone" or placed["lane"] in ("ready", "done"))
    assert placed["block_kind"] == ("transient" if placed["flag"] == "blocked" else None)


def test_the_board_places_real_runs_where_they_stopped(api, acme, board, monkeypatch):
    approved_brief(acme)
    worker = lambda started: engine.Caller(actor="agent", agent="haven-cmo", worker_task=started["kanban_task_id"])  # noqa: E731

    def drive(started: dict) -> None:
        board.claim(started["kanban_task_id"])
        engine.next_step("acme", started["run_id"], worker(started), board)

    queued = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "줄 서 있는 일"}})
    drafting = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "초안을 쓰는 일"}})
    drive(drafting)
    gated = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "승인을 기다리는 일"}})
    drive(gated)
    engine.submit("acme", gated["run_id"], DRAFT, worker(gated), board)
    closed = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "카드가 닫힌 일"}})
    drive(closed)
    board.cards[closed["kanban_task_id"]]["status"] = "done"  # 실행 밖에서 닫혔다 → 중단
    cancelled = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "취소한 일"}})
    api.post(f"/runs/{cancelled['run_id']}/cancel")
    stuck = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "막힌 일"}})
    drive(stuck)
    board.cards[stuck["kanban_task_id"]].update(status="blocked", block_kind="capability")

    def refuse(**_card):
        raise RuntimeError("칸반이 응답하지 않는다")
    monkeypatch.setattr(board, "create_card", refuse)
    api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "시작도 못 한 일"}}, status=409)
    reconcile(board, now=datetime.now(timezone.utc) + timedelta(seconds=1))

    cards = {item["run_id"]: item for item in api.get("/projects/acme/board")["cards"]}
    (failed,) = [item for item in cards.values() if item["status"] == "failed"]
    placed = {run_id: (item["status"], item["lane"], item["flag"], item["turn"], item["block_kind"]) for run_id, item in cards.items()}
    assert placed == {
        queued["run_id"]: ("queued", "ready", None, False, None),
        drafting["run_id"]: ("running", "working", None, False, None),
        gated["run_id"]: ("waiting_human", "review", None, True, None),
        closed["run_id"]: ("interrupted", "working", "interrupted", True, None),
        cancelled["run_id"]: ("cancelled", "done", "cancelled", False, None),
        stuck["run_id"]: ("running", "working", "blocked", False, "capability"),
        failed["run_id"]: ("failed", "ready", "failed", False, None),  # 엔진은 첫 단계를 적지만 시작한 적이 없다
    }
