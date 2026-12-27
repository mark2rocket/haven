"""채팅에서 고른 작업은 시작 판으로 작성·검수·승인된다."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import approved_brief, brief_data, read_log
from test_custom_tasks import CREATE, TASK
from test_review import CMO, PASS, REDO, USER, decide, open_review, worker

from haven_marketing import playbooks, roster
from haven_marketing.approvals import cards
from haven_marketing.evidence import store
from haven_marketing.runner import agent_tools, engine, review
from haven_marketing.state import index, layout, versions
from haven_marketing.state.workspace import Ctx, StateError

DRAFT = {"sections": [{"title": "요약", "body": "결과 원문 표식"}, {"title": "다음 주", "body": "모름"}], "sources": []}
START = {"playbook": "custom.run", "project": "acme", "args": {"task": TASK["name"]}}


def begin(board, name=TASK["name"]):
    queued = engine.start("custom.run", "acme", {"task": name}, CMO, board=board)
    caller = worker(board, queued["kanban_task_id"], "haven-performance")
    return caller, engine.next_step("acme", queued["run_id"], caller, board)


def test_start_refusals_and_chat_only(api, acme, tools, hermes):
    row = api.post("/custom-tasks", {**CREATE, "reads": ["brief"]})
    path = "/custom-tasks/" + row["id"]
    api.post("/runs", START, status=409)
    hermes.profile = "haven-performance"
    assert "CMO" in tools("haven_start", START)["error"]
    hermes.profile = "haven-cmo"
    assert TASK["name"] in tools("haven_start", {**START, "args": {"task": "없는 이름"}})["error"]
    assert "brief" in tools("haven_start", START)["error"]
    approved_brief(acme)
    api.post(path + "/archive", {"base_revision": 1})
    assert "error" in tools("haven_start", START)
    api.post(path + "/restore", {"base_revision": 2})
    original = layout.custom_tasks_dir() / (row["id"] + ".json")
    duplicate = original.with_name("task-" + "b" * 56 + ".json")
    duplicate.write_bytes(original.read_bytes())
    assert "error" in tools("haven_start", START)
    duplicate.write_text("{")
    assert "definition_error" in next(t for t in api.get("/custom-tasks")["tasks"] if t["id"] == duplicate.stem)
    roster.change_roster(lambda rows: next(r for r in rows if r["id"] == "performance").update(disabled=True))
    assert "꺼져" in tools("haven_start", START)["error"]
    assert engine.list_runs("acme") == [] and not tools.board.cards


def test_snapshot_survives_definition_loss_and_replay(api, acme, board):
    brief = approved_brief(acme)
    row = api.post("/custom-tasks", {**CREATE, "reads": ["brief"]})
    caller, start = begin(board)
    rid = start["run_id"]
    assert start["input"]["materials"][0]["data"]["goal"] == brief_data()["goal"]
    assert not start["input"]["web_allowed"]
    assert start["instruction"].endswith(TASK["instruction"])
    assert start["input"]["sections"] == TASK["sections"]
    path = "/custom-tasks/" + row["id"]
    api.put(path, {**TASK, "name": "새 이름", "instruction": "바뀐 글", "sections": ["새 항목"], "base_revision": 1})
    api.post(path + "/archive", {"base_revision": 2})
    file = layout.custom_tasks_dir() / (row["id"] + ".json")
    file.write_text("{")
    assert engine.next_step("acme", rid, caller, board) == start
    file.unlink()
    # 게이트웨이의 메모리가 전혀 없는 새 프로세스에서 기록만으로 단계를 다시 연다.
    replay = subprocess.check_output([sys.executable, "-c", """
import json
import sys
from haven_marketing.runner import engine
from haven_marketing.state import index

index.reindex()
caller = engine.Caller(actor="agent", agent="haven-performance", worker_task=sys.argv[2])
print(json.dumps(engine.next_step("acme", sys.argv[1], caller)))
""", rid, caller.worker_task], cwd=Path(__file__).resolve().parents[1])
    assert json.loads(replay) == start
    assert engine.submit("acme", rid, DRAFT, caller, board)["status"] == "reviewing"
    run = engine.get("acme", rid)
    assert run["args"] == START["args"] and run["task_revision"] == 1
    materials = review.materials("acme", open_review(run))
    assert "기본 검사만" in materials["check_summary"] and "계약 검사" not in str(materials)
    assert materials["task"]["instruction"] == TASK["instruction"]
    reply = decide(board, run, "pass", PASS)
    assert reply["status"] == "waiting_human"
    card = api.get("/approvals/" + reply["reason"]["approval_ids"][0])
    assert card["artifact"]["basic_checks_only"] and card["artifact"]["task_name"] == TASK["name"]
    assert list(card["artifact"]["deps_hash_map"]) == [brief + "#"]
    assert not versions.get(acme, card["artifact_id"], 1)["effective"]
    assert api.post("/approvals/" + card["id"] + "/approve")["run"]["status"] == "succeeded"
    index.reindex()
    assert versions.get(acme, card["artifact_id"])["task_id"] == row["id"]
    assert versions.verify(acme) == []
    logged = json.dumps(read_log(), ensure_ascii=False)
    assert TASK["instruction"] not in logged and "결과 원문 표식" not in logged


@pytest.mark.parametrize("patch", [
    {"sections": DRAFT["sections"][:1]}, {"sections": DRAFT["sections"][::-1]},
    {"sections": DRAFT["sections"] * 2}, {"sections": [{"title": "추가", "body": "기타"}, DRAFT["sections"][1]]},
    *({"sections": [{**DRAFT["sections"][0], "body": value}, DRAFT["sections"][1]]}
      for value in ("   ", 12, "가" * 4001)),
    {"sources": [{"section": "요약", "evidence_id": "unknown"}]},
    {"sources": [{"section": "모르는 항목", "evidence_id": "unknown"}]},
    {"extra": "결과 원문 표식"},
])
def test_basic_checks(api, acme, board, patch):
    api.post("/custom-tasks", CREATE)
    caller, start = begin(board)
    reply = engine.submit("acme", start["run_id"], {**DRAFT, **patch}, caller, board)
    assert reply["status"] == "rejected" and reply["attempts_left"] == 3
    assert not versions.list_versions(acme)
    assert "결과 원문 표식" not in str(read_log())


def test_only_custom_gets_three_retries(api, acme, board):
    api.post("/custom-tasks", CREATE)
    caller, start = begin(board)
    normal = engine.start("brief.create", "acme", {"request": "가을"}, CMO)
    for count, first, who in [(3, start, caller), (2, normal, CMO)]:
        assert first["attempts_left"] == count + 1
        for left in range(count, 0, -1):
            reply = engine.submit("acme", first["run_id"], {}, who, board)
            assert reply["status"] == "rejected" and reply["attempts_left"] == left
        stopped = engine.submit("acme", first["run_id"], {}, who, board)
        assert stopped["status"] == "waiting_human" and stopped["reason"]["kind"] == "budget_exhausted"
    api.post("/runs/" + start["run_id"] + "/resume", {"args": {"task": "다른 작업"}}, status=409)


def test_only_pages_opened_in_this_run(api, acme, board):
    api.post("/custom-tasks", CREATE)
    caller, start = begin(board)
    rid = start["run_id"]
    url = "https://example.org/"
    def page(run_id):
        return store.save_page("acme", Ctx(run_id=run_id), url=url, final_url=url, title="글", text="근거",
                               links=[], via="builtin", sensitive=False)["evidence_id"]
    other, current = page("run_other"), page(rid)
    for source in [[], [{"section": "요약", "evidence_id": other}], [{"section": "기타", "evidence_id": current}]]:
        assert engine.submit("acme", rid, {**DRAFT, "sources": source}, caller, board)["status"] == "rejected"
    valid = {**DRAFT, "sources": [{"section": "요약", "evidence_id": current}]}
    assert engine.submit("acme", rid, valid, caller, board)["status"] == "reviewing"


def test_separate_results_rewrite_and_redo(api, acme, board):
    tasks = [api.post("/custom-tasks", {**CREATE, "name": name, "request_key": key})
             for name, key in [("주간 보고", "a"), ("기획안", "b")]]
    ids = []
    for task in [*tasks, tasks[0]]:
        caller, start = begin(board, task["name"])
        rid = start["run_id"]
        assert engine.submit("acme", rid, DRAFT, caller, board)["status"] == "reviewing"
        waiting = decide(board, engine.get("acme", rid), "pass", PASS)
        ids.append(waiting["reason"]["artifact_ids"][0])
        assert api.post("/approvals/" + waiting["reason"]["approval_ids"][0] + "/approve")["run"]["status"] == "succeeded"
    assert ids[0] != ids[1] and ids[0] == ids[2]
    assert [versions.get(acme, i)["version"] for i in ids[:2]] == [2, 1]
    assert agent_tools.read("acme", ids[0])["task_id"] == tasks[0]["id"]
    assert all(a["basic_checks_only"] for a in agent_tools.read("acme")["artifacts"])
    assert not any(req.type == "custom_result" for key in playbooks.ids() for req in playbooks.find(key).requires)
    with pytest.raises(StateError):
        versions.save_draft(acme, USER, artifact_type="brief", title="브리프", data=brief_data(), deps=[ids[0] + "#"])

    caller, start = begin(board)
    rid = start["run_id"]
    assert engine.submit("acme", rid, DRAFT, caller, board)["status"] == "reviewing"
    assert decide(board, engine.get("acme", rid), "redo", REDO)["status"] == "running"
    for n in (4, 5):
        caller = worker(board, start["kanban_task_id"], "haven-performance")
        again = engine.next_step("acme", rid, caller, board)
        assert (REDO in again["instruction"] if n == 4 else again["feedback"]["comment"] == "다시 작성")
        changed = {**DRAFT, "sections": [{"title": "요약", "body": f"다시 쓴 {n}판"}, DRAFT["sections"][1]]}
        assert engine.submit("acme", rid, changed, caller, board)["status"] == "reviewing"
        run = engine.get("acme", rid)
        assert run["review"]["redo_left"] == 0
        waiting = decide(board, run, "redo", REDO)
        assert waiting["status"] == "waiting_human"
        card, = cards.open_cards(acme)
        assert (card["artifact_id"], card["version"]) == (ids[0], n)
        if n == 4:
            api.post("/approvals/" + card["id"] + "/request-changes", {"comment": "다시 작성"})
    assert versions.get(acme, ids[0])["version"] == 2
    api.post("/approvals/" + card["id"] + "/approve")
    assert versions.get(acme, ids[0])["version"] == 5


def test_custom_task_states(api, acme, tools, hermes):
    """ID와 시각·해시·임시 홈만 고정하고 화면이 쓰는 실제 응답을 대조한다."""
    import os
    from test_board_lanes import _fixed

    seen = {"empty": api.get("/custom-tasks"), "created": api.post("/custom-tasks", CREATE)}
    path = "/custom-tasks/" + seen["created"]["id"]
    seen["list"] = api.get("/custom-tasks")
    seen["duplicate"] = api.post("/custom-tasks", {**CREATE, "request_key": "again"}, status=409)
    member = seen["list"]["tasks"][0]["member"]
    pipe = api.post("/pipelines", {"name": "보고 준비", "request_key": "weekly", "description": "",
                                   "playbooks": [member, "brief.create"]})
    pipe_path = "/pipelines/" + pipe["id"]
    seen["pipeline"] = api.get(pipe_path, project="acme")
    hermes.profile = "haven-cmo"
    start = tools("haven_start", START)
    assert start["assignee"] == "haven-performance"
    assert start["step_title"] == "작성"
    rid = start["run_id"]
    names = {rid: "r-weekly", start["kanban_task_id"]: "t-weekly"}
    tools.as_worker(start["assignee"], start["kanban_task_id"])
    assert tools("haven_next")["instruction"].endswith(TASK["instruction"])
    submitted = tools("haven_submit", {"result": DRAFT})
    assert submitted["status"] == "reviewing"
    assert "기본 검사만" in submitted["check_summary"] and "내용·숫자는 검증되지 않았습니다" in submitted["check_summary"]
    seen["edited"] = api.put(path, {**TASK, "name": "새 이름", "base_revision": 1})
    seen["conflict"] = api.put(path, {**TASK, "base_revision": 1}, status=409)
    seen["archived"] = api.post(path + "/archive", {"base_revision": 2})
    seen["archived_member"] = api.get(pipe_path, project="acme")
    assert seen["archived_member"]["playbooks"][0]["unavailable_reason"] == "보관됨"
    seen["copy_error"] = api.post("/pipelines", {"name": "복사본", "request_key": "copy",
                                                 "copy_from": pipe["id"]}, status=400)
    seen["with_archived"] = api.get("/custom-tasks", include_archived=True)
    seen["reviewing"] = api.get("/runs/" + rid)
    assert [step["title"] for step in seen["reviewing"]["steps"]] == ["작성", "기본 검사와 저장", "내 승인"]
    assert seen["reviewing"]["step_title"] == "내 승인"
    current = open_review(seen["reviewing"])
    names.update({current["id"]: "rev-weekly", current["task_id"]: "t-review"})
    reply = tools.review(rid)
    assert reply["check_summary"] == submitted["check_summary"]
    approval = reply["reason"]["approval_ids"][0]
    names[approval] = "a-weekly"
    seen["board"] = api.get("/projects/acme/board")
    assert seen["board"]["cards"][0]["step_title"] == "내 승인"
    assert api.get("/projects/acme/runs")["runs"][0]["step_title"] == "내 승인"
    seen["inbox"] = api.get("/inbox", project="acme")
    seen["approval"] = api.get("/approvals/" + approval)
    aid = seen["approval"]["artifact_id"]
    seen["pending"] = api.get(f"/artifacts/{aid}/versions/1")
    assert api.post("/approvals/" + approval + "/approve")["run"]["status"] == "succeeded"
    seen["approved"] = api.get(f"/artifacts/{aid}/versions/1")
    seen["artifacts"] = api.get("/projects/acme/artifacts")
    seen["run"] = api.get("/runs/" + rid)
    assert seen["run"]["step_title"] is None
    for item in [seen["run"], seen["board"]["cards"][0], seen["inbox"]["items"][0], seen["approval"]["artifact"],
                 seen["approved"], seen["artifacts"]["artifacts"][0]]:
        assert item["basic_checks_only"] and item["task_name"] == TASK["name"] and item["task_revision"] == 1
    from test_folders import folder

    directory = folder()
    names[str(Path.home())] = "~"
    seen["folders"] = api.get("/folders")
    seen["folder_files"] = sorted(str(f.relative_to(directory)) for f in directory.rglob("*") if f.is_file())
    assert "7 내 작업/주간 보고 v1.md" in seen["folder_files"]
    assert seen["folders"]["projects"][0]["file_count"] == len(seen["folder_files"])
    seen["restored"] = api.post(path + "/restore", {"base_revision": 3})
    hermes.profile, hermes.worker_task = "haven-cmo", None
    damaged = tools("haven_start", {**START, "args": {"task": "새 이름"}, "pipeline": pipe["name"]})
    rid = damaged["run_id"]
    names.update({rid: "r-damaged", damaged["kanban_task_id"]: "t-damaged"})
    tools.as_worker(damaged["assignee"], damaged["kanban_task_id"])
    (layout.run_dir("acme", rid) / "custom-task.json").write_text("{")
    assert tools("haven_next")["reason"]["cancel_only"]
    seen["cancel_only"] = api.get("/runs/" + rid)
    assert seen["cancel_only"]["step_title"] == "작성"
    seen["cancel_inbox"] = api.get("/inbox", project="acme")
    assert seen["cancel_inbox"]["items"][0]["actions"] == ["cancel"]
    seen["cancel_board"] = api.get("/projects/acme/board")
    assert api.post(f"/runs/{rid}/cancel")["status"] == "cancelled"
    seen["team_flow"] = api.get("/projects/acme/team-flow", run_id=start["run_id"], limit=100)
    seen["reverted"] = api.put(path, {**TASK, "base_revision": 4})
    hermes.profile, hermes.worker_task = "haven-cmo", None
    again = tools("haven_start", {**START, "pipeline": pipe["name"]})
    rid = again["run_id"]
    tools.as_worker(again["assignee"], again["kanban_task_id"])
    tools("haven_next")
    assert tools("haven_submit", {"result": {}})["status"] == "rejected"
    names[again["kanban_task_id"]] = "t-next"
    seen["rewriting"] = api.get("/runs/" + rid)
    seen["rewriting_board"] = api.get("/projects/acme/board")
    from test_task_copies import PAGE, QUOTE, URL

    page = store.save_page("acme", Ctx(run_id=rid), url=URL, final_url=URL, title="주간 소식",
                           text=PAGE, via="aside", sensitive=True, links=[])
    eid = page["evidence_id"]
    draft = {"sections": [{"title": "요약", "body": QUOTE},
                          {"title": "다음 주", "body": "<script>예시</script>\n**다음 주**"}],
             "sources": [{"section": "요약", "evidence_id": eid}]}
    assert tools("haven_submit", {"result": draft})["status"] == "reviewing"
    approval = tools.review(rid)["reason"]["approval_ids"][0]
    names.update({eid: "e-weekly", rid: "r-next", approval: "a-next"})
    api.post("/approvals/" + approval + "/approve")
    seen["sourced"] = api.get(f"/artifacts/{aid}/versions/2")
    seen["evidence"] = api.get("/projects/acme/evidence")
    seen["recent"] = api.get(pipe_path, project="acme")
    (layout.custom_tasks_dir() / (seen["created"]["id"] + ".json")).write_text("{")
    seen["broken"] = api.get(pipe_path, project="acme")
    seen = _fixed(seen, names)
    fixture = Path(__file__).resolve().parents[2] / "ui/test/custom-task-states.json"
    if os.environ.get("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(seen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == seen


def test_one_material_per_type_in_creation_order(api, acme, board):
    from test_assets import import_batch

    first, second = import_batch(api)["reason"]["approval_ids"]
    for approval in (second, first):
        api.post(f"/approvals/{approval}/approve")
    api.post("/custom-tasks", {**CREATE, "reads": ["asset"]})
    _, start = begin(board)
    material, = start["input"]["materials"]
    assert material["artifact_id"] == "cr0002" and material["data"]["creative_code"] == "cr0002"


def test_refill_after_basis_change_keeps_the_task_revision(api, acme, board):
    from test_research_run import _new_goal

    brief = approved_brief(acme)
    task = api.post("/custom-tasks", {**CREATE, "reads": ["brief"]})
    caller, first = begin(board)
    rid = first["run_id"]
    _new_goal(acme, brief)
    assert engine.submit("acme", rid, DRAFT, caller, board)["status"] == "reviewing"
    pending = decide(board, engine.get("acme", rid), "pass", PASS)
    approval = api.get("/approvals/" + pending["reason"]["approval_ids"][0])
    assert approval["status"] == "drifted" and approval["changes"][0]["before_version"] == 1
    api.put("/custom-tasks/" + task["id"], {**TASK, "instruction": "바꾼 지시", "base_revision": 1})
    api.post("/runs/" + rid + "/retry-step")
    caller = worker(board, first["kanban_task_id"], "haven-performance")
    again = engine.next_step("acme", rid, caller, board)
    assert again["instruction"] == first["instruction"]
    assert again["input"]["materials"][0]["version"] == 2
    assert engine.submit("acme", rid, DRAFT, caller, board)["status"] == "reviewing"
    pending = decide(board, engine.get("acme", rid), "pass", PASS)
    new = api.get("/approvals/" + pending["reason"]["approval_ids"][0])
    assert new["status"] == "pending" and new["version"] == 2 and new["artifact"]["task_revision"] == 1


def test_worker_opens_a_page_and_must_cite_it(api, acme, hermes, tools, fake_cdp):
    from test_research_run import REPORT, PAGES

    hermes.chromium_endpoint = fake_cdp(PAGES).endpoint
    api.post("/custom-tasks", {**CREATE, "agent": "researcher"})
    hermes.profile = "haven-cmo"
    start = tools("haven_start", START)
    tools.as_worker(start["assignee"], start["kanban_task_id"])
    assert tools("haven_next")["input"]["web_allowed"]
    page = tools("haven_research_open", {"project": "acme", "url": REPORT})
    assert page["level"] == "L1"
    assert tools("haven_submit", {"result": DRAFT})["status"] == "rejected"
    cited = {**DRAFT, "sources": [{"evidence_id": page["evidence_id"], "section": "요약"}]}
    assert tools("haven_submit", {"result": cited})["status"] == "reviewing"
    assert tools.review(start["run_id"])["status"] == "waiting_human"


def test_basic_checks_never_raise_the_contract_rate(api, acme, board):
    from test_review import to_review

    api.post("/custom-tasks", CREATE)
    caller, start = begin(board)
    assert engine.submit("acme", start["run_id"], DRAFT, caller, board)["status"] == "reviewing"
    path = "/projects/acme/trust"
    assert api.get(path)["contract_pass_rate"] == {"count": 0, "total": 0, "rate": None}
    to_review(board)
    assert api.get(path)["contract_pass_rate"] == {"count": 1, "total": 1, "rate": 1}
