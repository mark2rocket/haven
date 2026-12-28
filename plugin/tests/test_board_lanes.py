"""작업 보드의 열(부록 C.1 "작업 보드의 열"): 단계 → 열 표가 카탈로그 전체를 덮고, 실행 상태로 열·표시·내 차례가 정해진다."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import approved_brief, pass_review
from test_rest_m2 import DRAFT
from test_research_run import web  # noqa: F401  (fixture)

from haven_marketing import board_lanes, enums, playbooks
from haven_marketing.runner import engine
from haven_marketing.runner.reconcile import reconcile


def test_the_lane_table_covers_every_step_of_every_catalog_playbook_and_nothing_else():
    catalog = {(entry["id"], step["key"]) for entry in playbooks.catalog() for step in entry["steps"]}
    table = {(book, step) for book, steps in board_lanes.LANES.items() for step in steps}
    assert len(playbooks.catalog()) == 14
    assert board_lanes.LANES["custom.run"] == {"draft": "working", "save": "review", "approve": "review"}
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
    # CMO 검수(6단계): 검수 중은 검수 열(사람의 차례 아님, 실행 카드는 막혀 있다). 다시 요청으로 다시 만드는 중은 진행중이다.
    (run("reviewing", "save"), card("blocked", "needs_input"), None, True, ("review", None, False)),
    ({**run("running", "scope"), "review": {"current": {"outcome": "returned"}}}, card("running"), None, True, ("working", None, False)),
    ({**run("running", "scope"), "review": {"current": {"outcome": "forwarded"}}}, card("running"), None, True, ("planning", None, False)),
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
    pass_review("acme", gated["run_id"], board)
    reviewing = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "CMO가 검수하는 일"}})
    drive(reviewing)
    engine.submit("acme", reviewing["run_id"], DRAFT, worker(reviewing), board)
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
        reviewing["run_id"]: ("reviewing", "review", None, False, None),  # CMO 검수 중: 사람의 차례가 아니다
        closed["run_id"]: ("interrupted", "working", "interrupted", True, None),
        cancelled["run_id"]: ("cancelled", "done", "cancelled", False, None),
        stuck["run_id"]: ("running", "working", "blocked", False, "capability"),
        failed["run_id"]: ("failed", "ready", "failed", False, None),  # 엔진은 첫 단계를 적지만 시작한 적이 없다
    }


# 화면 테스트(ui/test/board.test.tsx·team.test.tsx)가 쓰는 작업 보드 응답은 이 플러그인이 실제로 낸 것이다.
# 실행 ID·카드 ID·시각·입력 해시만 고정 값으로 바꿔 파일에 두고, 응답이 바뀌면 여기서 실패한다.
# 다시 쓰기: HAVEN_WRITE_UI_FIXTURES=1 로 이 테스트를 돌린다.
UI_FIXTURE = Path(__file__).resolve().parents[2] / "ui" / "test" / "board-states.json"
DIGEST = re.compile(r"\b[0-9a-f]{64}\b")
MOMENT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)?$")


def _fixed(value, names: dict[str, str]):
    if isinstance(value, dict):
        return {key: _fixed(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [_fixed(item, names) for item in value]
    if isinstance(value, str):
        if MOMENT.match(value):
            return "2026-12-01T00:00:00+00:00"
        for real, name in names.items():
            value = value.replace(real, name)
        return DIGEST.sub("0" * 64, value)  # 입력 해시는 실행마다 다른 ID를 품는다
    return value


def test_the_board_states_the_ui_tests_use_are_the_plugins_own_responses(api, web, acme, board, monkeypatch):
    from test_research_run import CMO, REPORT, USER, start

    from haven_marketing.connectors import access

    # 읽기 권한을 거둔 리서치: 출처 읽기에서 사람을 기다린다(입력 필요).
    access.set_level("researcher", "builtin_chromium", "none", USER)
    waiting = start()
    engine.submit("acme", waiting["run_id"], {"questions": ["질문"], "urls": [REPORT]}, CMO)
    # 다시 시켜도 움직이지 않는 브리프: 정체.
    stalled = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "멈춘 일"}})
    board.claim(stalled["kanban_task_id"])
    engine.next_step("acme", stalled["run_id"], engine.Caller(actor="agent", agent="haven-cmo", worker_task=stalled["kanban_task_id"]), board)
    reconcile(board, now=datetime.now(timezone.utc) + timedelta(minutes=11))
    board.claim(stalled["kanban_task_id"])
    reconcile(board, now=datetime.now(timezone.utc) + timedelta(minutes=11))
    # 취소한 브리프: 완료 열.
    cancelled = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "취소한 일"}})
    api.post(f"/runs/{cancelled['run_id']}/cancel")

    names = {waiting["run_id"]: "r-input", stalled["run_id"]: "r-stalled", cancelled["run_id"]: "r-cancelled",
             stalled["kanban_task_id"]: "t-stalled", cancelled["kanban_task_id"]: "t-cancelled"}
    seen = _fixed({"board": api.get("/projects/acme/board"), "inbox": api.get("/inbox", project="acme"),
                   "input": api.get(f"/runs/{waiting['run_id']}")}, names)
    placed = {card["run_id"]: (card["status"], card["tag"], card["lane"], card["flag"], card["turn"]) for card in seen["board"]["cards"]}
    assert placed == {"r-input": ("waiting_human", "input_needed", "planning", None, True),
                      "r-stalled": ("running", "stalled", "working", "stalled", True),
                      "r-cancelled": ("cancelled", None, "done", "cancelled", False)}
    def refuse(**_card):
        raise RuntimeError("작업 카드를 만들지 못했습니다")

    monkeypatch.setattr(board, "create_card", refuse)
    api.post("/runs", {"project": "acme", "playbook": "brief.create",
                       "args": {"request": "  새 캠페인  브리프를 써 주세요.\n할인은 빼 주세요.  "}}, status=409)
    failed = next(c for c in api.get("/projects/acme/board")["cards"] if c["flag"] == "failed")
    rid = failed["run_id"]
    run = next(r for r in api.get("/projects/acme/runs")["runs"] if r["id"] == rid)
    seen["failed"] = _fixed({"card": failed, "run": run}, {rid: "r-failed"})
    if os.environ.get("HAVEN_WRITE_UI_FIXTURES"):
        UI_FIXTURE.write_text(json.dumps(seen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(UI_FIXTURE.read_text(encoding="utf-8")) == seen
