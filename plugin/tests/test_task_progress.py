"""내 작업의 보드·홈·기본 검사 실패 안내에 쓰는 실제 응답."""
import json
import os
from pathlib import Path

from test_board_lanes import _fixed
from test_custom_run import DRAFT, begin
from test_custom_tasks import CREATE
from test_review import open_review

from haven_marketing import playbooks
from haven_marketing.evidence import store
from haven_marketing.runner import engine
from haven_marketing.state.workspace import Ctx


def test_task_progress(api, acme, board, monkeypatch):
    api.post("/custom-tasks", CREATE)
    names = {}
    seen = {}

    def start(label):
        caller, first = begin(board)
        rid = first["run_id"]
        names.update({rid: "r-" + label, caller.worker_task: "t-" + label})
        return caller, rid

    def progress():
        return {"board": api.get("/projects/acme/board"), "runs": api.get("/projects/acme/runs")}

    caller, rid = start("closed")
    board.cards[caller.worker_task]["status"] = "done"
    seen["interrupted"] = progress()
    assert seen["interrupted"]["board"]["cards"][0]["status"] == "interrupted"
    api.post(f"/runs/{rid}/cancel")
    caller, rid = start("failed")
    with monkeypatch.context() as patch:
        patch.setattr(playbooks, "find", lambda playbook_id: None)
        assert engine.next_step("acme", rid, caller, board)["status"] == "failed"
    seen["ended"] = progress()

    caller, rid = start("review")
    engine.submit("acme", rid, DRAFT, caller, board)
    review = open_review(engine.get("acme", rid))
    names.update({review["id"]: "rev-open", review["task_id"]: "t-cmo"})
    seen["reviewing"] = progress()
    api.post(f"/runs/{rid}/cancel")

    source = {"section": "요약", "evidence_id": "e_unknown"}
    for kind, patch in {
        "evidence_missing": {"sources": [source]},
        "required": {},
        "section": {"sources": [{**source, "section": "다른 항목"}]},
        "sections": {"sections": DRAFT["sections"][:1]},
        "schema": {"sections": [{"title": "요약", "body": "가" * 4001}]},
    }.items():
        caller, rid = start(kind)
        if kind == "required":
            store.save_page("acme", Ctx(run_id=rid), url="https://example.org/", final_url="https://example.org/",
                            title="근거", text="자료", links=[], via="builtin", sensitive=False)
        for _ in range(4):
            reply = engine.submit("acme", rid, {**DRAFT, **patch}, caller, board)
        assert reply["reason"]["kind"] == "budget_exhausted"
        seen[kind] = api.get("/inbox", project="acme")
        assert seen[kind]["items"][0]["reason"]["violations"][0]["kind"] == kind
        api.post(f"/runs/{rid}/cancel")

    data = _fixed(seen, names)
    fixture = Path(__file__).resolve().parents[2] / "ui/test/custom-task-progress.json"
    if os.environ.get("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == data
