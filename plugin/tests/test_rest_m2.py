"""M2 가 더한 REST(부록 F의 M2 표): 연동·권한·에이전트, 증거·신뢰 지표, 칸반 뷰와 스레드, 승인 카드의 근거·검사 요약."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest
from conftest import COMMON, approved_brief, brief_data, read_log
from test_rest_api import _documented_rows, _keys, _route_tables

from haven_marketing import hermes_host
from haven_marketing.evidence import store
from haven_marketing.runner import engine
from haven_marketing.runner.reconcile import reconcile
from haven_marketing.state import versions
from haven_marketing.state.workspace import Ctx

RESEARCHER = engine.Caller(actor="agent", agent="haven-researcher")
AGENT = Ctx(actor="agent", agent="haven-researcher")
REPORT = "https://shop.example.com/report"
PAGES = {REPORT: {"title": "Acme 연간 보고", "html": "<html><body><script>alert(1)</script>보고</body></html>",
                  "text": "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다. 연간 판매량은 1,200,000켤레다."}}
SHARE = {"id": "f1", "text": "Acme 의 국내 점유율은 12.5% 다", "quote": "국내 러닝화 시장에서 점유율 12.5%를 기록했다"}
DRAFT = {key: value for key, value in brief_data().items() if key not in ("schema_version", "playbook_version")}


@pytest.fixture
def web(fake_cdp, hermes, acme):
    fake = fake_cdp(PAGES)
    hermes.chromium_endpoint = fake.endpoint
    approved_brief(acme)
    return fake


def researched(*, invented: int = 0) -> tuple[str, str]:
    """리서치 실행 하나를 끝까지: (실행 ID, 읽은 증거 ID). 지어낸 사실 `invented` 건은 미확인으로 내려간다."""
    opened = engine.start("research.run", "acme", {"request": "Acme 의 시장 위치"}, engine.USER)
    extract = engine.submit("acme", opened["run_id"], {"questions": ["Acme 의 점유율은?"], "urls": [REPORT]}, RESEARCHER)
    evidence_id = extract["input"]["sources"][0]["evidence_id"]
    made_up = [{"id": f"x{n}", "text": "지어낸 사실", "quote": f"스냅샷 어디에도 없는 {n + 2}번째 문장을 그대로 옮겼다고 한다",
                "evidence_ids": [evidence_id]} for n in range(invented)]
    done = engine.submit("acme", opened["run_id"], {"facts": [{**SHARE, "evidence_ids": [evidence_id]}, *made_up],
                                                     "inferences": [], "open_questions": []}, RESEARCHER)
    assert done["status"] == "succeeded"
    return opened["run_id"], evidence_id


# ---- 연동과 권한 ----


def test_connectors_are_listed_from_saved_state_with_who_depends_on_them(api, hermes, acme):
    listed = api.get("/connectors")["connectors"]
    assert [(item["id"], item["planned"], item["login_session"], item["status"]) for item in listed] == [
        ("aside_browser", False, True, "disconnected"), ("ego_browser", False, True, "disconnected"),
        ("builtin_chromium", False, False, "needs_setup"), ("meta_ads", True, False, "disconnected"),
        ("google_ads", True, False, "disconnected")]
    assert [item["readers"] for item in listed] == [["researcher"]] * 3 + [[], []]
    assert hermes.chromium_launches == []  # 목록은 아무것도 띄우지 않는다

    api.put("/access", {"agent": "researcher", "connector_id": "aside_browser", "level": "none"})
    assert api.get("/connectors")["connectors"][0]["readers"] == []


def test_connect_test_and_disconnect_go_through_rest_and_leave_audit_lines(api, hermes, fake_cdp, acme):
    fake = fake_cdp({})
    connected = api.post("/connectors/ego_browser/connect", {"endpoint": fake.endpoint})
    assert (connected["status"], connected["endpoint"], connected["hint"], connected["readers"]) == (
        "connected", fake.endpoint, None, ["researcher"])
    assert [event["action"] for event in connected["events"]] == ["connector.connected"]
    assert api.post("/connectors/ego_browser/test")["events"] == []
    gone = api.post("/connectors/ego_browser/disconnect")
    assert (gone["status"], [event["action"] for event in gone["events"]]) == ("disconnected", ["connector.disconnected"])

    needs = api.post("/connectors/builtin_chromium/test")  # 내장 브라우저를 받지 않았다
    assert needs["status"] == "needs_setup" and needs["hint"]
    hermes.chromium_endpoint = fake.endpoint
    assert api.post("/connectors/builtin_chromium/connect")["status"] == "connected"

    assert "준비 중" in api.post("/connectors/meta_ads/connect", status=409)["error"]
    assert "끊을 수 없다" in api.post("/connectors/builtin_chromium/disconnect", status=409)["error"]
    assert api.post("/connectors/nope/test", status=404)["error"].startswith("없는 ")
    assert "끝점" in api.post("/connectors/aside_browser/connect", {"endpoint": fake.endpoint}, status=400)["error"]
    assert api.post("/connectors/ego_browser/connect", {"endpoint": "http://example.com:9222"}, status=400)["error"]


def test_domain_lists_are_read_and_written_per_connector(api, acme):
    before = api.get("/connectors/builtin_chromium/domains")
    assert (before["allow"], before["block"]) == ([], []) and "mail.google.com" in before["default_block"]
    saved = api.put("/connectors/builtin_chromium/domains", {"allow": [], "block": ["Rival.Example.com", "rival.example.com"]})
    assert saved["block"] == ["rival.example.com"] and api.get("/connectors/builtin_chromium/domains") == saved
    assert api.get("/connectors/aside_browser/domains")["block"] == []  # 연동마다 따로다

    assert api.put("/connectors/builtin_chromium/domains", {"allow": ["https://x.example.com/a"], "block": []}, status=400)["error"]
    assert api.put("/connectors/builtin_chromium/domains", {"allow": []}, status=400)["error"]
    assert api.put("/connectors/meta_ads/domains", {"allow": [], "block": []}, status=409)["error"]


def test_the_access_table_is_read_and_changed_only_up_to_read(api, acme):
    table = api.get("/access")
    assert table["grantable"] == ["none", "read"] and len(table["grants"]) == 4 * 5
    assert {(grant["agent"], grant["connector_id"]) for grant in table["grants"] if grant["level"] == "read"} == {
        ("researcher", "aside_browser"), ("researcher", "ego_browser"), ("researcher", "builtin_chromium")}

    revoked = api.put("/access", {"agent": "researcher", "connector_id": "builtin_chromium", "level": "none"})
    assert (revoked["level"], [event["action"] for event in revoked["events"]]) == ("none", ["access.changed"])
    assert read_log()[-1]["detail"] == {"agent": "researcher", "connector_id": "builtin_chromium", "from": "read", "to": "none"}
    granted = api.put("/access", {"agent": "planner", "connector_id": "builtin_chromium", "level": "read"})
    assert granted["updated_at"] and api.put("/access", {"agent": "planner", "connector_id": "builtin_chromium", "level": "read"})["events"] == []

    assert "쓰기 권한" in api.put("/access", {"agent": "planner", "connector_id": "builtin_chromium", "level": "write"}, status=409)["error"]
    for body in ({"agent": ["planner"], "connector_id": "builtin_chromium", "level": "read"},
                 {"agent": "planner", "connector_id": {"id": "builtin_chromium"}, "level": "read"},
                 {"agent": "planner", "connector_id": "builtin_chromium", "level": ["read"]}):
        assert api.put("/access", body, status=400)["error"], body  # 글이 아닌 값은 틀린 요청이다(500 이 아니다)
    assert "준비 중" in api.put("/access", {"agent": "planner", "connector_id": "meta_ads", "level": "read"}, status=409)["error"]
    assert api.put("/access", {"agent": "nobody", "connector_id": "builtin_chromium", "level": "read"}, status=404)["error"]
    assert api.put("/access", {"agent": "planner", "connector_id": "builtin_chromium", "level": "admin"}, status=400)["error"]
    assert api.put("/access", {"agent": "planner"}, status=400)["error"]


def test_agents_are_listed_with_profile_model_runs_and_access(api, acme, profiles, monkeypatch, board):
    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    profiles.create_profile("haven-cmo", "CMO")
    engine.start("brief.create", "acme", {"request": "가을 캠페인"}, engine.USER, board=board)

    agents = {agent["id"]: agent for agent in api.get("/agents")["agents"]}

    assert list(agents) == ["cmo", "researcher", "planner", "producer"]
    assert (agents["cmo"]["profile"], agents["cmo"]["installed"], agents["cmo"]["model"], agents["cmo"]["active_runs"]) == (
        "haven-cmo", True, "some-model", 1)
    assert (agents["researcher"]["installed"], agents["researcher"]["model"], agents["researcher"]["active_runs"]) == (False, None, 0)
    assert {grant["connector_id"]: grant["level"] for grant in agents["researcher"]["access"]} == {
        "aside_browser": "read", "ego_browser": "read", "builtin_chromium": "read", "meta_ads": "none", "google_ads": "none"}
    assert agents["cmo"]["name"] and agents["cmo"]["description"]


# ---- 증거와 신뢰 지표 ----


def test_evidence_is_read_confirmed_and_its_snapshot_is_served_as_inert_text(api, web, acme):
    _, evidence_id = researched()

    (listed,) = api.get("/projects/acme/evidence")["evidence"]
    assert (listed["id"], listed["level"], listed["via"], listed["sensitive"], listed["source_uri"]) == (
        evidence_id, "L2", "builtin", False, REPORT)
    found = api.get(f"/evidence/{evidence_id}")
    assert found["text"] == PAGES[REPORT]["text"] and found["has_snapshot"] is True and found["has_screenshot"] is False
    assert found["meta"]["final_url"] == REPORT and found["meta"]["error"] is None
    research = next(item for item in versions.list_versions(acme) if item["type"] == "research")
    assert found["cited_by"] == [{"artifact_id": research["artifact_id"], "version": 1, "claim_id": "f1", "text": SHARE["text"],
                                  "quote": SHARE["quote"]}]
    assert SHARE["quote"] in found["text"]  # 화면은 인용구의 자리를 이 글에서 찾는다

    confirmed = api.post(f"/evidence/{evidence_id}/confirm")
    assert confirmed["level"] == "L3" and [event["action"] for event in confirmed["events"]] == ["evidence.level_changed"]
    assert read_log()[-1]["actor"] == "user" and api.post(f"/evidence/{evidence_id}/confirm")["events"] == []

    snapshot = api.get(f"/evidence/{evidence_id}/snapshot")
    assert snapshot.text == PAGES[REPORT]["html"]
    assert snapshot.headers["content-type"] == "text/plain; charset=utf-8"  # 남의 페이지를 이 출처의 문서로 열지 않는다
    assert snapshot.headers["x-content-type-options"] == "nosniff" and "attachment" in snapshot.headers["content-disposition"]
    assert "sandbox" in snapshot.headers["content-security-policy"]
    assert api.get(f"/evidence/{evidence_id}/screenshot", status=404)["error"].startswith("없는 ")
    assert api.get("/evidence/ev_nope", status=404)["error"] and api.get("/evidence/..%2F..%2Fx", status=404)
    assert api.get("/projects/nope/evidence", status=404)["error"]


def test_trust_metrics_follow_the_appendix_formulas(api, web, acme, board):
    """부록 L: 계약 통과율 = 첫 시도에 통과한 judge 단계 / 결과가 난 judge 단계(최근 30일), 증거 비율 = L2 이상 사실 / 전체 사실."""
    empty = api.get("/projects/acme/trust")
    assert empty == {"window_days": 30, "contract_pass_rate": {"count": 0, "total": 0, "rate": None},
                     "evidence_ratio": {"count": 0, "total": 0, "rate": None}, "unmeasured": None}

    researched()  # judge 둘(scope, extract) 다 한 번에 통과, 사실 1건(L2)
    opened = engine.start("brief.create", "acme", {"request": "봄 캠페인"}, engine.USER)
    cmo = engine.Caller(actor="agent", agent="haven-cmo")
    assert engine.submit("acme", opened["run_id"], {**DRAFT, "period": {"start": "2027-02-01", "end": "2027-01-01"}}, cmo)["status"] == "rejected"
    assert engine.submit("acme", opened["run_id"], DRAFT, cmo)["status"] == "waiting_human"  # 두 번째에 통과: 첫 시도 통과가 아니다
    engine.start("brief.create", "acme", {"request": "아직 초안을 내지 않은 실행"}, engine.USER)  # 결과가 나지 않은 단계는 세지 않는다

    trust = api.get("/projects/acme/trust")
    assert trust["contract_pass_rate"] == {"count": 2, "total": 3, "rate": 0.6667}
    assert trust["evidence_ratio"] == {"count": 1, "total": 1, "rate": 1.0}

    # L2 에 못 미치는 증거를 든 사실은 저장되지 않으므로(AC5) 비율은 1 아래로 내려가지 않는다. 기간 밖의 실행은 빠진다.
    from haven_marketing.evidence import claims

    later = claims.trust("acme", now=datetime.now(timezone.utc) + timedelta(days=31))
    assert later["contract_pass_rate"] == {"count": 0, "total": 0, "rate": None} and later["evidence_ratio"]["total"] == 1


def test_sensitive_evidence_is_left_out_of_exports(api, acme):
    """부록 K: 로그인 세션으로 읽은 증거에서 옮긴 인용구는 내보낸 파일에 없다."""
    secret = "이 계정의 지난달 광고비 합계는 3,400,000원이고 전환은 120건이다."
    private = store.save_page("acme", AGENT, url="https://ads.example.com/me", final_url="https://ads.example.com/me", title="내 계정",
                              text=secret, links=[], via="aside", sensitive=True, html="<html>secret</html>")["evidence_id"]
    public = store.save_page("acme", AGENT, url=REPORT, final_url=REPORT, title="보고", text=PAGES[REPORT]["text"], links=[],
                             via="builtin", sensitive=False)["evidence_id"]
    private_quote = "지난달 광고비 합계는 3,400,000원이고 전환은 120건이다"
    for evidence_id, quote in ((private, private_quote), (public, SHARE["quote"])):
        assert store.match_claim("acme", AGENT, evidence_id, quote, None)["matched"]
    data = {**COMMON, "brief_id": None, "questions": ["광고비는?"], "inferences": [], "facts": [
        {"id": "f1", "text": "지난달 전환은 120건이다", "quote": private_quote, "evidence_ids": [private]},
        {**SHARE, "id": "f2", "evidence_ids": [public]}],
        "open_questions": [{"id": "o1", "text": "내려간 사실", "quote": "광고비 합계는 3,400,000원이고 전환은", "evidence_ids": [private],
                            "demoted": {"from": "fact", "reasons": ["수치가 다르다"]}}]}
    saved = versions.save_draft(acme, AGENT, artifact_type="research", title="계정 조사", data=data)

    exported = api.post("/projects/acme/exports", {"artifact_id": saved["artifact_id"], "version": 1, "format": "html"})
    page = api.get(f"/projects/acme/exports/{exported['file']}").text

    assert "3,400,000" not in page and "광고비 합계" not in page, "로그인 세션에서 온 인용구가 내보내졌다"
    assert page.count("로그인 세션으로 읽은 증거의 인용구라 내보내지 않는다") == 2
    assert "지난달 전환은 120건이다" in page and private in page  # 주장 문장과 증거 ID 는 남는다
    assert "국내 러닝화 시장에서 점유율 12.5%를 기록했다" in page  # 로그인 세션이 아닌 증거의 인용구는 그대로다
    # 로그인 세션으로 읽은 증거는 원문을 저장하지 않는다: 내려 줄 스냅샷이 없다.
    assert api.get(f"/evidence/{private}")["has_snapshot"] is False and api.get(f"/evidence/{private}/snapshot", status=404)["error"]
    assert versions.read_data(acme, saved["artifact_id"], 1)["facts"][0]["quote"] == private_quote  # 저장된 버전은 그대로다


# ---- 승인 카드의 근거·검사 요약 ----


def test_an_approval_card_carries_evidence_counts_and_the_check_record_of_its_run(api, acme, board):
    opened = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "가을 캠페인"}})
    board.claim(opened["kanban_task_id"])
    worker = engine.Caller(actor="agent", agent="haven-cmo", worker_task=opened["kanban_task_id"])
    engine.next_step("acme", opened["run_id"], worker, board)
    rejected = engine.submit("acme", opened["run_id"], {**DRAFT, "period": {"start": "2027-02-01", "end": "2027-01-01"}}, worker, board)
    assert rejected["status"] == "rejected"
    engine.submit("acme", opened["run_id"], DRAFT, worker, board)

    (item,) = api.get("/inbox")["items"]
    card = api.get(f"/approvals/{item['ref']['id']}")

    assert card["evidence_counts"] is None  # 브리프는 증거를 드는 유형이 아니다: 화면은 근거 줄을 그리지 않는다
    checks = card["checks"]
    assert (checks["passed"], checks["failed"]) == (2, 1)  # 통과: 초안(judge)과 저장(code). 반려 1회
    assert [(found["rule"], found["field"]) for found in checks["items"]] == [
        (f"draft: {violation['kind']}", violation["field"]) for violation in rejected["violations"]]
    assert all(found["message"] for found in checks["items"]) and checks["items"]

    # 실행 없이 만들어진 카드에는 검사 기록이 없다.
    brief = approved_brief(acme)
    from haven_marketing.approvals import cards

    agent = Ctx(actor="agent", agent="haven-cmo")
    again = versions.save_draft(acme, agent, artifact_type="brief", title="브리프", artifact_id=brief, data=brief_data())
    versions.mark_checked(acme, agent, brief, again["version"])
    bare = api.get(f"/approvals/{cards.create(acme, agent, brief, again['version'])['id']}")
    assert bare["checks"] is None and bare["evidence_counts"] is None


def test_evidence_counts_count_what_the_version_cites_by_level(web, acme):
    from haven_marketing.evidence import claims

    _, evidence_id = researched()
    research = next(item for item in versions.list_versions(acme) if item["type"] == "research")
    assert claims.counts("acme", research["artifact_id"], 1) == {"L0": 0, "L1": 0, "L2": 1, "L3": 0}
    store.confirm("acme", Ctx(actor="user"), evidence_id)
    assert claims.counts("acme", research["artifact_id"], 1) == {"L0": 0, "L1": 0, "L2": 0, "L3": 1}


# ---- 칸반 뷰와 스레드 ----


def test_the_board_lists_every_run_with_its_inbox_tag_and_what_it_made(api, web, acme, board):
    research_run, _ = researched()  # 카드 없는 실행, 끝남
    waiting = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "줄 서 있는 실행"}})
    gated = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "승인을 기다리는 실행"}})
    stalled = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "멈춘 실행"}})
    for started in (gated, stalled):  # 가짜 보드는 작업자를 하나씩만 흉내 낸다: 한 실행씩 차례로 몬다
        worker = engine.Caller(actor="agent", agent="haven-cmo", worker_task=started["kanban_task_id"])
        board.claim(started["kanban_task_id"])
        engine.next_step("acme", started["run_id"], worker, board)
        if started is gated:
            engine.submit("acme", started["run_id"], DRAFT, worker, board)
    reconcile(board, now=datetime.now(timezone.utc) + timedelta(minutes=11))  # 한 번 다시 시킨다
    board.claim(stalled["kanban_task_id"])
    reconcile(board, now=datetime.now(timezone.utc) + timedelta(minutes=11))  # 그래도 그대로다

    cards = {card["run_id"]: card for card in api.get("/projects/acme/board")["cards"]}

    assert {run_id: (card["status"], card["tag"]) for run_id, card in cards.items()} == {
        research_run: ("succeeded", None), waiting["run_id"]: ("queued", None),
        gated["run_id"]: ("waiting_human", "approval"), stalled["run_id"]: ("running", "stalled")}
    assert (cards[research_run]["kanban_task_id"], cards[research_run]["agent"], cards[research_run]["playbook_id"]) == (
        None, "researcher", "research.run")
    assert [(made["type"], made["version"], made["status"]) for made in cards[research_run]["artifacts"]] == [("research", 1, "checked")]
    assert [(made["type"], made["status"]) for made in cards[gated["run_id"]]["artifacts"]] == [("brief", "in_review")]
    assert cards[stalled["run_id"]]["step"] == "draft" and cards[waiting["run_id"]]["artifacts"] == []
    assert api.get("/projects/nope/board", status=404)["error"]


def test_a_finished_research_shows_up_as_done_unread_until_it_is_opened(api, web, acme, board):
    """AC4: 리서치 완료물은 내 차례(`items`)가 아니라 완료·안 읽음(`unread`)에만 나타나고, 열면 사라진다."""
    brief = api.get("/inbox")
    assert (brief["items"], brief["unread"]) == ([], []), "승인된 브리프는 게이트 유형이라 완료·안 읽음에 오지 않는다"
    run_id, _ = researched()

    listed = api.get("/inbox")
    assert listed["items"] == []
    (item,) = listed["unread"]
    made = api.get(f"/artifacts/{item['artifact_id']}/versions/1")
    assert (made["type"], made["status"], made["read_at"]) == ("research", "checked", None)
    assert item == {"project_id": "acme", "artifact_id": made["artifact_id"], "version": 1, "type": "research",
                    "title": made["title"], "run_id": run_id, "since": made["created_at"]}
    api.post("/projects", {"slug": "other", "name": "다른 프로젝트"})
    assert api.get("/inbox", project="other")["unread"] == [] and len(api.get("/inbox", project="acme")["unread"]) == 1

    api.post(f"/artifacts/{item['artifact_id']}/archive")
    assert api.get("/inbox")["unread"] == [], "보관한 산출물은 뺀다"
    api.post(f"/artifacts/{item['artifact_id']}/archive", {"archived": False})
    api.post(f"/artifacts/{item['artifact_id']}/versions/1/read")
    assert api.get("/inbox")["unread"] == []


def test_threads_are_listed_along_the_three_chat_axes(api, acme):
    api.post("/projects", {"slug": "other", "name": "다른 프로젝트"})
    brief = approved_brief(acme)
    api.post("/projects/acme/threads", {"session_id": "s-cmo", "agent": "haven-cmo"})
    api.post("/projects/acme/threads", {"session_id": "s-brief", "agent": "haven-cmo", "artifact_id": brief, "version": 1})
    api.post("/projects/other/threads", {"session_id": "s-res", "agent": "haven-researcher"})

    def sessions(**query) -> set[str]:
        return {thread["session_id"] for thread in api.get("/threads", **query)["threads"]}

    assert sessions() == {"s-cmo", "s-brief", "s-res"}
    assert sessions(project="acme") == {"s-cmo", "s-brief"}  # 프로젝트 축
    assert sessions(agent="haven-researcher") == {"s-res"}  # 에이전트 축
    assert sessions(artifact_id=brief) == {"s-brief"}  # 산출물 축
    assert sessions(project="other", agent="haven-cmo") == set()
    newest = api.get("/threads")["threads"][0]
    assert (newest["project_id"], newest["session_id"]) == ("other", "s-res")
    assert api.get("/threads", project="nope", status=404)["error"]


# ---- 부록의 페이로드 ----


def test_the_m2_payloads_have_the_keys_the_appendix_lists(api, web, acme, board, profiles, monkeypatch):
    """화면은 부록 F의 M2 표만 보고 만든다. 응답이 `{ … }` 로 적힌 경로의 맨 위 키와 이름 붙은 모양이 실제 응답과 같다."""
    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    text = _route_tables()[1]
    named = dict(re.findall(r"\(`(\w+)`\): `(\{[^`]*\})`", text))
    rows = _documented_rows()
    _, evidence_id = researched()
    seen = {
        ("GET", "/connectors"): api.get("/connectors"),
        ("GET", "/connectors/{}/domains"): api.get("/connectors/builtin_chromium/domains"),
        ("GET", "/access"): api.get("/access"),
        ("PUT", "/access"): api.put("/access", {"agent": "planner", "connector_id": "builtin_chromium", "level": "read"}),
        ("GET", "/agents"): api.get("/agents"),
        ("GET", "/projects/{}/evidence"): api.get("/projects/acme/evidence"),
        ("GET", "/projects/{}/trust"): api.get("/projects/acme/trust"),
        ("GET", "/projects/{}/board"): api.get("/projects/acme/board"),
        ("GET", "/threads"): api.get("/threads"),
    }

    def same(actual: dict, shape: str, where: str) -> None:
        required, optional = _keys(shape)
        assert required <= set(actual) <= required | optional, (where, sorted(set(actual) ^ required))

    for key, actual in seen.items():
        documented = rows[key].strip()
        assert documented.startswith("`{"), key
        same(actual, documented[1:documented.index("`", 1)], f"{key[0]} {key[1]}")

    def inner(key: tuple[str, str], name: str) -> str:
        """응답 칸에서 `name[{ … }]` 의 `{ … }` (중괄호 짝을 맞춰서)."""
        row = rows[key]
        start = row.index(name + "[{") + len(name) + 1
        depth = 0
        for position in range(start, len(row)):
            depth += {"{": 1, "}": -1}.get(row[position], 0)
            if depth == 0:
                return row[start:position + 1]
        raise AssertionError(f"짝이 맞지 않는 모양: {key} {name}")

    connector_keys, _ = _keys(named["Connector"])
    evidence_keys, _ = _keys(named["Evidence"])
    assert set(seen[("GET", "/connectors")]["connectors"][0]) == connector_keys
    for action in ("connect", "test", "disconnect"):
        target = "ego_browser" if action == "disconnect" else "builtin_chromium"
        assert set(api.post(f"/connectors/{target}/{action}")) == connector_keys | {"hint", "events"}, action
    assert set(seen[("GET", "/projects/{}/evidence")]["evidence"][0]) == evidence_keys
    found = api.get(f"/evidence/{evidence_id}")
    assert set(found) == evidence_keys | {"meta", "text", "intact", "verified_files", "has_snapshot", "has_screenshot", "cited_by"}
    assert set(found["meta"]) >= {"final_url", "links", "fallback", "error"}
    assert set(api.post(f"/evidence/{evidence_id}/confirm")) == evidence_keys | {"meta", "text", "intact", "verified_files", "has_snapshot", "has_screenshot", "events"}
    api.post("/projects/acme/threads", {"session_id": "s-1", "agent": "haven-cmo"})
    for key, name, item in (
        (("GET", "/access"), "grants", seen[("GET", "/access")]["grants"][0]),
        (("GET", "/agents"), "agents", seen[("GET", "/agents")]["agents"][0]),
        (("GET", "/agents"), "access", seen[("GET", "/agents")]["agents"][0]["access"][0]),
        (("GET", "/projects/{}/board"), "cards", seen[("GET", "/projects/{}/board")]["cards"][0]),
        (("GET", "/projects/{}/board"), "artifacts", seen[("GET", "/projects/{}/board")]["cards"][0]["artifacts"][0]),
        (("GET", "/threads"), "threads", api.get("/threads")["threads"][0]),
        (("GET", "/evidence/{}"), "cited_by", found["cited_by"][0]),
    ):
        same(item, inner(key, name), f"{key[1]} {name}")
    for ratio in ("contract_pass_rate", "evidence_ratio"):
        assert set(seen[("GET", "/projects/{}/trust")][ratio]) == {"count", "total", "rate"}
