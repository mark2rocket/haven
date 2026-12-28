"""REST·이벤트(부록 F): 화면이 쓰는 경로가 부록의 표와 같고, 한 줄기(프로젝트 → 브리프 → 추적 표 → 승인 → 내보내기)가 이 경로만으로 돈다."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from appendix import section, table_rows
from conftest import BASE, DASHBOARD, approved_brief, brief_data, pass_review, read_log
from starlette.websockets import WebSocketDisconnect

from haven_marketing import enums, hermes_host, playbooks
from haven_marketing.approvals import cards
from haven_marketing.roster import load_roster, packaged_roster_file
from haven_marketing.runner import engine
from haven_marketing.state import layout, versions
from haven_marketing.state.workspace import Ctx

DRAFT = {key: value for key, value in brief_data().items() if key not in ("schema_version", "playbook_version")}
ITEMS = [
    {"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"},
     "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"},
    {"level": "ad", "tokens": {"creative_code": "cr0001", "format": "img", "date": "261215"}, "creative_code": "cr0001"},
]


# ---- 부록과 코드 ----


def _route_tables() -> list[str]:
    """부록 F의 M1~M4 경로 표."""
    after_m1 = section("## F. 인터페이스").split("**M1 경로와 페이로드**")[1]
    m1, after_m2 = after_m1.split("**M2 경로와 페이로드**")
    m2, m3 = after_m2.split("**M3 경로와 페이로드**")
    m3, m4 = m3.split("**M4 경로와 페이로드**")
    return [m1, m2, m3, m4.split("\n\n기존 범용 경로")[0]]


def _documented_rows() -> dict[tuple[str, str], str]:
    """(메서드, 경로) → 응답 칸."""
    rows = {}
    for table in _route_tables():
        for row in table_rows(table):
            method, path = row[0].strip("`").split(" ", 1)
            key = (method, re.sub(r"\{[^}]+\}", "{}", path))
            assert key not in rows, f"두 번 적힌 경로: {key}"
            rows[key] = row[2]
    return rows


def _documented_routes() -> set[tuple[str, str]]:
    return set(_documented_rows())


def test_the_routes_are_exactly_the_ones_in_the_appendix(module):
    served = set()
    for route in module.router.routes:
        methods = getattr(route, "methods", None) or {"WS"}
        served |= {(method, re.sub(r"\{[^}]+\}", "{}", route.path)) for method in methods if method != "HEAD"}
    assert served == _documented_routes()


def test_every_m1_route_is_under_a_path_of_the_overview_table():
    overview = section("## F. 인터페이스").split("**M1 경로와 페이로드**")[0]
    listed = " ".join(row[1] for row in table_rows(overview))
    for _, path in _documented_routes():
        head = "/" + path.strip("/").split("/")[0]
        assert head in listed, path


def test_enums_and_playbooks_are_served_from_their_one_source(api):
    source = json.loads(Path(enums.__file__).with_name("enums.json").read_text(encoding="utf-8"))
    assert api.get("/enums") == {"enums": source["enums"], "labels": source["labels"]}
    selectable = [book for book in playbooks.catalog() if book["id"] != "custom.run"]
    assert len(selectable) == 12
    assert api.get("/playbooks") == {"playbooks": selectable}
    assert [item["id"] for item in api.get("/calc")["calculators"]] == [
        "naming.compose", "naming.lint", "utm.build", "utm.lint", "evidence.match", "mix.allocate", "mix.forecast", "mix.actuals", "perf.overview",
        "lift.design", "lift.two_group", "lift.geo_did",
        "copy.qa", "image.compose", "image.qa"]


def _requirements(cell: str) -> list[dict]:
    """C.5 의 "필요한 상위" 칸: `유형` 승인 → 승인된 유효 버전, `유형` → 유효 버전, `유형`(있으면) → 없어도 시작한다."""
    found = []
    for part in [] if cell == "—" else cell.split(", "):
        name, rest = re.fullmatch(r"`(\w+)`(.*)", part).groups()
        assert rest in (" 승인", "", "(있으면)"), part
        found.append({"type": name, "state": "approved" if rest == " 승인" else "effective", **({"optional": True} if rest == "(있으면)" else {})})
    return found


def test_the_playbook_catalog_is_the_appendix_list_for_what_is_implemented():
    """부록 C.5: 구현된 플레이북의 담당·산출물·선행 조건이 표와 같다."""
    agents = {agent.display_name: agent.id for agent in load_roster(packaged_roster_file()).agents}
    rows = {row[0].strip("`"): row for row in table_rows(section("### C.5 플레이북 목록과 선행 조건"))}
    assert len(rows) == 13 and sorted(rows) == playbooks.ids()
    agents["내 작업에서 지정"] = "task"
    for entry in playbooks.catalog():
        _, agent, produces, requires = rows[entry["id"]]
        assert entry["agent"] == agents[agent]
        assert entry["produces"] == [item.strip("` ") for item in produces.split(",")]
        assert entry["requires"] == _requirements(requires)
        # 게이트 유형(C.2)을 만드는 플레이북은 승인 게이트 하나로 끝나고, 비게이트 유형만 만드는 플레이북에는 게이트가 없다.
        gated = any(enums.is_gate_type(name) for name in entry["produces"])
        types = [step["type"] for step in entry["steps"]]
        assert types.count("gate") == (1 if gated else 0) and (types[-1] == "gate") == gated
        assert playbooks.find(entry["id"]).version == entry["version"]


def test_health_reports_plugin_and_hermes_versions(api, home, hermes):
    assert api.get("/health") == {
        "ok": True, "plugin": "haven-marketing", "version": "0.1.0",
        "hermes": {"version": "1.0.2", "commit": "750c82d8", "minimum": "1.0.2"}, "haven_home": str(home / ".haven"), "problems": [],
    }
    hermes.version = hermes_host.HermesVersion(version="1.0.1", commit=None)
    assert api.get("/health")["problems"] == ["Hermes 1.0.1 은 지원하지 않는다. 1.0.2 이상이 필요하다."]


# ---- 한 줄기 ----


def test_one_stem_runs_end_to_end_over_rest(api, board):
    """프로젝트 → 브리프(에이전트가 초안) → 승인 → 추적 표(인자만으로) → 승인 → 읽음 → 내보내기."""
    project = api.post("/projects", {"slug": "fall", "name": "가을 캠페인"})
    assert (project["id"], project["status"], project["currency"]) == ("fall", "active", "KRW")
    assert [item["slug"] for item in api.get("/projects")["projects"]] == ["fall"]
    assert api.patch("/projects/fall", {"name": "가을 신제품"})["name"] == "가을 신제품"

    # 브리프: 화면에서 시작하면 CMO 의 칸반 카드에 실린다. 작업자(에이전트)가 초안을 낸다.
    started = api.post("/runs", {"project": "fall", "playbook": "brief.create", "args": {"request": "가을 신제품 전환"}})
    assert started["status"] == "queued" and board.cards[started["kanban_task_id"]]["assignee"] == "haven-cmo"
    board.claim(started["kanban_task_id"])
    worker = engine.Caller(actor="agent", agent="haven-cmo", worker_task=started["kanban_task_id"])
    engine.next_step("fall", started["run_id"], worker, board)
    engine.submit("fall", started["run_id"], DRAFT, worker, board)
    pass_review("fall", started["run_id"], board)  # CMO 검수(6단계)가 그대로 올린다

    (item,) = api.get("/inbox")["items"]
    assert (item["tag"], item["ref"]["kind"], item["type"], item["origin"], item["run_id"]) == (
        "approval", "approval", "brief", "user", started["run_id"])
    card = api.get(f"/approvals/{item['ref']['id']}")
    assert (card["status"], card["artifact"]["status"], card["changes"], card["project_id"]) == ("pending", "in_review", [], "fall")
    approved = api.post(f"/approvals/{card['id']}/approve")
    assert approved["status"] == "approved" and approved["run"]["status"] == "succeeded"
    assert [event["action"] for event in approved["events"]] == ["approval.resolved", "artifact.status_changed"]
    assert board.cards[started["kanban_task_id"]]["status"] == "done" and api.get("/inbox")["items"] == []

    # 추적 표: 인자만으로. 퍼포먼스의 카드에 실리고, 작업자가 코드 단계를 돌려 게이트에서 멈춘다.
    tracking = api.post("/runs", {"project": "fall", "playbook": "tracking.build", "args": {"items": ITEMS}})
    board.claim(tracking["kanban_task_id"])
    engine.next_step("fall", tracking["run_id"], engine.Caller(actor="agent", agent="haven-performance",
                                                              worker_task=tracking["kanban_task_id"]), board)
    pass_review("fall", tracking["run_id"], board)
    run = api.get(f"/runs/{tracking['run_id']}")
    assert (run["status"], run["current_step"], [step["status"] for step in run["steps"]]) == (
        "waiting_human", "approve", ["succeeded", "succeeded", "succeeded", "succeeded", "running"])
    assert [entry["id"] for entry in api.get("/projects/fall/runs")["runs"]] == [tracking["run_id"], started["run_id"]]
    waiting = api.get("/inbox", project="fall")["items"]
    assert [entry["type"] for entry in waiting] == ["naming_table", "utm_table"]
    for entry in waiting:
        result = api.post(f"/approvals/{entry['ref']['id']}/approve")
    assert result["run"]["status"] == "succeeded"

    artifacts = {item["type"]: item for item in api.get("/projects/fall/artifacts")["artifacts"]}
    assert set(artifacts) == {"brief", "naming_table", "utm_table"}
    naming = artifacts["naming_table"]
    assert (naming["effective_version"], naming["versions"][0]["status"], naming["versions"][0]["read_at"]) == (1, "approved", None)
    version = api.get(f"/artifacts/{naming['artifact_id']}/versions/1")
    assert [row["name"] for row in version["data"]["rows"]] == ["acme_meta_conv_261215", "cr0001_img_261215"]
    assert (version["project_id"], version["approval_id"], version["effective"]) == ("fall", None, True)
    assert api.post(f"/artifacts/{naming['artifact_id']}/versions/1/read")["events"][0]["action"] == "artifact.read"
    assert api.post(f"/artifacts/{naming['artifact_id']}/archive")["archived"] is True
    assert api.post(f"/artifacts/{naming['artifact_id']}/archive", {"archived": False})["archived"] is False

    exported = api.post("/projects/fall/exports", {"artifact_id": naming["artifact_id"]})
    assert exported["file"] == f"naming_table-{naming['artifact_id']}-v1.csv" and exported["events"][0]["action"] == "export.completed"
    body = api.get(f"/projects/fall/exports/{exported['file']}").content.decode("utf-8-sig")
    assert body.splitlines() == [
        "level,name,brand,channel,creative_code,date,format,objective",
        "campaign,acme_meta_conv_261215,acme,meta,,261215,,conv",
        "ad,cr0001_img_261215,,,cr0001,261215,img,",
    ]
    utm = api.post("/projects/fall/exports", {"artifact_id": artifacts["utm_table"]["artifact_id"], "format": "csv"})
    assert layout.exports_dir("fall").joinpath(utm["file"]).read_text(encoding="utf-8-sig").splitlines()[1] == (
        "https://acme.example/fall,meta,paid_social,acme_meta_conv_261215,,,"
        "https://acme.example/fall?utm_source=meta&utm_medium=paid_social&utm_campaign=acme_meta_conv_261215,")
    page = api.post("/projects/fall/exports", {"artifact_id": artifacts["brief"]["artifact_id"], "format": "html"})
    assert "가을 신제품 구매 전환을 늘린다" in api.get(f"/projects/fall/exports/{page['file']}").text
    assert [item["format"] for item in api.get("/projects/fall/exports")["files"]] == ["html", "csv", "csv"]
    assert api.post("/projects/fall/exports", {"artifact_id": artifacts["brief"]["artifact_id"]}, status=409)["error"].startswith("brief 유형은 CSV")
    api.get("/projects/fall/exports/..%2Fproject.json", status=404)


def test_the_buttons_of_a_card_each_have_their_endpoint(api, acme, board):
    """수정 요청, 근거 변경 뒤의 그대로 승인과 다시 만들기(retry-step), 재개(인자를 고쳐), 취소."""
    brief = approved_brief(acme)
    first = api.post("/runs", {"project": "acme", "playbook": "tracking.build", "args": {"items": ITEMS}, "origin": "routine"})
    assert first["status"] == "waiting_human" and first["kanban_task_id"] is None  # judge 없는 루틴: 카드 없이 돈다
    naming_card, utm_card = first["reason"]["approval_ids"]
    assert {item["origin"] for item in api.get("/inbox")["items"]} == {"routine"}

    api.post(f"/approvals/{utm_card}/request-changes", {}, status=400)  # 코멘트가 없다
    rejected = api.post(f"/approvals/{utm_card}/request-changes", {"comment": "medium 을 display 로"})
    assert (rejected["status"], rejected["run"]["reason"]["kind"]) == ("rejected", "changes_requested")
    inbox = {item["tag"]: item for item in api.get("/inbox")["items"]}
    assert inbox["input_needed"]["reason"]["comment"] == "medium 을 display 로" and "resume" in inbox["input_needed"]["actions"]
    resumed = api.post(f"/runs/{first['run_id']}/resume", {"args": {"items": [{**ITEMS[0], "utm_source": "kakao", "utm_medium": "display"}, ITEMS[1]]}})
    assert resumed["status"] == "waiting_human" and len(resumed["reason"]["approval_ids"]) == 2  # 네이밍 카드는 그대로, UTM 은 새 카드

    # 브리프의 기간이 바뀌어 승인되면 대기 카드가 drifted 가 되고, 카드가 그 차이를 보여 준다.
    saved = versions.save_draft(acme, Ctx(actor="agent"), artifact_type="brief", artifact_id=brief,
                                data=brief_data(period={"start": "2027-01-01", "end": "2027-01-31"}))
    versions.mark_checked(acme, Ctx(actor="agent"), brief, 2)
    api.post(f"/approvals/{cards.create(acme, Ctx(actor='agent'), brief, 2)['id']}/approve")
    drifted = api.get(f"/approvals/{naming_card}")
    assert drifted["status"] == "drifted" and saved["version"] == 2
    assert [(change["pointer"], change["before"]["start"], change["after"]["start"]) for change in drifted["changes"]] == [
        ("/period", "2026-12-15", "2027-01-01")]
    assert api.post(f"/approvals/{naming_card}/approve", status=409)["error"]  # drifted 카드는 그냥 승인되지 않는다
    as_is = api.post(f"/approvals/{naming_card}/approve-drifted")
    assert (as_is["status"], as_is["run"]["status"]) == ("approved", "waiting_human")

    rebuilt = api.post(f"/runs/{first['run_id']}/retry-step")  # 남은 drifted 카드(UTM): 다시 만들기
    (new_card,) = rebuilt["reason"]["approval_ids"]
    assert api.get(f"/approvals/{new_card}")["status"] == "pending"
    assert api.post(f"/runs/{first['run_id']}/cancel")["status"] == "cancelled"
    assert api.post(f"/runs/{first['run_id']}/cancel", status=409)["error"]
    assert api.post(f"/runs/{first['run_id']}/skip-step", status=409)["error"]
    assert [item["ref"]["id"] for item in api.get("/inbox")["items"]] == [new_card]  # 카드는 남는다: 표는 여전히 승인을 기다린다


def test_refusals_come_back_as_an_error_with_the_right_status(api, acme):
    assert api.post("/runs", {"project": "acme", "playbook": "tracking.build", "args": {"items": ITEMS}}, status=409)["error"]
    assert api.post("/runs", {"project": "ghost", "playbook": "brief.create", "args": {"request": "x"}}, status=404)["error"]
    assert api.post("/runs", {"playbook": "brief.create"}, status=400)["error"]
    assert api.post("/projects", {"slug": "Bad Slug", "name": "x"}, status=400)["error"]
    assert api.post("/projects", {"slug": "acme", "name": "또"}, status=409)["error"] == "이미 있는 프로젝트: acme"
    assert api.patch("/projects/acme", {"status": "deleted"}, status=409)["error"]
    for path in ("/projects/ghost", "/runs/run_nope", "/approvals/apr_nope", "/artifacts/art_nope/versions/1",
                 "/agents/ghost/settings", "/projects/ghost/artifacts", "/projects/ghost/runs"):
        assert api.get(path, status=404)["error"].startswith("없는 ")
    assert api.get("/contracts/nope", status=400)["error"]
    assert api.get("/inbox", project="ghost", status=404)["error"]


def test_a_malformed_request_is_a_400_with_an_error_not_the_framework_default(api, acme):
    """사소 7: 본문이 객체가 아니거나 깨진 JSON, 숫자가 아닌 버전 번호도 부록 F의 모양(400 { "error" })으로 돌아온다."""
    assert api.post("/projects", ["not", "an", "object"], status=400)["error"]
    assert api.post("/runs", "문자열", status=400)["error"]
    broken = api.raw.post(BASE + "/projects", content=b'{"slug": ', headers={"content-type": "application/json"})
    assert broken.status_code == 400 and broken.json()["error"]
    assert api.get("/artifacts/art_x/versions/v1", status=400)["error"]
    assert api.post("/artifacts/art_x/versions/first/read", status=400)["error"]
    assert api.put("/settings", {"response_format": {"no_such_key": True}}, status=400)["error"]
    assert api.put("/settings", {"wrong": 1}, status=400)["error"]
    assert "slug" in api.post("/projects", {"name": "이름만"}, status=400)["error"]


def test_a_bug_inside_a_handler_is_a_500_not_a_bad_request(api, acme, monkeypatch):
    """사소 7: 내부 오류(TypeError·KeyError)를 형식이 틀린 요청(400)으로 바꾸지 않는다."""
    from haven_marketing.state import projects

    def broken(*_a, **_k):
        raise KeyError("내부 표에 없는 키")

    monkeypatch.setattr(projects, "list_all", broken)
    assert api.get("/projects", status=500)["error"]


def test_linking_a_thread_checks_what_it_points_at(api, acme):
    """사소 7: `POST threads` 는 없는 산출물·버전, 형식이 틀린 ID, 로스터에 없는 에이전트를 로그에 남기지 않는다."""
    brief = approved_brief(acme)
    before = len(read_log())
    for body in ({"session_id": "s1", "artifact_id": "../../x", "version": 1}, {"session_id": "s1", "artifact_id": brief, "version": "v"},
                 {"session_id": "s1", "artifact_id": brief, "version": 0}, {"session_id": "s1", "version": 1},
                 {"session_id": "s1", "agent": 7}, {"session_id": "s1", "agent": "nobody"}, {"session_id": ""}):
        assert api.post("/projects/acme/threads", body, status=400)["error"], body
    for body in ({"session_id": "s1", "artifact_id": "art_nope", "version": 1}, {"session_id": "s1", "artifact_id": brief, "version": 9}):
        assert api.post("/projects/acme/threads", body, status=404)["error"].startswith("없는 "), body
    assert len(read_log()) == before
    assert api.post("/projects/acme/threads", {"session_id": "s1", "agent": "cmo", "artifact_id": brief})["events"]


def test_contracts_are_read_changed_and_inferred_over_rest(api, acme):
    naming = api.get("/contracts/naming_rules", project="acme")
    assert (naming["scopes"], naming["global"], naming["project_layer"], naming["versions"]) == (
        ["global", "project"], None, None, {"global": 1, "project": None})
    assert naming["effective"]["codes"]["channel"].keys() >= {"meta", "google"} and naming["schema"]["$id"]

    added = api.post("/contracts/naming_rules/vocab", {"table": "/codes/channel", "code": "tiktok", "label": "틱톡"}, project="acme")
    assert (added["scope"], added["version"], added["events"][0]["action"]) == ("project", 1, "contract.changed")
    assert api.get("/contracts/naming_rules", project="acme")["effective"]["codes"]["channel"]["tiktok"] == {"label": "틱톡"}
    assert "tiktok" not in api.get("/contracts/naming_rules")["effective"]["codes"]["channel"]
    assert api.post("/contracts/naming_rules/vocab", {"table": "/codes/channel", "code": "Tik Tok"}, project="acme", status=422)["problems"]

    content = {key: value for key, value in naming["default"].items() if key != "version"}
    content["codes"] = {**content["codes"], "channel": {**content["codes"]["channel"], "youtube": {"label": "유튜브"}}}
    saved = api.put("/contracts/naming_rules", {"content": content, "expected_version": None})
    assert (saved["scope"], saved["version"], saved["pending_projects"]) == ("global", 2, [])
    assert api.put("/contracts/naming_rules", {"content": content, "expected_version": 1}, status=422)["problems"]

    examples = [f"acme_{('meta', 'youtube')[index % 2]}_conv_2612{index + 1:02d}" for index in range(10)]
    proposal = api.post("/contracts/naming/infer", {"examples": examples, "project": "acme"})
    assert proposal["report"]["matched"] == 10 and proposal["report"]["changes"] == []
    pasted = api.post("/contracts/naming/infer", {"text": "캠페인 이름\n" + "\n".join(examples[:4]), "level": "campaign"})
    assert pasted["report"]["examples"] == 4
    assert api.post("/contracts/naming/infer", {"examples": ["one"]}, status=422)["problems"]


def test_answer_format_settings_are_read_and_written_at_each_level(api, acme):
    default = api.get("/settings")["response_format"]
    assert default["cite_sources"] is True
    assert api.put("/settings", {"response_format": {**default, "key_summary": False}})["response_format"]["key_summary"] is False
    assert api.put("/settings", {"response_format": {"key_summary": True}}, status=400)["error"]  # 전역은 키 전부
    assert api.put("/agents/researcher/settings", {"response_format": {"custom_instructions": "표로"}}) == {
        "response_format": {"custom_instructions": "표로"}, "effective": {**default, "key_summary": False, "custom_instructions": "표로"}}
    assert api.get("/agents/cmo/settings")["response_format"] == {}
    patched = api.patch("/projects/acme", {"settings": {"response_format": {"cite_sources": False}}})
    assert patched["settings"] == {"response_format": {"cite_sources": False}}
    assert api.patch("/projects/acme", {"settings": {"response_format": {"cite_sources": "no"}}}, status=400)["error"]


def test_calculators_run_over_rest_with_the_projects_contracts(api, acme):
    composed = api.post("/calc/naming.compose", {"project": "acme", "input": {"items": [
        {"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"}}]}})
    assert composed == {"calculator": "naming.compose", "output": {"rows": [{
        "level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"},
        "name": "acme_meta_conv_261215"}], "violations": []}}
    assert api.post("/calc/naming.compose", {"input": {"rows": []}}, status=422)["problems"]
    assert api.post("/calc/unknown.qa", {"input": {}}, status=422)["error"].startswith("없는 계산기")
    # 배분표의 즉시 재계산(PRD §6.4 C): 모델 없이 계산기만 돈다. 프로젝트를 주지 않아도 된다.
    allocated = api.post("/calc/mix.allocate", {"input": {"currency": "KRW", "total_budget": 1000, "channels": [
        {"channel": "meta", "share": 0.6}, {"channel": "google", "share": 0.3}]}})["output"]
    assert [row["budget"] for row in allocated["rows"]] == [600, 300] and allocated["unallocated"] == 100
    assert [item["kind"] for item in allocated["warnings"]] == ["share_sum_mismatch"]
    refused = api.post("/calc/mix.allocate", {"input": {"currency": "KRW", "total_budget": 1000, "channels": [
        {"channel": "meta", "share": 0.33333}]}}, status=422)
    assert "소수 4자리를 넘는다" in refused["problems"][0]


def test_a_chat_session_made_inside_a_project_is_linked_to_it(api, acme):
    brief = approved_brief(acme)
    linked = api.post("/projects/acme/threads", {"session_id": "sess-1", "agent": "haven-cmo", "artifact_id": brief, "version": 1})
    assert [event["action"] for event in linked["events"]] == ["thread.linked"]
    assert api.post("/projects/acme/threads", {"session_id": "sess-1", "agent": "haven-cmo", "artifact_id": brief, "version": 1})["events"] == []
    assert api.get("/projects/acme/threads")["threads"] == [
        {"session_id": "sess-1", "agent": "haven-cmo", "artifact_id": brief, "version": 1, "run_id": None,
         "created_at": linked["events"][0]["ts"], "direct": False}]
    assert api.post("/projects/acme/threads", {"agent": "haven-cmo"}, status=400)["error"]


# ---- 이벤트 ----


def test_events_are_refused_without_hermes_authorising_the_socket(api):
    """Hermes의 인증 함수를 가져올 수 없으면(=확인할 수 없으면) 닫는다."""
    with pytest.raises(WebSocketDisconnect) as closed:
        with api.raw.websocket_connect(f"{BASE}/events"):
            pass
    assert closed.value.code == 1008


def test_the_event_stream_carries_the_log_lines_as_they_are(api, acme, monkeypatch):
    """코어 쓰기 함수가 돌려주는 events 와 같은 줄이, 다른 프로세스가 썼어도, 봉투에 담겨 나간다."""
    monkeypatch.setattr(hermes_host, "ws_authorized", lambda _ws: True)
    before = len(read_log())
    with api.raw.websocket_connect(f"{BASE}/events") as socket:
        opened = engine.start("brief.create", "acme", {"request": "x"}, engine.Caller(actor="agent", agent="haven-cmo"))
        waiting = engine.submit("acme", opened["run_id"], DRAFT, engine.Caller(actor="agent", agent="haven-cmo"))
        written = read_log()[before:]
        received = []
        while len([event for event in received if event["type"] != "inbox.changed"]) < len(written) or received[-1]["type"] != "inbox.changed":
            received.append(json.loads(socket.receive_text()))  # 줄 묶음 뒤에는 inbox.changed 가 따라온다
        api.post("/projects", {"slug": "later", "name": "연결 뒤에 생긴 프로젝트"})
        created = json.loads(socket.receive_text())
    assert all(set(event) == {"type", "project_id", "ts", "payload"} for event in received)
    lines = [event for event in received if event["type"] != "inbox.changed"]
    assert [event["payload"] for event in lines] == written
    assert all(event["type"] == event["payload"]["action"] and event["project_id"] == "acme" for event in lines)
    assert {event["type"] for event in lines} <= set(enums.values("event_type"))
    assert {"run.updated", "step.updated", "artifact.version_created", "artifact.status_changed", "approval.created"} <= {
        event["type"] for event in lines}
    assert any(event["type"] == "inbox.changed" and event["payload"] == {} for event in received)
    assert waiting["status"] == "waiting_human" and (created["type"], created["project_id"]) == ("project.created", "later")


def test_every_log_action_can_go_out_as_an_event():
    derived = {"inbox.changed"}  # 로그의 줄이 아니라 스트림이 만들어 보내는 것
    assert set(enums.values("log_action")) <= set(enums.values("event_type"))
    assert set(enums.values("event_type")) - set(enums.values("log_action")) == derived


def test_the_dashboard_manifest_points_at_files_that_exist():
    manifest = json.loads((DASHBOARD / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "haven-marketing"
    assert (DASHBOARD / manifest["entry"]).is_file()
    assert (DASHBOARD / manifest["api"]).is_file()
    for page_file in ("haven.html", "haven.js", "haven.css", "haven-app.js", "haven-icon.svg"):
        assert (DASHBOARD / "dist" / page_file).is_file()


# ---- 부록 F의 페이로드 모양 ----


def _keys(shape: str) -> tuple[set[str], set[str]]:
    """`{ a, b{…}, c[], d? }` 의 맨 위 키를 (꼭 있는 것, 있을 수도 있는 것)으로."""
    inner = shape.strip()[1:-1]
    parts, depth, current = [], 0, ""
    for char in inner:
        depth += char in "{[("
        depth -= char in "}])"
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    names = [re.match(r"\s*([a-z_0-9]+)(.*)", part, flags=re.DOTALL) for part in [*parts, current] if part.strip()]
    required = {found.group(1) for found in names if not found.group(2).strip().startswith("?")}
    return required, {found.group(1) for found in names} - required


def _documented_shapes() -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    text = "".join(_route_tables())
    named = {name: shape for name, shape in re.findall(r"\(`(\w+)`\): `(\{[^`]*\})`", text)}
    named["Project"] = re.search(r"`Project`: `(\{[^`]*\})`", text).group(1)
    named["Step"] = re.search(r"`steps\[\]`\(`(\{[^`]*\})`", text).group(1)
    named["InboxApproval"] = re.search(r"`approval` 항목: `(\{[^`]*\})`", text).group(1)
    named["InboxInput"] = re.search(r"`input_needed` 항목: `(\{[^`]*\})`", text).group(1)
    return named, _documented_rows()


def test_the_payloads_have_the_keys_the_appendix_lists(api, acme, board):
    """화면은 부록 F만 보고 만든다. 이름 붙은 모양과, 응답이 `{ … }` 로 적힌 경로의 맨 위 키가 실제 응답과 같다."""
    named, rows = _documented_shapes()
    seen: dict[tuple[str, str], dict] = {}

    def call(method: str, template: str, *values, body=None, **params):
        seen[(method, template)] = getattr(api, method.lower())(template.format(*values), body, **params)
        return seen[(method, template)]

    project = call("POST", "/projects", body={"slug": "shape", "name": "모양"})
    call("GET", "/projects")
    call("GET", "/projects/{}", "shape")
    call("PATCH", "/projects/{}", "shape", body={"name": "모양 확인"})
    brief = approved_brief(acme)
    call("POST", "/projects/{}/threads", "acme", body={"session_id": "s-1", "agent": "haven-cmo"})
    threads = call("GET", "/projects/{}/threads", "acme")
    started = call("POST", "/runs", body={"project": "acme", "playbook": "tracking.build", "args": {"items": ITEMS}, "origin": "routine"})
    naming_card, utm_card = started["reason"]["approval_ids"]
    run = call("GET", "/runs/{}", started["run_id"])
    runs = call("GET", "/projects/{}/runs", "acme")
    inbox = call("GET", "/inbox")
    card = call("GET", "/approvals/{}", naming_card)
    call("POST", "/approvals/{}/approve", naming_card)
    call("POST", "/approvals/{}/request-changes", utm_card, body={"comment": "medium 확인"})
    waiting = call("GET", "/inbox")["items"]
    artifacts = call("GET", "/projects/{}/artifacts", "acme")
    version = call("GET", "/artifacts/{}/versions/{}", card["artifact_id"], 1)
    call("POST", "/artifacts/{}/versions/{}/read", card["artifact_id"], 1)
    call("POST", "/artifacts/{}/archive", brief, body={"archived": False})
    call("POST", "/projects/{}/exports", "acme", body={"artifact_id": card["artifact_id"]})
    call("GET", "/projects/{}/exports", "acme")
    call("POST", "/runs/{}/cancel", started["run_id"])
    call("GET", "/contracts/{}", "naming_rules", project="acme")
    call("POST", "/contracts/{}/vocab", "naming_rules", body={"table": "/codes/channel", "code": "tiktok"}, project="acme")
    call("POST", "/contracts/naming/infer", body={"examples": [f"acme_meta_conv_2612{day:02d}" for day in range(1, 11)]})
    call("GET", "/settings")
    call("GET", "/agents/{}/settings", "cmo")
    call("GET", "/calc")
    call("POST", "/calc/{}", "naming.lint", body={"input": {"rows": []}, "project": "acme"})
    call("GET", "/health")
    call("GET", "/pipelines", project="acme")
    saved = call("PUT", "/pipelines/{}/instructions", "media", body={"text": "모양 확인"})
    previous = call("GET", "/pipelines/{}/instructions/{}", "media", 1)
    media = call("GET", "/pipelines/{}", "media", project="acme")

    custom = call("POST", "/pipelines", body={"name": "새 기획", "request_key": "new", "copy_from": "planning"})
    key = custom["id"]
    updated = call("PUT", "/pipelines/{}", key, body={"base_revision": 1, "name": "수정", "description": "",
                                                    "playbooks": ["brief.create"]})
    archived = call("POST", "/pipelines/{}/archive", key, body={"base_revision": 2})
    restored = call("POST", "/pipelines/{}/restore", key, body={"base_revision": 3})
    call("GET", "/pipelines/{}/definitions/{}", key, 1)

    def same(actual: dict, shape: str, where: str) -> None:
        required, optional = _keys(shape)
        assert required <= set(actual) <= required | optional, (where, sorted(set(actual) ^ required))

    for pipe in (media, custom, updated, archived, restored):
        same(pipe, named["Pipeline"], "파이프라인")
    requirement = re.search(r"requires\[(\{[^}]+\})\]", named["PipelinePlaybook"]).group(1)
    same(custom["playbooks"][1]["requires"][0], requirement, "선행 조건")
    same(media["playbooks"][0], named["PipelinePlaybook"], "묶인 작업")
    step_shape = re.search(r"steps\[(\{[^}]+\})\]", named["PipelinePlaybook"]).group(1)
    same(media["playbooks"][0]["steps"][0], step_shape, "고정 지시 표시")
    same(media["recent"][0], named["PipelineResult"], "최근 결과")
    same(saved, named["Instruction"], "저장한 지침")
    assert saved == previous == media["current"]
    same(project, named["Project"], "Project")
    same(run, "{" + named["Run"][1:-1] + ", steps, review, reviews }", "Run")
    same(run["review"], named["ReviewSummary"], "ReviewSummary")
    same({key: value for key, value in runs["runs"][0].items()}, named["Run"], "Run 목록")
    same(run["steps"][0], named["Step"], "Step")
    same(started, named["RunReply"], "RunReply")
    version_keys, _ = _keys(named["Version"])
    card_keys, _ = _keys(named["Card"])
    assert set(version) == version_keys | {"project_id", "data", "view_md", "approval_id"}
    assert set(card) == card_keys | {"project_id", "artifact", "changes", "evidence_counts", "checks", "warnings", "review"}
    assert set(card["artifact"]) == version_keys
    same(inbox["items"][0], named["InboxApproval"], "인박스 approval")
    same(next(item for item in waiting if item["tag"] == "input_needed"), named["InboxInput"], "인박스 input_needed")
    assert set(threads["threads"][0]) == {"session_id", "agent", "artifact_id", "version", "run_id", "created_at", "direct"}
    listed = artifacts["artifacts"][0]
    assert set(listed) == {"artifact_id", "type", "title", "archived", "origin_kind", "effective_version", "versions"}
    assert set(listed["versions"][0]) == {"version", "status", "effective", "stale", "stale_reason", "run_id",
                                          "pipeline_id", "instruction_revision", "approved_by", "read_at", "created_at"}
    checked = 0
    for key, actual in seen.items():
        documented = rows[key].strip()
        if documented.startswith("`{"):  # 응답이 `{ … }` 로 적힌 경로
            same(actual, documented[1:documented.index("`", 1)], f"{key[0]} {key[1]}")
            checked += 1
    assert checked >= 19
    assert seen[("POST", "/artifacts/{}/versions/{}/read")]["read_at"] is not None
