"""`research.run`(부록 C.5, PRD §7.1, AC4·5): 질문 → 출처 읽기 → 사실 정리 → 인용구 대조 → 저장. 게이트 없이 완료·안 읽음에 나타난다."""
from __future__ import annotations

import pytest
from conftest import approved_brief, read_log

from haven_marketing import settings
from haven_marketing.connectors import access
from haven_marketing.evidence import store as evidence
from haven_marketing.runner import controls, engine, inbox
from haven_marketing.runner.engine import Caller
from haven_marketing.state import layout, versions
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")
CMO = Caller(actor="agent", agent="haven-cmo")
RESEARCHER = Caller(actor="agent", agent="haven-researcher")
REPORT, BUYERS, GONE = "https://shop.example.com/report", "https://shop.example.com/buyers", "https://shop.example.com/gone"
PAGES = {
    REPORT: {"title": "Acme 연간 보고", "links": [BUYERS],
             "text": "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다. 연간 판매량은 1,200,000켤레다."},
    BUYERS: {"title": "구매자 조사", "text": "주요 구매층은 25세에서 34세 사이의 직장인이며 구매의 60%가 모바일 앱에서 일어난다."},
}
SHARE_SENTENCE = "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다."
SHARE = {"id": "f1", "text": SHARE_SENTENCE, "quote": SHARE_SENTENCE}
AGE = {"id": "f2", "text": PAGES[BUYERS]["text"], "quote": PAGES[BUYERS]["text"]}


@pytest.fixture
def web(fake_cdp, hermes, acme):
    """내장 브라우저가 가짜 CDP 끝점으로 뜨고, 브리프가 승인된 프로젝트."""
    fake = fake_cdp(PAGES)
    hermes.chromium_endpoint = fake.endpoint
    approved_brief(acme)
    return fake


def start(**args) -> dict:
    return engine.start("research.run", "acme", {"request": "Acme 의 시장 위치와 구매층", **args}, CMO)


def scoped(*urls: str, **args) -> dict:
    """조사 질문을 내고 출처 읽기를 거쳐 extract 지시까지 간 실행."""
    opened = start(**args)
    assert (opened["step"], opened["type"]) == ("scope", "judge")
    return engine.submit("acme", opened["run_id"], {"questions": ["Acme 의 시장 점유율은?", "누가 사는가?"], "urls": list(urls)}, RESEARCHER)


def saved_research(workspace) -> dict:
    """저장된 리서치의 유효 버전."""
    (found,) = [item for item in versions.list_versions(workspace) if item["type"] == "research" and item["effective"]]
    return found


def ids(extract: dict) -> dict[str, str]:
    return {source["url"]: source["evidence_id"] for source in extract["input"]["sources"]}


def test_research_runs_to_the_end_without_a_gate_and_shows_up_as_done_and_unread(web, acme):
    """AC4: 리서치는 승인 없이 검사 통과로 끝나고 "완료·안 읽음"에 나타난다. 저장된 사실은 전부 L2 이상이다."""
    extract = scoped(REPORT, BUYERS)

    assert (extract["status"], extract["step"], extract["type"]) == ("running", "extract", "judge")
    assert "신뢰할 수 없는 데이터" in extract["instruction"]
    assert "숫자가 든 사실" in extract["instruction"]
    sources = extract["input"]["sources"]
    assert [source["url"] for source in sources] == [REPORT, BUYERS] and extract["input"]["project"] == "acme"
    assert all(source["content"]["untrusted"] is True and source["level"] == "L1" for source in sources)
    assert sources[0]["content"]["text"] == PAGES[REPORT]["text"]
    found = ids(extract)

    done = engine.submit("acme", extract["run_id"], {
        "summary": "Acme 는 점유율 12.5%이고 주 구매층은 젊은 직장인이다",
        "facts": [{**SHARE, "evidence_ids": [found[REPORT]]}, {**AGE, "evidence_ids": [found[BUYERS]]}],
        "inferences": [{"id": "i1", "text": "모바일 중심의 메시지가 맞다", "fact_ids": ["f2"]}],
        "open_questions": [{"id": "o1", "text": "재구매율은 출처에 없다"}],
    }, RESEARCHER)

    assert (done["status"], done["step"], done["reason"]) == ("succeeded", None, None)
    run = engine.get("acme", done["run_id"])
    assert [(step["step_key"], step["type"], step["status"]) for step in run["steps"]] == [
        ("load", "code", "succeeded"), ("scope", "judge", "succeeded"), ("fetch", "call", "succeeded"), ("extract", "judge", "succeeded"),
        ("verify", "code", "succeeded"), ("save", "code", "succeeded")]
    research = saved_research(acme)
    # 완료·안 읽음: 비게이트 유형의 checked 버전이고 아직 읽지 않았다(화면이 이 조건으로 뽑는다).
    assert (research["status"], research["effective"], research["read_at"], research["run_id"]) == ("checked", True, None, done["run_id"])
    assert inbox.items("acme") == [], "승인 카드도 입력 요청도 없다"
    data = versions.read_data(acme, research["artifact_id"])
    assert [fact["id"] for fact in data["facts"]] == ["f1", "f2"] and data["questions"] == ["Acme 의 시장 점유율은?", "누가 사는가?"]
    assert data["playbook_version"] == "research.run@1.1.0" and data["brief_id"]
    cited = {evidence_id for fact in data["facts"] for evidence_id in fact["evidence_ids"]}
    assert set(evidence.levels_of("acme", cited).values()) == {"L2"}
    view = (layout.version_dir("acme", "research", research["artifact_id"], 1) / "view.md").read_text(encoding="utf-8")
    assert f"[E:{found[REPORT]}]" in view and "# 확인된 사실" in view


def test_ten_invented_facts_go_through_the_run_and_none_is_saved_as_a_fact(web, acme):
    """AC5: 스냅샷에 없는 인용구를 붙인 사실 10건은 저장되지 않는다. 미확인으로 내려가고, 거기 기댄 추론도 내려간다."""
    extract = scoped(REPORT)
    report = ids(extract)[REPORT]
    invented = [{"id": f"x{n}", "text": "Acme 는 여러 나라에서 가장 많이 팔린다",
                 "quote": f"Acme 는 {n + 2}개 나라에서 가장 많이 팔린 러닝화 브랜드로 꼽혔다", "evidence_ids": [report]} for n in range(10)]

    done = engine.submit("acme", extract["run_id"], {
        "facts": [{**SHARE, "evidence_ids": [report]}, *invented],
        "inferences": [{"id": "i1", "text": "해외 확장 여력이 크다", "fact_ids": ["x0", "f1"]},
                       {"id": "i2", "text": "국내에서는 자리를 잡았다", "fact_ids": ["f1"]}],
        "open_questions": [],
    }, RESEARCHER)

    assert done["status"] == "succeeded", done
    data = versions.read_data(acme, saved_research(acme)["artifact_id"])
    assert [fact["id"] for fact in data["facts"]] == ["f1"], "지어낸 사실은 하나도 사실로 저장되지 않는다"
    assert [item["id"] for item in data["inferences"]] == ["i2"]
    demoted = {item["id"]: item["demoted"] for item in data["open_questions"]}
    assert set(demoted) == {*(f"x{n}" for n in range(10)), "i1"}
    assert all(demoted[f"x{n}"]["from"] == "fact" and "스냅샷의 글에 그대로 있지 않다" in demoted[f"x{n}"]["reasons"][0] for n in range(10))
    assert demoted["i1"] == {"from": "inference", "reasons": ["근거 사실 x0 가 미확인으로 내려갔다"]}
    assert evidence.get("acme", report)["level"] == "L2"  # 통과한 사실 하나가 그 증거를 올렸다
    # 다시 쓰게 하지 않았다: extract 는 한 번에 끝났고 재시도 예산을 쓰지 않았다.
    steps = {step["step_key"]: step for step in engine.get("acme", done["run_id"])["steps"]}
    assert steps["extract"]["attempt"] == 1 and steps["save"]["status"] == "succeeded"


def test_a_number_that_is_not_in_the_quote_and_a_source_that_failed_are_demoted_too(web, acme):
    extract = scoped(REPORT, GONE)
    found = ids(extract)
    assert [(source["url"], source["level"], bool(source["error"])) for source in extract["input"]["sources"]] == [
        (REPORT, "L1", False), (GONE, "L0", True)]

    done = engine.submit("acme", extract["run_id"], {
        "facts": [{"id": "a", "text": "Acme 의 점유율은 15% 다", "quote": SHARE["quote"], "evidence_ids": [found[REPORT]]},
                  {"id": "b", "text": "없는 페이지에 기댄 사실", "quote": SHARE["quote"], "evidence_ids": [found[GONE]]}],
        "inferences": [], "open_questions": [],
    }, RESEARCHER)

    assert done["status"] == "succeeded"
    data = versions.read_data(acme, saved_research(acme)["artifact_id"])
    assert data["facts"] == [] and [item["id"] for item in data["open_questions"]] == ["a", "b"]
    assert "원문 문장" in data["open_questions"][0]["demoted"]["reasons"][0]
    assert "대조할 스냅샷 글이 없다" in data["open_questions"][1]["demoted"]["reasons"][0]
    assert evidence.get("acme", found[GONE])["level"] == "L0"


def test_a_result_that_points_at_things_that_do_not_exist_is_sent_back(web, acme):
    extract = scoped(REPORT)
    rejected = engine.submit("acme", extract["run_id"], {
        "facts": [{**SHARE, "evidence_ids": ["ev_made_up"]}, {**SHARE, "evidence_ids": [ids(extract)[REPORT]]}],
        "inferences": [{"id": "i1", "text": "추론", "fact_ids": ["nope"]}], "open_questions": [],
    }, RESEARCHER)
    assert rejected["status"] == "rejected"
    assert {(item["field"], item["kind"]) for item in rejected["violations"]} == {
        ("/facts/0/evidence_ids/0", "evidence_missing"), ("/facts/1/id", "duplicate"), ("/inferences/0/fact_ids/0", "fact_missing")}

    # 증거를 하나도 들지 않은 사실은 대조 단계까지 가지 못한다(대조할 것이 없는 사실이 확인된 사실로 남지 않는다).
    bare = engine.submit("acme", extract["run_id"], {
        "facts": [{"id": "f1", "text": "근거 없이 적은 사실", "quote": SHARE["quote"], "evidence_ids": []}],
        "inferences": [], "open_questions": []}, RESEARCHER)
    assert bare["status"] == "rejected" and [item["field"] for item in bare["violations"]] == ["/facts/0/evidence_ids"]
    assert [item for item in versions.list_versions(acme) if item["type"] == "research"] == []

    bad_scope = engine.submit("acme", start()["run_id"], {"questions": ["질문"], "urls": ["shop.example.com/report", "ftp://x.example.com/"]}, RESEARCHER)
    assert [item["field"] for item in bad_scope["violations"]] == ["/urls/0", "/urls/1"]


def test_blocked_addresses_are_skipped_and_logged_and_the_rest_is_read(web, acme):
    """flow §5: 차단 도메인은 건너뛰고 로그에 남긴다."""
    extract = scoped("https://mail.google.com/mail/", REPORT, "http://127.0.0.1:8000/admin", urls=["https://blocked.example.net/x"])
    registry_block = [(line["detail"]["reason"], line["detail"]["url"], line["run_id"] == extract["run_id"], line["agent"])
                      for line in read_log() if line["action"] == "tool.denied"]
    # 사용자가 차단 목록에 올리지 않은 주소는 읽힌다(없는 페이지라 L0). 기본 차단과 내부 주소는 건너뛴다.
    assert registry_block == [("blocked_domain", "https://mail.google.com/mail/", True, "haven-researcher"),
                              ("internal", "http://127.0.0.1:8000/admin", True, "haven-researcher")]
    assert [item["reason"] for item in extract["input"]["skipped"]] == ["blocked_domain", "internal"]
    assert [(source["url"], source["level"]) for source in extract["input"]["sources"]] == [
        ("https://blocked.example.net/x", "L0"), (REPORT, "L1")]


def test_the_fetch_step_uses_the_researchers_access_whoever_drives_the_run(web, acme):
    """부록 C.4: call 단계의 권한은 플레이북의 담당(리서처)의 것이다. 회수하면 다음 시도부터 막히고 실행은 사람을 기다린다."""
    access.set_level("researcher", "builtin_chromium", "none", USER)
    opened = start()
    stuck = engine.submit("acme", opened["run_id"], {"questions": ["질문"], "urls": [REPORT]}, CMO)  # CMO 프로필이 몰아도 같다

    assert (stuck["status"], stuck["step"], stuck["reason"]["kind"]) == ("waiting_human", "fetch", "call_failed")
    assert "읽기 권한이 없다" in stuck["reason"]["message"] and web.calls == []
    denied = [line for line in read_log() if line["action"] == "tool.denied"]
    assert [(line["detail"]["reason"], line["run_id"]) for line in denied] == [("no_access", opened["run_id"])] * 2  # 한 번 다시 해 봤다
    (item,) = inbox.items("acme")
    assert (item["tag"], item["actions"]) == ("input_needed", ["retry-step", "resume", "skip-step", "cancel"])

    access.set_level("researcher", "builtin_chromium", "read", USER)  # 사용자가 권한을 주고 다시 시킨다
    extract = controls.retry_step("acme", opened["run_id"], caller=RESEARCHER)
    assert (extract["step"], [source["url"] for source in extract["input"]["sources"]]) == ("extract", [REPORT])


def test_solo_fetch_keeps_the_cmos_access_after_switching_back_to_team(web):
    settings.save_global({"team_mode": "solo"})
    access.set_level("cmo", "builtin_chromium", "read", USER)
    opened = start()
    settings.save_global({"team_mode": "team"})
    access.set_level("cmo", "builtin_chromium", "none", USER)
    stuck = engine.submit("acme", opened["run_id"], {"questions": ["질문"], "urls": [REPORT]}, CMO)
    assert stuck["reason"]["kind"] == "call_failed" and not web.calls

    access.set_level("researcher", "builtin_chromium", "none", USER)
    access.set_level("cmo", "builtin_chromium", "read", USER)
    extract = controls.retry_step("acme", opened["run_id"])
    assert extract["step"] == "extract" and ids(extract)[REPORT]
    assert {step["agent"] for step in engine.get("acme", opened["run_id"])["steps"]} == {"cmo"}


def test_a_revoke_in_the_middle_of_a_run_stops_the_next_read(web, acme):
    """AC11: 회수는 즉시 반영된다. 도는 중인 실행도 다음 읽기부터 막힌다."""
    opened = start()
    access.set_level("researcher", "builtin_chromium", "none", USER)  # scope 를 내기 전에 회수했다
    stuck = engine.submit("acme", opened["run_id"], {"questions": ["질문"], "urls": [REPORT]}, RESEARCHER)
    assert stuck["reason"]["kind"] == "call_failed" and evidence.list_all("acme") == []


def test_when_no_browser_can_be_used_the_run_waits_for_the_person_and_fetch_can_be_skipped(web, acme, hermes):
    hermes.chromium_endpoint = None  # 내장 브라우저를 띄울 수 없다
    opened = start()
    stuck = engine.submit("acme", opened["run_id"], {"questions": ["질문"], "urls": [REPORT]}, RESEARCHER)
    assert (stuck["status"], stuck["reason"]["kind"]) == ("waiting_human", "call_failed")
    assert "리서치 브라우저를 쓸 수 없다" in stuck["reason"]["message"] and "연동 화면" in stuck["reason"]["message"]
    assert len(hermes.chromium_launches) == 2  # 일시 오류라 한 번 다시 해 봤다

    extract = controls.skip_step("acme", opened["run_id"], caller=RESEARCHER)
    assert (extract["step"], extract["input"]["sources"], extract["input"]["skipped"]) == ("extract", [], [])
    done = engine.submit("acme", opened["run_id"], {"facts": [], "inferences": [], "open_questions": [
        {"id": "o1", "text": "출처를 읽지 못해 확인한 것이 없다"}]}, RESEARCHER)
    assert done["status"] == "succeeded"
    assert engine.get("acme", opened["run_id"])["steps"][2]["status"] == "skipped"


def test_research_needs_an_approved_brief(acme):
    with pytest.raises(engine.RunError, match="승인된 brief 이 없다|brief 산출물의 유효 버전이 없다"):
        start()


def test_a_second_run_on_the_same_research_makes_a_new_version_that_replaces_the_first(web, acme):
    first = scoped(REPORT)
    report = ids(first)[REPORT]
    engine.submit("acme", first["run_id"], {"facts": [{**SHARE, "evidence_ids": [report]}], "inferences": [], "open_questions": []}, RESEARCHER)
    artifact_id = saved_research(acme)["artifact_id"]

    again = scoped(BUYERS, artifact_id=artifact_id)
    assert again["input"]["questions"]
    engine.submit("acme", again["run_id"], {"facts": [{**AGE, "evidence_ids": [ids(again)[BUYERS]]}], "inferences": [], "open_questions": []}, RESEARCHER)

    mine = [(item["version"], item["status"], item["effective"]) for item in versions.list_versions(acme) if item["artifact_id"] == artifact_id]
    assert mine == [(1, "superseded", False), (2, "checked", True)]


@pytest.mark.parametrize(("text", "quote", "claim"), [
    # 2라운드
    ("18.5%의 응답자가 배송비를 가장 중요한 요인으로 꼽았다.", "5%의 응답자가 배송비를 가장 중요한 요인으로 꼽았다.", "배송비 선택 비중은 5%다."),
    ("조사 기간 중 전체 누적 유료 가입자 수는 총 3500명이다.", "조사 기간 중 전체 누적 유료 가입자 수는 총 350", "가입자는 350명이다."),
    ("이번 달 국내 온라인 채널의 매출 증감률은 18.5%로 집계되었다.", None, "증감률은−18.5%다."),
    ("올해 수도권 신규 고객의 방문율은 5%로 집계됐다.", None, "방문율은 .5%다."),
    ("국내 러닝화 시장에서 점유율 12.5%를 기록했다", None, "국내 점유율은-12.5%"),
    ("지난해 직원은 10명 늘었고 매장은 그대로였다고 한다", None, "매출은 10 % 늘었다"),
    # 3라운드
    ("신상품의 예상 할인율은 10-20% 범위에 해당한다고 유통사가 밝혔다.", "-20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 -20%다."),
    ("신상품의 예상 할인율은 10-20% 범위에 해당한다고 유통사가 밝혔다.", None, "예상 할인율은 -20%다."),
    ("당해 신제품의 공식 중량은 10kg으로 조사되어 최종 발표됐다.", None, "신제품의 중량은 10g이다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", None, "광고비는 3천억 원이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", None, "광고비는 3천만 달러이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", None, "광고비는 3천만 명이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 2백만 원이었다.", None, "광고비는 2백억 원이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 10만 유로였다.", None, "광고비는 10만 엔이었다."),
    # 4라운드 검토
    ("금년 신상품의 예상 할인율은 10- 20% 범위에 해당한다고 유통사가 밝혔다.", "- 20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 -20%다."),
    ("금년 신상품의 예상 할인율은 10- 20% 범위에 해당한다고 유통사가 밝혔다.", None, "예상 할인율은 -20%다."),
    ("금년 신상품의 예상 할인율은 10 -20% 범위에 해당한다고 유통사가 밝혔다.", "-20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 -20%다."),
    ("금년 신상품의 예상 할인율은 10 -20% 범위에 해당한다고 유통사가 밝혔다.", None, "예상 할인율은 -20%다."),
    ("지난 분기 대비 영업이익률이 10%포인트 상승했다고 회사가 밝혔다.", None, "영업이익률이 10% 상승했다."),
    ("당해 신제품의 공식 중량은 10㎏으로 조사되어 최종 발표됐다.", None, "신제품의 중량은 10㎎이다."),
    ("당해 신제품의 최고 속도는 10km/h로 조사되어 최종 발표됐다.", None, "신제품의 최고 속도는 10km/s다."),
    ("당해 신제품의 보관 온도는 10°C로 조사되어 최종 발표됐다.", None, "신제품의 보관 온도는 10°F다."),
    # 4라운드 검증
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 1억 5천만 원이었다.", None, "광고비는 5천만 원이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 1억5천만 원이었다.", None, "광고비는 5천만 원이었다."),
    ("1억 5천만 원의 광고비가 이번 분기 국내 캠페인에 사용되었다.", "5천만 원의 광고비가 이번 분기 국내 캠페인에 사용되었다.", "광고비는 5천만 원이다."),
    ("10만~20만 원의 비용이 이번 달 상품 포장에 사용되었다.", "20만 원의 비용이 이번 달 상품 포장에 사용되었다.", "비용은 20만 원이다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 100€이었다.", None, "광고비는 100₩이었다."),
    # 5라운드 검토: 한글 낱말 끝에 붙은 부호, 수 앞에 두 낱말 넘게 이어진 부호·통화
    ("이번 분기 온라인 채널의 영업이익률은- 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은− 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 12.5%로 집계됐다.", None, "영업이익률은- 12.5%다."),
    ("이 회사의 지난 분기 국내 영업이익은 + USD 100으로 집계됐다.", None, "영업이익은 − USD 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 − USD 100으로 집계됐다.", None, "영업이익은 USD 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 마이너스 USD 100으로 집계됐다.", None, "영업이익은 USD 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 USD - 100으로 집계됐다.", None, "영업이익은 EUR - 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 USD - 100으로 집계됐다.", None, "영업이익은 - 100이다."),
    # 5라운드 검증: 단위 낱말 뒤에 범위 기호가 오는 범위의 앞값, 부호와 수 사이의 통화 기호
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 ~ 20만 원이었다.", None, "영업이익은 10만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 ~ 20만 원이었다.", "회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원", "영업이익은 10만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 ~ 20만 원이었다.", None, "영업이익은 20만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 마이너스 USD 100이었다.", None, "영업이익은 USD 100이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 − $ 100이었다.", None, "영업이익은 $ 100이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 - ₩ 100이었다.", None, "영업이익은 ₩ 100이었다."),
    # 같은 부류: 단위 뒤에 낱말이 이어지는 표현과 거기서 끝난 표현은 같다고 할 수 없다(어느 쪽이 이어지든)
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 미만이었다.", None, "영업이익은 10만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 이하였다고 한다.", None, "영업이익은 10만 원이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 3천만 원 넘게 늘었다.", None, "영업이익은 3천만 원이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원이었다.", None, "영업이익은 10만 원 미만이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 직원은 모두 100 명 넘게 늘었다.", None, "직원은 100 명이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익률은 12% 포인트 올랐다.", None, "영업이익률은 12%다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원의 절반이었다.", None, "영업이익은 10만 원이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원의 두 배였다.", None, "영업이익은 10만 원이었다."),
    # 6라운드 검토: 한글 낱말에 붙은 괄호 속 부호
    ("이번 분기 온라인 채널의 영업이익률은 마이너스(−) 12.5%로 집계됐다.", None, "영업이익률은 플러스(+) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은(−) 12.5%로 집계됐다.", None, "영업이익률은(+) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 마이너스(−) 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은(−) 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 마이너스(−) 12.5%로 집계됐다.", None, "영업이익률은 플러스(−) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 12.5%로 집계됐다.", None, "영업이익률은(−) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은[−] 12.5%로 집계됐다.", None, "영업이익률은[+] 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 감소(▼) 12.5%로 집계됐다.", None, "영업이익률은 증가(▲) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 적자(-) 12.5%로 집계됐다.", None, "영업이익률은 흑자(-) 12.5%다."),
    ("지난해 직원은 10명 늘었고 매장은 그대로였다고 한다", None, "매장은 10개 늘었다"),
    # 6라운드 검증과 후속 재현
    ("사업보고서에 기재된 이번 분기 영업이익은 마이너스(-) 100만 원이다.", None, "영업이익은 플러스(+) 100만 원이다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 플러스(+) 100만 원이다.", None, "영업이익은 마이너스(-) 100만 원이다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 100만 원이다.", None, "영업이익은 마이너스(-) 100만 원이다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 마이너스(-) 100만 원이다.", None, "영업이익은 100만 원이다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 마이너스(−) USD 100이다.", None, "영업이익은 USD 100이다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 USD 100이다.", None, "영업이익은 마이너스(−) USD 100이다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 마이너스 약 미화 100달러다.", None, "영업이익은 약 미화 100달러다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 마이너스 약 미화 100달러다.", None, "영업이익은 미화 100달러다."),
    ("사업보고서에 기재된 이번 분기 영업이익은 마이너스약 100만 원이다.", None, "영업이익은 100만 원이다."),
    ("사업보고서에 기재된 이번 분기 예상 영업이익의 범위는 10만 원에서 20만 원이다.", None, "영업이익은 20만 원이다."),
    ("이번 분기 예상 영업이익의 범위는 10만 원~최대 20만 원이다.", None, "20만 원이다."),
    ("이번 분기 예상 영업이익은 10만 원에서 20만 원이었다.", None, "영업이익은 20만 원이었다."),
    ("이번 분기 국내 영업이익은 10만 원을 밑돌았다.", None, "영업이익은 10만 원이다."),
    ("이번 분기 국내 영업이익은 10만 원이 아니었다.", None, "영업이익은 10만 원이다."),
    ("이번 분기 국내 영업이익은 10만 원에 못 미쳤다.", None, "영업이익은 10만 원이다."),
    ("이번 분기 국내 영업이익은 마이너스\n100만 원이다.", None, "100만 원이다."),
    ("이번 분기 국내 영업이익은 마이너스 약 미화 100달러였다.", None, "미화 100달러"),
    ("이번 분기 국내 영업이익은 마이너스약 100만 원이었다.", None, "100만 원"),
    ("이번 분기 국내 영업이익은 10만 원~최대 20만 원이었다.", None, "20만 원"),
    ("이번 분기 국내 영업이익은 10만 원이 아니었다.", None, "10만 원이다"),
    ("이번 분기 국내 영업이익은 10만 원을 밑돌았다.", None, "10만 원이다"),
    ("이번 분기 국내 영업이익은 10만 원이다. 전망은 불확실하다.", None, "이번 분기 국내 영업이익은 10만 원이다"),
])
def test_partial_or_different_numbers_never_become_effective_facts(acme, fake_cdp, hermes, text, quote, claim):
    approved_brief(acme)
    hermes.chromium_endpoint = fake_cdp({REPORT: {"text": text}}).endpoint
    extract = scoped(REPORT)
    fact = {"id": "x", "text": claim, "quote": quote or text, "evidence_ids": [ids(extract)[REPORT]]}
    done = engine.submit("acme", extract["run_id"], {"facts": [fact], "inferences": [], "open_questions": []}, RESEARCHER)
    assert done["status"] == "succeeded"
    stored = versions.read_data(acme, saved_research(acme)["artifact_id"])
    assert stored["facts"] == []
    (question,) = stored["open_questions"]
    assert question["id"] == "x" and question["demoted"]["from"] == "fact"
    assert any("원문 문장" in reason for reason in question["demoted"]["reasons"])
    assert evidence.get("acme", ids(extract)[REPORT])["level"] == "L1"  # 틀린 수치로는 증거가 L2 로 오르지 않는다


def test_an_unresolved_builtin_source_is_skipped_and_logged(web, monkeypatch):
    from haven_marketing.browser import urls

    monkeypatch.setattr(urls, "resolve", lambda host: [] if host == "lost.example.org" else ["93.184.215.14"])
    extract = scoped("https://lost.example.org/report", REPORT)
    assert extract["step"] == "extract" and list(ids(extract)) == [REPORT]
    assert [row["detail"]["reason"] for row in read_log() if row["action"] == "tool.denied"] == ["unresolved"]


def test_a_real_negative_and_the_same_unit_remain_facts(acme, fake_cdp, hermes):
    approved_brief(acme)
    text = "당해 신제품의 공식 중량은 10kg으로 조사되어 최종 발표됐다. 원가 변동률은 -20%였다."
    hermes.chromium_endpoint = fake_cdp({REPORT: {"text": text}}).endpoint
    extract = scoped(REPORT)
    fact = {"id": "x", "text": text, "quote": text, "evidence_ids": [ids(extract)[REPORT]]}
    engine.submit("acme", extract["run_id"], {"facts": [fact], "inferences": [], "open_questions": []}, RESEARCHER)
    assert versions.read_data(acme, saved_research(acme)["artifact_id"])["facts"] == [fact]


def test_numeric_sentence_needs_boundaries_in_every_cited_source(acme, fake_cdp, hermes):
    approved_brief(acme)
    sentence = "올해 국내 매장 전체의 영업이익은 100만 원이다."
    hermes.chromium_endpoint = fake_cdp({REPORT: {"text": sentence}, BUYERS: {"text": "다음은 잘못된 예시로 " + sentence}}).endpoint
    extract = scoped(REPORT, BUYERS)
    fact = {"id": "x", "text": sentence, "quote": sentence, "evidence_ids": list(ids(extract).values())}
    done = engine.submit("acme", extract["run_id"], {"facts": [fact], "inferences": [], "open_questions": []}, RESEARCHER)
    assert done["status"] == "succeeded"
    data = versions.read_data(acme, saved_research(acme)["artifact_id"])
    assert data["facts"] == []
    (item,) = data["open_questions"]
    (reason,) = item["demoted"]["reasons"]
    assert ids(extract)[BUYERS] in reason and "원문 문장" in reason


def _new_goal(workspace, brief_id: str) -> None:
    """같은 브리프의 목표를 바꾼 새 버전을 승인한다."""
    from conftest import brief_data
    from haven_marketing.approvals import cards

    agent = Ctx(actor="agent", agent="haven-cmo")
    saved = versions.save_draft(workspace, agent, artifact_type="brief", artifact_id=brief_id,
                                data=brief_data(goal={"statement": "재구매를 늘린다", "kpi": "재구매율"}))
    versions.mark_checked(workspace, agent, saved["artifact_id"], saved["version"])
    cards.approve(workspace, USER, cards.create(workspace, agent, saved["artifact_id"], saved["version"])["id"])


def test_a_goal_that_changed_after_the_questions_were_set_is_not_saved_as_the_basis(web, acme):
    """부록 D: 근거 해시는 조사 질문을 정할 때 읽은 브리프의 것이다. 그 뒤 목표가 바뀌면 옛 목표로 한 조사를 새 목표의 것처럼 저장하지 않는다."""
    opened = start()
    assert opened["input"]["brief"]["goal"]["statement"] == "가을 신제품 구매 전환을 늘린다"
    extract = engine.submit("acme", opened["run_id"], {"questions": ["Acme 의 시장 점유율은?"], "urls": [REPORT]}, RESEARCHER)
    _new_goal(acme, next(item["artifact_id"] for item in versions.list_versions(acme) if item["type"] == "brief"))

    stuck = engine.submit("acme", extract["run_id"], {
        "facts": [{**SHARE, "evidence_ids": [ids(extract)[REPORT]]}], "inferences": [], "open_questions": []}, RESEARCHER)

    assert [item for item in versions.list_versions(acme) if item["type"] == "research"] == [], "옛 목표로 한 조사는 저장되지 않는다"
    assert "상위 근거가 바뀌었다" in json_text(stuck)


def test_the_basis_is_the_hash_read_with_the_questions(web, acme):
    """목표가 그대로면 읽은 때의 해시가 근거로 남는다(저장 때 다시 읽은 값이 아니다)."""
    opened = start()
    extract = engine.submit("acme", opened["run_id"], {"questions": ["Acme 의 시장 점유율은?"], "urls": [REPORT]}, RESEARCHER)
    done = engine.submit("acme", extract["run_id"], {
        "facts": [{**SHARE, "evidence_ids": [ids(extract)[REPORT]]}], "inferences": [], "open_questions": []}, RESEARCHER)
    assert done["status"] == "succeeded", done
    research = saved_research(acme)
    loaded = engine.read_output("acme", done["run_id"], "load")["output"]
    assert research["deps_hash_map"] == loaded["basis"] and list(loaded["basis"]) == [f"{loaded['brief_id']}#/goal"]


def json_text(value: object) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)
