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


def test_the_review_states_the_ui_will_use_are_the_plugins_own_responses(api, acme, board, monkeypatch, profiles):
    from haven_marketing import hermes_host

    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)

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
    brief = approved_brief(acme)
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
    naming = next(item for item in api.get("/inbox", project="acme")["items"] if item["type"] == "naming_table")
    table = api.get(f"/artifacts/{naming['artifact_id']}/versions/1")
    table["deps_hash_map"] = {_fixed(key, names): value for key, value in table["deps_hash_map"].items()}
    seen = _fixed({
        "table": table,
        "agents": api.get("/agents"),
        "inbox": api.get("/inbox", project="acme"),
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
    seen["content"] = _content(api, acme, board, brief, names)
    seen["closed"] = _closed(api, board, monkeypatch, lapsed["id"], names)
    if os.environ.get("HAVEN_WRITE_UI_FIXTURES"):
        REVIEW_FIXTURE.write_text(json.dumps(seen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(REVIEW_FIXTURE.read_text(encoding="utf-8")) == seen


def _content(api, acme, board, brief, names):
    """실제 콘텐츠 기획의 검수 중·다시 만드는 중·완료를 같은 실행에서 읽는다."""
    from planning import approved_strategy
    from test_content import FIXTURES

    strategy = approved_strategy(acme, brief)
    started = engine.start("content.plan", "acme", {"strategy_id": strategy}, engine.USER, board=board)
    rid, task = started["run_id"], started["kanban_task_id"]
    names.update({strategy: "strategy", rid: "r-plan", task: "t-plan"})

    def write(again=False):
        caller = worker(board, task, "haven-content")
        reply = engine.next_step("acme", rid, caller, board)
        while reply["status"] == "running":
            result = FIXTURES["content.plan/" + reply["step"]]
            if again and reply["step"] == "outline":
                result = {**result, "purpose": "첫 러닝화 구매"}
            reply = engine.submit("acme", rid, result, caller, board)
        run = engine.get("acme", rid)
        review = open_review(run)
        names[review["id"]] = f"rev-plan-{review['round']}"
        names[review["task_id"]] = f"t-review-plan-{review['round']}"
        return run

    run = write()
    aid = open_review(run)["versions"][0]["artifact_id"]
    names[aid] = "plan"

    def snapshot():
        return {
            "unread": api.get("/inbox", project="acme")["unread"],
            "artifact": next(a for a in api.get("/projects/acme/artifacts")["artifacts"] if a["artifact_id"] == aid),
            "card": next(c for c in api.get("/projects/acme/board")["cards"] if c["run_id"] == rid),
        }

    states = {"reviewing": snapshot()}
    decide(board, run, "redo", REDO)
    states["returning"] = snapshot()
    decide(board, write(again=True), "redo", "대상 고객을 한 번 더 확인해 주세요.")
    states["done"] = snapshot()
    run = api.get(f"/runs/{rid}")
    states["reviews"] = run["reviews"]
    states["review"] = run["review"]
    states["versions"] = [api.get(f"/artifacts/{aid}/versions/{v['version']}") for v in states["done"]["artifact"]["versions"]]
    for version in states["versions"]:
        version["deps_hash_map"] = {_fixed(key, names): value for key, value in version["deps_hash_map"].items()}
    assert states["review"]["current"]["refusal"] and len(states["versions"]) == 2
    return _fixed(states, names)


def _closed(api, board, monkeypatch, timeout, names):
    """실행별 팀 흐름에서 의견 없이 닫힌 사건만 모은다."""
    from haven_marketing import agents
    from haven_marketing.runner import controls
    from haven_marketing.state.workspace import StateError

    runs = {"timeout": timeout}
    for kind, status in (("worker_gave_up", "blocked"), ("card_closed", "done"), ("run_cancelled", None)):
        run = to_review(board)
        runs[kind] = run["id"]
        if status:
            board.cards[open_review(run)["task_id"]].update(status=status, block_kind=None)
            reconcile(board)
        else:
            controls.cancel("acme", run["id"], board)

    def unavailable(*args, **kwargs):
        raise StateError("검수자 없음")

    for kind, target, method in (("no_reviewer", agents, "require_enabled"), ("error", board, "create_card")):
        started = engine.start("brief.create", "acme", {"request": ORIGINAL}, CMO, board=board)
        caller = worker(board, started["kanban_task_id"])
        runs[kind] = started["run_id"]
        engine.next_step("acme", runs[kind], caller, board)
        with monkeypatch.context() as patch:
            patch.setattr(target, method, unavailable)
            engine.submit("acme", runs[kind], DRAFT, caller, board)
    items = [{**ITEMS[0], "tokens": {**ITEMS[0]["tokens"], "date": "261225"}, "landing_url": "https://acme.example/winter"}]
    routine = engine.start("tracking.build", "acme", {"items": items}, engine.Caller(actor="system"), origin="routine")
    runs["unattended"] = routine["run_id"]
    events = []
    for kind, rid in runs.items():
        flow = api.get("/projects/acme/team-flow", run_id=rid, limit=100)
        event = next(e for e in flow["items"] if e["kind"] == "review" and e["close_reason"])
        assert event["close_reason"]["kind"] == kind
        names.setdefault(rid, "r-" + kind)
        names.setdefault(event["review_id"], "rev-" + kind)
        for i, ref in enumerate(event["versions"]):
            names.setdefault(ref["artifact_id"], f"art-{kind}-{i}")
        events.append(event)
    fixed = _fixed(events, names)
    for event in fixed:
        event["artifacts"].sort(key=lambda ref: ref["artifact_id"])
    return fixed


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


def test_approval_with_guesses_without_a_verdict(api, acme):
    from planning import waiting_plan

    plan = waiting_plan(acme)
    aid, = plan["reason"]["approval_ids"]
    card = api.get(f"/approvals/{aid}")
    assert card["warnings"] and card["review"]["current"]["status"] == "lapsed"
    names = {aid: "approval-plan", plan["run_id"]: "run", card["artifact_id"]: "plan",
             card["review"]["current"]["id"]: "review-plan"}
    names.update({item["artifact_id"]: item["type"] for item in api.get("/projects/acme/artifacts")["artifacts"]
                  if item["type"] in ("strategy", "brief")})
    detail = api.get(f"/artifacts/{card['artifact_id']}/versions/1")
    for row in (card, card["artifact"], detail):
        row["deps_hash_map"] = {_fixed(key, names): value for key, value in row["deps_hash_map"].items()}
    seen = _fixed({"inbox": api.get("/inbox", project="acme"), "approval": card, "detail": detail}, names)
    api.post(f"/approvals/{aid}/approve")
    approved = api.get(f"/artifacts/{card['artifact_id']}/versions/1")
    assert approved["status"] == "approved" and approved["data"] == detail["data"]
    artifact = next(a for a in api.get("/projects/acme/artifacts")["artifacts"] if a["artifact_id"] == card["artifact_id"])
    seen["approved"] = _fixed(artifact, names)
    seen["approved_inbox"] = _fixed(api.get("/inbox", project="acme"), names)
    approved["deps_hash_map"] = {_fixed(key, names): value for key, value in approved["deps_hash_map"].items()}
    seen["approved_detail"] = _fixed(approved, names)
    fixture = REVIEW_FIXTURE.with_name("plan-review-states.json")
    if os.environ.get("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(seen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == seen
