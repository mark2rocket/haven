"""성과 요약의 시작 시점, 모델 경계, 재계산, 완료 사본."""
import json
import os
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

import pytest
from conftest import delete_index, read_log
from test_board_lanes import _fixed
from test_custom_tasks import CREATE
from test_folders import folder, state
from test_performance import DASHBOARD, FIRST, HEADER, IMPORTS, upload
from test_review import CMO, PASS, USER, decide, open_review, worker

from haven_marketing import playbooks
from haven_marketing.contracts import artifact_types
from haven_marketing.evidence import store
from haven_marketing.runner import agent_tools, controls, engine
from haven_marketing.state import layout, projects, versions

BOOK = "perf.summarize"
TYPE = "performance_summary"
START = {"project": "acme", "playbook": BOOK, "args": {}}
TEXT = {"summary": "지출과 전환이 함께 늘었습니다.", "cautions": ["매체가 보고한 수치이며 증분 효과가 아닙니다."]}
PRIVATE = "겨울 신제품"


def test_refuse_before_creation(api, acme, tools, hermes):
    api.post("/runs", START, status=409)
    hermes.profile = "haven-performance"
    assert "CMO" in tools("haven_start", START)["error"]
    hermes.profile = "haven-cmo"
    assert "성과" in tools("haven_start", START)["error"]
    key = upload(api)
    for args, reason in [({"date_from": "2026-12-08"}, "기간"), ({"date_to": "2026-02-30"}, "날짜"),
                         ({"date_from": "2026-12-10", "date_to": "2026-12-01"}, "종료일")]:
        assert reason in tools("haven_start", {**START, "args": args})["error"]
    with pytest.raises(engine.RunError, match="증분 CSV"):
        engine.start("lift.analyze", "acme", {"import_evidence_id": key, "channel": "meta"}, CMO, board=tools.board)
    upload(api, name="중복.csv")
    refusal = tools("haven_start", START)["error"]
    assert all(part in refusal for part in ("겨울.csv", "중복.csv", "가져오기 목록에서 한쪽을 빼 주세요"))
    assert not engine.list_runs("acme") and not tools.board.cards


def test_numbers_match_the_dashboard():
    from haven_marketing.folders.documents import performance_value

    cases = Path(__file__).resolve().parents[2] / "ui/test/performance-format.json"
    for key, value, currency, expected in json.loads(cases.read_text(encoding="utf-8")):
        assert performance_value(key, value, currency) == expected


def test_selected_files_survive_queue_replay_and_review(api, acme, board):
    first = upload(api)
    other = upload(api, HEADER + "2026-12-07,google,검색,110,900,30,5,550\n", "검색.csv")
    args = {"date_from": "2026-12-07"}
    expected = api.get(DASHBOARD, **args)["output"]
    queued = engine.start(BOOK, "acme", args, CMO, board=board)
    rid = queued["run_id"]
    api.post(f"{IMPORTS}/{first}/exclude")
    upload(api, name="추가.csv")
    delete_index()
    caller = worker(board, queued["kanban_task_id"], "haven-performance")
    assert engine.next_step("acme", rid, caller, board)["input"]["rows"] == expected["rows"]
    api.post(f"{IMPORTS}/{other}/exclude")
    assert engine.submit("acme", rid, TEXT, caller, board)["status"] == "reviewing"
    assert decide(board, engine.get("acme", rid), "pass", PASS)["status"] == "succeeded"
    (unread,) = api.get("/inbox", project="acme")["unread"]
    assert unread["type"] == TYPE
    aid = unread["artifact_id"]
    data = versions.read_data(acme, aid)
    assert data["output"] == expected and expected["total"]["spend"] == 310
    assert data["files"] == [{"evidence_id": key, "content_hash": store.get("acme", key)["content_hash"]}
                             for key in (first, other)]
    assert store.get("acme", data["calc_evidence_id"])["calc"]["output"] == expected
    assert PRIVATE not in json.dumps(agent_tools.read("acme", aid), ensure_ascii=False)
    trust = api.get("/projects/acme/trust")
    assert trust["contract_pass_rate"] == {"total": 1, "count": 1, "rate": 1}
    assert trust["evidence_ratio"]["total"] == 0
    assert all(r["type"] != TYPE for entry in playbooks.catalog() for r in entry["requires"])
    api.post("/custom-tasks", {**CREATE, "reads": [TYPE]}, status=400)
    route = "/projects/acme/exports"
    saved = api.post(route, {"artifact_id": aid, "format": "html"})
    html = api.get(route + "/" + saved["file"]).text
    assert PRIVATE in html and TEXT["summary"] in html
    api.post(route, {"artifact_id": aid, "format": "csv"}, status=409)
    doc = next((folder() / "5 분석").glob("성과 요약*.md")).read_text()
    assert PRIVATE in doc and TEXT["summary"] in doc and PASS in doc and "310" in doc
    for copy in (doc, html):
        for word in ("겨울.csv", "2026-12-06 ~ 2026-12-07", "검색.csv", "매체별", "주별", "캠페인별",
                     "310원", "8건", "39원", "3.71배", "객단가", "주 시작일", "Meta", "Google", "2%"):
            assert word in copy
        for internal in (aid, first, other, TYPE, "AOV", "perf.overview", "content_hash", "evidence_id", "week_start", "spend"):
            assert internal not in copy
    assert "<table" in html


def begin(api, board):
    key = upload(api, FIRST.replace("1000", ""))
    queued = engine.start(BOOK, "acme", {}, CMO, board=board)
    caller = worker(board, queued["kanban_task_id"], "haven-performance")
    rid = queued["run_id"]
    return key, rid, caller, engine.next_step("acme", rid, caller, board)


def test_saved_contract(api, acme, board):
    key, rid, caller, _ = begin(api, board)
    engine.submit("acme", rid, TEXT, caller, board)
    ref, = open_review(engine.get("acme", rid))["versions"]
    data = versions.read_data(acme, **ref)

    def refused(candidate, kind):
        with pytest.raises(artifact_types.ContractViolation) as error:
            versions.save_draft(acme, USER, title="변경", artifact_type=TYPE, data=candidate)
        assert kind in [v["kind"] for v in error.value.violations]
        assert PRIVATE not in json.dumps(error.value.violations, ensure_ascii=False)

    for group in ("rows", "daily", "weekly", "campaigns"):
        changed = deepcopy(data)
        changed["output"][group][0]["spend"] += 1
        refused(changed, "calc_mismatch")
    refused({**data, "files": [{"evidence_id": key, "content_hash": "0" * 64}]}, "snapshot_changed")
    refused({**data, "period": {**data["period"], "date_to": "2026-12-10"}}, "calc_record_mismatch")
    bad = deepcopy(data)
    bad["output"]["campaigns"][0]["campaign"] = [PRIVATE]
    refused(bad, "schema")
    refused({**data, "calculator": {**data["calculator"], "version": "2.0.0"}}, "calc_mismatch")
    for patch in [{"summary": "약 ２배"}, {"cautions": ["Ⅲ"]}]:
        refused({**data, "interpretation": {**TEXT, **patch}}, "number_in_text")
    for patch in [{"summary": "가" * 2001}, {"cautions": ["가" * 501]}, {"cautions": []}, {"notes": ""}]:
        refused({**data, "interpretation": {**TEXT, **patch}}, "schema")
    (layout.evidence_dir("acme", key) / "source.csv").write_text("바뀜")
    refused(data, "snapshot_changed")


def test_damage_retries_without_reselecting(api, acme, board):
    key, rid, caller, draft = begin(api, board)
    (layout.evidence_dir("acme", key) / "table.json").write_text("{}")
    upload(api)
    for attempt in range(1, 4):
        assert draft["attempt"] == attempt and PRIVATE not in json.dumps(draft, ensure_ascii=False)
        draft = engine.submit("acme", rid, TEXT, caller, board)
    assert draft["reason"]["kind"] == "budget_exhausted"
    with pytest.raises(engine.RunError):
        controls.resume("acme", rid, board, args={"date_to": "2026-12-07"})
    assert not versions.list_versions(acme)
    assert PRIVATE not in json.dumps(read_log(), ensure_ascii=False)


def test_model_requests_and_screen_responses(api, acme, tools, hermes):
    from runpy import run_path

    root = Path(__file__).resolve().parents[2]
    fake = run_path(str(root / "scripts/fake-llm.py"))
    hermes.profile = "haven-cmo"
    excluded = upload(api, name="보류.csv")
    api.post(f"{IMPORTS}/{excluded}/exclude")
    key = upload(api, FIRST.replace("1000", ""))
    queued = tools("haven_start", START)
    rid, card = queued["run_id"], queued["kanban_task_id"]
    names = {rid: "run_summary", card: "task_summary", key: "ev_source", str(Path.home()): "~"}
    states = {}

    def capture(label):
        states[label] = {"run": api.get("/runs/" + rid), "board": api.get("/projects/acme/board"),
                         "inbox": api.get("/inbox", project="acme")}

    def ask(result, tool):
        names = (tool, "haven_review_read" if tool == "haven_review_submit" else "haven_next")
        body = {"messages": [{"role": "tool", "content": json.dumps(result, ensure_ascii=False)}],
                "tools": [{"type": "function", "function": {"name": name}} for name in names]}
        assert PRIVATE not in json.dumps(body, ensure_ascii=False)
        decision = fake["decide"](body)
        assert decision["tool"][0] == tool
        return decision["tool"][1]

    capture("queued")
    assert queued["assignee"] == "haven-performance"
    for i, verdict in enumerate(("redo", "pass"), 1):
        tools.as_worker("haven-performance", card)
        draft = tools("haven_next")
        assert "매체가 보고한 수치이며 증분 효과가 아닙니다" in draft["instruction"]
        assert set(draft["input"]) == {"rows", "daily", "weekly", "warnings", "daily_included", "unused_files"}
        assert draft["input"]["unused_files"]["excluded"] == 1
        assert draft["input"]["daily_included"] is True
        assert draft["input"]["warnings"] and "/campaigns" not in str(draft)
        if i == 2:
            assert "더 분명히" in draft["feedback"]["review_comment"]
        capture("writing" if i == 1 else "redo")
        first = ask(draft, "haven_submit")
        refusal = tools("haven_submit", first)
        assert refusal["status"] == "rejected" and refusal["violations"][0]["kind"] == "number_in_text"
        retry = ask(refusal, "haven_submit")
        if i == 2:
            retry["result"] = TEXT
        assert tools("haven_submit", retry)["status"] == "reviewing"
        item = open_review(engine.get("acme", rid))
        aid = item["versions"][0]["artifact_id"]
        data = versions.read_data(acme, aid)
        names.update({aid: "art_summary", item["id"]: f"rev_{i}", item["task_id"]: f"task_review_{i}",
                      data["calc_evidence_id"]: "ev_calc"})
        tools.as_worker("haven-cmo", item["task_id"])
        materials = tools("haven_review_read")
        assert materials["results"][0]["data"]["output"] == draft["input"]
        review = ask(materials, "haven_review_submit")
        capture(f"reviewing_{i}")
        assert not states[f"reviewing_{i}"]["inbox"]["unread"]
        tools("haven_review_submit", {**review, "verdict": verdict, "comment": "추이를 더 분명히 써 주세요." if i == 1 else PASS})
    capture("done")
    assert states["done"]["run"]["status"] == "succeeded"
    assert [r["verdict"] for r in states["done"]["run"]["reviews"]] == ["redo", "pass"]
    assert states["done"]["inbox"]["unread"][0]["version"] == 2
    states["detail"] = api.get(f"/artifacts/{aid}/versions/2")
    states["calculation"] = api.get("/evidence/" + data["calc_evidence_id"])
    names[excluded] = "ev_excluded"
    states["evidence"] = api.get("/projects/acme/evidence")
    states["artifacts"] = api.get("/projects/acme/artifacts")
    states["folder"] = state(api)
    assert not states["folder"]["last_error"]
    assert PRIVATE in str(states["detail"]) and PRIVATE not in json.dumps(read_log(), ensure_ascii=False)
    for step in states["done"]["run"]["steps"]:
        assert PRIVATE not in (layout.workspace_dir("acme") / step["output_path"]).read_text()
    fixed = _fixed(states, names)
    fixture = root / "ui/test/performance-summary-states.json"
    if os.getenv("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(fixed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == fixed


def test_summary_and_its_calculation_are_not_media_plan_inputs(api, acme, board):
    from test_lift_playbooks import approved_plan
    from haven_marketing.contracts import recalc, store as contracts

    plan = approved_plan(acme)
    _, rid, caller, _ = begin(api, board)
    engine.submit("acme", rid, TEXT, caller, board)
    decide(board, engine.get("acme", rid), "pass", PASS)
    summary = next(item for item in versions.list_versions(acme) if item["type"] == TYPE)
    aid = summary["artifact_id"]
    result = api.post(f"/artifacts/{plan}/revisions", {"base_version": 1, "apply_lift": {"artifact_id": aid}}, status=409)
    assert "증분 분석이 아니다" in result["error"]
    for source in ("benchmark", "measured"):
        data = versions.read_data(acme, plan)
        data["channels"][0]["assumptions"]["incrementality"].update(
            source=source, evidence_id=versions.read_data(acme, aid)["calc_evidence_id"])
        data.update(recalc.compute_plan(data, contracts.load("acme")))
        with pytest.raises(artifact_types.ContractViolation) as error:
            versions.save_draft(acme, USER, artifact_type="media_plan", title="잘못된 근거", data=data)
        assert any(v["kind"] in ("evidence_type", "measured_mismatch") for v in error.value.violations)


def test_long_period_fits_all_model_tools(api, acme, tools, hermes):
    hermes.profile = "haven-cmo"
    days = [date(2025, 12, 1) + timedelta(days=i) for i in range(300)]
    rows = "".join(f"{day},{channel},{PRIVATE},{123456+i},{45678+i if channel == 'meta' else ''},1234,56,654321\n"
                   for i, day in enumerate(days) for channel in ("naver", "meta"))
    upload(api, HEADER + rows + f"{days[0]},naver,추가,10,,1,1,30\n")
    queued = tools("haven_start", START)
    tools.as_worker("haven-performance", queued["kanban_task_id"])
    draft = tools("haven_next")
    assert len(json.dumps(draft, ensure_ascii=False)) < 40_000
    assert "haven_submit" in draft["how"] and draft["schema"]["required"] == ["summary", "cautions"]
    inputs = draft["input"]
    assert inputs["daily_included"] is False and "daily" not in inputs and len(inputs["weekly"]) == 43
    assert inputs["warnings"] == [{"channel": "naver", "metric": "impressions", "missing_days": 300}]
    assert tools("haven_submit", {"result": {**TEXT, "cautions": ["일부 노출 수가 비었습니다."]}})["status"] == "reviewing"
    item = open_review(engine.get("acme", queued["run_id"]))
    tools.as_worker("haven-cmo", item["task_id"])
    review = tools("haven_review_read")
    aid = item["versions"][0]["artifact_id"]
    read = tools("haven_read", {"project": "acme", "artifact_id": aid})
    assert set(review["args"]) == {"period", "currency"}
    assert review["read_token"] and "haven_review_submit" in review["how"]
    assert read["data"]["output"] == review["results"][0]["data"]["output"] == inputs
    for response in (draft, review, read):
        serialized = json.dumps(response, ensure_ascii=False)
        assert len(serialized) < 40_000 and PRIVATE not in serialized
    data = versions.read_data(acme, aid)
    assert data["output"] == api.get(DASHBOARD)["output"] and len(data["output"]["daily"]) == 300
    altered = deepcopy(data)
    altered["missing_days"][0]["missing_days"] += 1
    with pytest.raises(artifact_types.ContractViolation):
        versions.save_draft(acme, USER, artifact_type=TYPE, title="변경", data=altered)
    tools("haven_review_submit", {"read_token": review["read_token"], "verdict": "pass", "comment": PASS})
    doc = next((folder() / "5 분석").glob("성과 요약*.md")).read_text()
    assert doc.startswith(f"# 성과 요약 · {days[0]} ~ {days[-1]}")
    assert "네이버 · 노출 수 · 300일 비어 있음" in doc and "/daily/" not in doc
    assert "매체가 보고한 수치이며 광고의 증분 효과를 뜻하지 않습니다." in doc


def test_too_many_weeks_refused_before_start(api, acme, tools, hermes):
    hermes.profile = "haven-cmo"
    upload(api, HEADER + "".join(f"{date(2020, 1, 6) + timedelta(weeks=i)},meta,{PRIVATE},100,900,30,5,550\n"
                                for i in range(300)))
    assert "기간을 줄여" in tools("haven_start", START)["error"]
    assert not engine.list_runs("acme") and not tools.board.cards


@pytest.mark.parametrize(("reason", "words"), [
    ("damaged", ("손상", "다시 가져")),
    ("excluded", ("뺀", "다시 넣")),
    ("currency_mismatch", ("통화", "USD")),
    ("empty", ("가져",)),
])
def test_no_usable_files_explains_recovery(api, acme, tools, hermes, reason, words):
    hermes.profile = "haven-cmo"
    if reason != "empty":
        key = upload(api)
        if reason == "damaged":
            (layout.evidence_dir("acme", key) / "source.csv").write_text("손상")
        elif reason == "excluded":
            api.post(f"{IMPORTS}/{key}/exclude")
        else:
            projects.update("acme", {"currency": "USD"}, USER)
    error = tools("haven_start", START)["error"]
    assert all(word in error for word in words)
    assert not engine.list_runs("acme") and not tools.board.cards


def test_unused_files_frozen_shown_and_counted_without_names(api, acme, tools, hermes):
    from test_imports import body

    hermes.profile = "haven-cmo"
    upload(api, name="원화.csv")
    projects.update("acme", {"currency": "USD"}, USER)
    broken = api.post(IMPORTS, body(FIRST, file_name="파손.csv", currency="USD"))["evidence_id"]
    (layout.evidence_dir("acme", broken) / "table.json").write_text("{}")
    excluded = api.post(IMPORTS, body(FIRST, file_name="보류.csv", currency="USD"))["evidence_id"]
    api.post(f"{IMPORTS}/{excluded}/exclude")
    api.post(IMPORTS, body(FIRST, file_name="사용.csv", currency="USD"))
    expected = [{"file_name": "파손.csv", "reason": "damaged"},
                {"file_name": "원화.csv", "reason": "currency_mismatch"},
                {"file_name": "보류.csv", "reason": "excluded"}]
    queued = tools("haven_start", START)
    assert queued["unused_files"] == expected
    api.post(f"{IMPORTS}/{excluded}/restore")
    delete_index()
    tools.as_worker("haven-performance", queued["kanban_task_id"])
    draft = tools("haven_next")
    assert draft["input"]["unused_files"] == {"total": 3, "damaged": 1, "excluded": 1, "currency_mismatch": 1}
    assert "빠진 자료" in draft["instruction"]
    assert tools("haven_submit", {"result": TEXT})["status"] == "reviewing"
    review = open_review(engine.get("acme", queued["run_id"]))
    aid = review["versions"][0]["artifact_id"]
    tools.as_worker("haven-cmo", review["task_id"])
    seen = tools("haven_review_read")
    read = tools("haven_read", {"project": "acme", "artifact_id": aid})
    assert seen["results"][0]["data"]["output"] == read["data"]["output"] == draft["input"]
    assert ".csv" not in json.dumps([draft, seen, read], ensure_ascii=False)
    tools("haven_review_submit", {"read_token": seen["read_token"], "verdict": "pass", "comment": PASS})
    data = versions.read_data(acme, aid)
    assert data["unused_files"] == expected and data["output"]["total"]["spend"] == 350
    with pytest.raises(artifact_types.ContractViolation):
        versions.save_draft(acme, USER, artifact_type=TYPE, title="삭제", data={**data, "unused_files": []})
    route = "/projects/acme/exports"
    saved = api.post(route, {"artifact_id": aid, "format": "html"})
    for doc in (api.get(route + "/" + saved["file"]).text, next((folder() / "5 분석").glob("성과 요약*.md")).read_text()):
        assert all(word in doc for word in ("쓰지 않은 파일", "파손.csv", "손상", "원화.csv", "통화가 다름", "보류.csv", "사용자가 뺌"))
        assert "매체가 보고한 수치이며 광고의 증분 효과를 뜻하지 않습니다." in doc
