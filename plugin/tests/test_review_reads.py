"""CMO 검수(6단계)의 읽기: 보드 열, 팀 흐름, 옛 실행, 화면 노드용 실제 응답 자료(ui/test/review-states.json)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from conftest import BASE, approved_brief
from test_board_lanes import _fixed
from test_review import CMO, DRAFT, ITEMS, ORIGINAL, PASS, REDO, decide, open_review, to_review, worker

from haven_marketing import board_lanes
from haven_marketing.approvals import cards
from haven_marketing.runner import engine
from haven_marketing.runner import review as review_module
from haven_marketing.runner.reconcile import reconcile
from haven_marketing.state import reviews, team_flow
from haven_marketing.state.workspace import Workspace

def test_reads_board_lane_team_flow_and_old_runs(acme, board):
    old = engine.start("brief.create", "acme", {"request": ORIGINAL}, CMO)  # 카드 없는 옛 흐름처럼: 검수 전
    assert engine.get("acme", old["run_id"])["review"] == {"recorded": False, "current": None, "redo": None, "redo_used": 0,
                                                            "redo_left": 1}
    run = to_review(board)
    assert board_lanes.place(run, card=None, tag=None, started=True)["lane"] == "review"
    decide(board, run, "redo", REDO)
    redoing = engine.get("acme", run["id"])
    assert board_lanes.place(redoing, card=None, tag=None, started=True)["lane"] == "working"
    with Workspace("acme").read() as db:
        page = team_flow.page(db, "acme", agent=None, artifact_id=None, run_id=run["id"], limit=50, cursor=None)
    flow = [item for item in page["items"] if item["kind"] == "review"]
    assert [(item["status"], item.get("verdict")) for item in reversed(flow)] == [("open", None), ("decided", "redo")]
    assert flow[0]["comment"] == REDO and flow[0]["self_review"] is True
    assert reviews.summary([], redo_open=True)["recorded"] is False


# ui/test/review-states.json 은 이 플러그인이 실제로 낸 응답이다(ID·시각·해시만 고정 값으로 바꾼다). 응답이 바뀌면 여기서 실패한다.
# 다시 쓰기: HAVEN_WRITE_UI_FIXTURES=1 로 이 테스트를 돌린다.
REVIEW_FIXTURE = Path(__file__).resolve().parents[2] / "ui" / "test" / "review-states.json"


def test_the_review_states_the_ui_will_use_are_the_plugins_own_responses(api, acme, board):
    def start(request: str, playbook: str = "brief.create", args: dict | None = None) -> dict:
        started = api.post("/runs", {"project": "acme", "playbook": playbook, "args": args or {"request": request}})
        caller = worker(board, started["kanban_task_id"], "haven-cmo" if playbook == "brief.create" else "haven-performance")
        reply = engine.next_step("acme", started["run_id"], caller, board)
        if reply.get("type") == "judge":
            engine.submit("acme", started["run_id"], DRAFT, caller, board)
        return engine.get("acme", started["run_id"])

    redo = start("다시 요청 뒤 그대로 올린 일")
    decide(board, redo, "redo", REDO)
    caller = worker(board, redo["kanban_task_id"])
    engine.next_step("acme", redo["id"], caller, board)
    engine.submit("acme", redo["id"], {**DRAFT, "constraints": [*DRAFT["constraints"], "할인 문구 금지"]}, caller, board)
    redo = engine.get("acme", redo["id"])
    material = review_module.materials("acme", open_review(redo))
    passed = decide(board, redo, "pass", PASS)
    lapsed = start("검수가 끝나지 못한 일")
    reconcile(board, now=datetime.fromisoformat(open_review(lapsed)["opened_at"]) + timedelta(seconds=601))
    reviewing = start("CMO가 검수하는 일")  # 한도를 넘긴 판정 뒤에 연다: 아직 검수 중이다
    approved_brief(acme)
    tables = start("", "tracking.build", {"items": ITEMS})  # 판단 단계 없음: 다시 요청은 받지 않는다
    refused = decide(board, tables, "redo", "표를 다시 보세요.")
    before = engine.start("brief.create", "acme", {"request": "검수가 생기기 전처럼 판단 중인 일"}, engine.USER)

    names: dict[str, str] = {}
    for label, run_id in (("redo", redo["id"]), ("reviewing", reviewing["id"]), ("lapsed", lapsed["id"]),
                          ("tables", tables["id"]), ("before", before["run_id"])):
        run = engine.get("acme", run_id)
        names[run_id] = f"r-{label}"
        if run["kanban_task_id"]:
            names[run["kanban_task_id"]] = f"t-{label}"
        for item in run["reviews"]:
            names[item["id"]] = f"rev-{label}-{item['round']}"
            if item["task_id"]:
                names[item["task_id"]] = f"t-review-{label}-{item['round']}"
    approvals = {f"approval-{label}": api.get(f"/approvals/{card['id']}") for label, card in (
        ("redo", next(c for c in cards.open_cards(acme) if c["artifact_id"] == open_or_last(redo))),
        ("lapsed", next(c for c in cards.open_cards(acme) if c["artifact_id"] == open_or_last(lapsed))))}
    for label, card in approvals.items():
        names[card["id"]] = label
    names[material["read_token"]] = "read-token"  # 검수 ID 로 만든 표라 실행마다 다르다
    with acme.read() as db:  # 그 밖의 카드·산출물은 만든 순서로 이름을 붙인다
        for i, row in enumerate(db.execute("SELECT id FROM approval WHERE project_id='acme' ORDER BY created_at, rowid")):
            names.setdefault(row["id"], f"a-{i}")
        for i, row in enumerate(db.execute("SELECT id FROM artifact WHERE project_id='acme' ORDER BY created_at, rowid")):
            names.setdefault(row["id"], f"art-{i}")
    seen = _fixed({
        "board": api.get("/projects/acme/board"),
        "runs": {label: api.get(f"/runs/{run_id}") for label, run_id in (
            ("redo", redo["id"]), ("reviewing", reviewing["id"]), ("lapsed", lapsed["id"]), ("tables", tables["id"]),
            ("before", before["run_id"]))},
        **approvals,
        "team_flow": api.get("/projects/acme/team-flow", run_id=redo["id"], limit=100),
        "review_read": material, "review_submit": passed, "review_submit_refused": refused,
    }, names)
    for card in seen["board"]["cards"]:  # 한 실행이 만든 산출물들의 순서는 무작위 ID 순이다: 유형으로 고정한다
        card["artifacts"].sort(key=lambda item: item["type"])
    lanes = {card["run_id"]: (card["status"], card["lane"], card["turn"], card["review"]["recorded"]) for card in seen["board"]["cards"]}
    assert lanes["r-reviewing"] == ("reviewing", "review", False, True) and lanes["r-before"][3] is False
    assert seen["approval-lapsed"]["review"]["current"]["close_reason"]["kind"] == "timeout"
    if os.environ.get("HAVEN_WRITE_UI_FIXTURES"):
        REVIEW_FIXTURE.write_text(json.dumps(seen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(REVIEW_FIXTURE.read_text(encoding="utf-8")) == seen


def open_or_last(run: dict) -> str:
    return engine.get("acme", run["id"])["reviews"][-1]["versions"][0]["artifact_id"]


def test_an_open_app_closes_an_overdue_review_with_no_other_read(api, acme, board, monkeypatch):
    """화면이 아무것도 다시 읽지 않아도, 열린 이벤트 연결이 한도를 재고 의견 없음으로 닫은 줄을 이벤트로 낸다."""
    from test_review_lapse import _Later

    from haven_marketing import hermes_host, rest

    run = to_review(board)
    monkeypatch.setattr(hermes_host, "ws_authorized", lambda _ws: True)
    monkeypatch.setattr(rest, "board", lambda: board)
    _Later(monkeypatch, 601)
    with api.raw.websocket_connect(f"{BASE}/events") as socket:
        seen = []
        for _ in range(40):  # 한도를 잰 줄들이 다 나올 때까지(시간 제한은 pytest 쪽)
            seen.append(json.loads(socket.receive_text()))
            if any(event["type"] == "approval.created" for event in seen):
                break
    assert [event["type"] for event in seen][:2] == ["review.closed", "run.updated"]
    assert seen[0]["payload"]["detail"]["reason"]["kind"] == "timeout"
    assert engine.get("acme", run["id"])["status"] == "waiting_human"
