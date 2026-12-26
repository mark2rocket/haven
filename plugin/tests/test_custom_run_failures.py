"""내 작업 실행을 계속할 수 없을 때 작업자와 사람이 받는 안내."""
import json
import re

import pytest
from conftest import approved_brief
from test_custom_run import DRAFT, START
from test_custom_tasks import CREATE

from haven_marketing.runner import engine
from haven_marketing.runner.reconcile import reconcile
from haven_marketing.state import index, layout


@pytest.mark.parametrize("damage", ["material", "material_json", "snapshot", "missing", "shape", "other_task", "submit"])
def test_damage_reaches_the_person(api, acme, tools, hermes, board, damage):
    brief = approved_brief(acme)
    api.post("/custom-tasks", {**CREATE, "reads": ["brief"]})
    hermes.profile = "haven-cmo"
    start = tools("haven_start", START)
    rid, card = start["run_id"], start["kanban_task_id"]
    tools.as_worker(start["assignee"], card)
    if damage == "submit":
        assert tools("haven_next")["type"] == "judge"
    snapshot = layout.run_dir("acme", rid) / "custom-task.json"
    if damage.startswith("material"):
        file = layout.version_dir("acme", "brief", brief, 1) / "data.json"
        changed = {**json.loads(file.read_text()), "constraints": ["바뀜"]}
        file.write_text(json.dumps(changed) if damage == "material" else "{")
    elif damage == "other_task":
        snapshot.write_text(json.dumps({**json.loads(snapshot.read_text()), "id": "task-" + "e" * 56}))
    elif damage == "missing":
        snapshot.unlink()
    else:
        snapshot.write_text("{}" if damage == "shape" else "{")
    reply = tools("haven_submit", {"result": DRAFT}) if damage == "submit" else tools("haven_next")
    run = engine.get("acme", rid)
    assert run["status"] == "waiting_human" and reply["reason"] == run["reason"]
    message = run["reason"]["message"]
    assert ("읽을 자료" if damage.startswith("material") else "시작") in message
    assert "취소" in message and not re.search(r"[a-zA-Z_/]|재개", message)
    board.cards[card].update(status="blocked", block_kind=None)
    index.reindex()
    reconcile(board)
    item, = api.get("/inbox")["items"]
    assert item["title"] == message and item["actions"] == ["cancel"]
    for action in ("resume", "retry-step"):
        assert api.post(f"/runs/{rid}/{action}", status=409)["error"] == message
    assert api.post(f"/runs/{rid}/cancel")["status"] == "cancelled"
