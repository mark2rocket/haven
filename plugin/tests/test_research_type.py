"""리서치 산출물의 저장 검사(PRD §7.1, AC5): 확인된 사실은 인용구가 스냅샷에 있고 증거가 L2 이상일 때만 저장된다."""
from __future__ import annotations

import pytest
from conftest import COMMON, read_log

from haven_marketing.contracts.artifact_types import ContractViolation
from haven_marketing.evidence import store
from haven_marketing.state import layout, versions
from haven_marketing.state.workspace import Ctx, Workspace

AGENT = Ctx(actor="agent", agent="haven-researcher")
TEXT = ("Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다. 연간 판매량은 1,200,000켤레다. "
        "주요 구매층은 25세에서 34세 사이의 직장인이며 구매의 60%가 모바일 앱에서 일어난다.")
SHARE = "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다."
BUYERS = "주요 구매층은 25세에서 34세 사이의 직장인이며 구매의 60%가 모바일 앱에서 일어난다."


def page(text: str = TEXT, url: str = "https://example.com/report") -> str:
    return store.save_page("acme", AGENT, url=url, final_url=url, title="보고", text=text, links=[], via="builtin",
                           sensitive=False)["evidence_id"]


def fact(fact_id: str, text: str, quote: str, *evidence_ids: str) -> dict:
    return {"id": fact_id, "text": text, "quote": quote, "evidence_ids": list(evidence_ids)}


def research(facts: list[dict], inferences: list[dict] | None = None, open_questions: list[dict] | None = None) -> dict:
    return {**COMMON, "brief_id": None, "questions": ["Acme 의 시장 위치는?"], "facts": facts, "inferences": inferences or [],
            "open_questions": open_questions or []}


def save(data: dict) -> dict:
    return versions.save_draft(Workspace("acme"), AGENT, artifact_type="research", title="경쟁사 조사", data=data)


def kinds(error: ContractViolation) -> list[tuple[str, str]]:
    return [(item["field"], item["kind"]) for item in error.violations]


def test_ten_facts_whose_quotes_are_not_in_the_snapshot_are_not_saved(acme):
    """AC5: 스냅샷에 없는 인용구를 붙인 사실 10건은 저장되지 않는다."""
    evidence_id = page()
    store.match_claim("acme", AGENT, evidence_id, SHARE, None)  # 증거 자체는 다른 인용구로 L2 가 됐다
    invented = [fact(f"f{n}", "Acme 는 여러 나라에서 가장 많이 팔린다", f"Acme 는 {n + 2}개 나라에서 가장 많이 팔린 러닝화라고 한다", evidence_id)
                for n in range(10)]
    before = read_log()

    with pytest.raises(ContractViolation) as refused:
        save(research(invented))

    assert kinds(refused.value) == [(f"/facts/{n}/quote", "quote_not_found") for n in range(10)]
    assert read_log() == before, "거부된 저장은 줄을 남기지 않는다"
    assert not (layout.workspace_dir("acme") / "artifacts" / "research").exists()

    # 한 건만 섞여 있어도 버전 전체가 거부된다.
    with pytest.raises(ContractViolation) as refused:
        save(research([fact("ok", SHARE, SHARE, evidence_id), invented[0]]))
    assert kinds(refused.value) == [("/facts/1/quote", "quote_not_found")]


def test_every_saved_fact_rests_on_evidence_at_level_two_or_higher(acme):
    """AC5: 저장된 사실은 전부 L2 이상이다. 스냅샷에 있는 인용구라도 대조를 거치지 않은 증거(L1)로는 저장되지 않는다."""
    evidence_id, other = page(), page(url="https://example.com/buyers")
    with pytest.raises(ContractViolation) as refused:
        save(research([fact("share", SHARE, SHARE, evidence_id)]))
    assert kinds(refused.value) == [("/facts/0/evidence_ids/0", "evidence_level")]
    assert refused.value.violations[0]["allowed"] == ["L2", "L3"]

    for quote, target in ((SHARE, evidence_id), (BUYERS, other)):
        assert store.match_claim("acme", AGENT, target, quote, None)["matched"]
    saved = save(research(
        [fact("share", SHARE, SHARE, evidence_id), fact("buyers", BUYERS, BUYERS, other)],
        inferences=[{"id": "i1", "text": "젊은 직장인을 겨냥한 메시지가 맞다", "fact_ids": ["buyers"]}],
        open_questions=[{"id": "o1", "text": "재구매율은 알 수 없다"}],
    ))
    versions.mark_checked(Workspace("acme"), AGENT, saved["artifact_id"], saved["version"])

    stored = versions.get(Workspace("acme"), saved["artifact_id"], saved["version"])
    assert (stored["status"], stored["effective"]) == ("checked", True)  # 비게이트: 검사 통과가 곧 유효
    data = versions.read_data(Workspace("acme"), saved["artifact_id"])
    cited = {evidence for item in data["facts"] for evidence in item["evidence_ids"]}
    assert cited == {evidence_id, other}
    assert set(store.levels_of("acme", cited).values()) == {"L2"}


@pytest.mark.parametrize(("change", "expected"), [
    (lambda ids: research([fact("a", SHARE, SHARE, "ev_nothing")]), ("/facts/0/evidence_ids/0", "evidence_missing")),
    (lambda ids: research([fact("a", SHARE, SHARE, ids["failed"])]), ("/facts/0/evidence_ids/0", "no_snapshot")),
    (lambda ids: research([fact("a", "점유율은 15% 다", SHARE, ids["ok"])]), ("/facts/0/text", "numeric_sentence_mismatch")),
    (lambda ids: research([fact("a", "점유율은 12.5% 다", "점유율 12.5%", ids["ok"])]), ("/facts/0/quote", "quote_too_short")),
    (lambda ids: research([fact("a", SHARE, SHARE, ids["ok"], ids["elsewhere"])]), ("/facts/0/quote", "quote_not_found")),
    (lambda ids: research([fact("a", SHARE, SHARE, ids["ok"])],
                          inferences=[{"id": "i", "text": "추론", "fact_ids": ["gone"]}]), ("/inferences/0/fact_ids/0", "fact_missing")),
    (lambda ids: research([fact("a", SHARE, SHARE, ids["ok"])],
                          open_questions=[{"id": "a", "text": "같은 ID"}]), ("/open_questions/0/id", "duplicate")),
    (lambda ids: research([{"id": "a", "text": "증거 없는 사실", "quote": SHARE, "evidence_ids": []}]), ("/facts/0/evidence_ids", "schema")),
    (lambda ids: research([{"id": "a", "text": "인용구 없는 사실", "evidence_ids": [ids["ok"]]}]), ("/facts/0", "schema")),
])
def test_a_fact_that_cannot_be_traced_to_a_snapshot_is_refused(acme, change, expected):
    ids = {"ok": page(), "elsewhere": page("전혀 다른 내용의 페이지다. 여기에는 그 인용구가 없다.", "https://example.com/other"),
           "failed": store.save_failure("acme", AGENT, url="https://example.com/gone", via="builtin", error="404")["evidence_id"]}
    store.match_claim("acme", AGENT, ids["ok"], SHARE, None)
    with pytest.raises(ContractViolation) as refused:
        save(change(ids))
    assert expected in kinds(refused.value)


def test_a_fact_resting_on_evidence_changed_after_it_matched_is_not_saved(acme):
    """대조를 통과해 L2 가 된 뒤에 파일이 바뀐 증거로는 사실을 저장할 수 없다."""
    evidence_id = page()
    store.match_claim("acme", AGENT, evidence_id, SHARE, None)
    path = layout.evidence_dir("acme", evidence_id) / "text.txt"
    path.write_text(TEXT + " 점유율은 99%라고도 한다.", encoding="utf-8")

    with pytest.raises(ContractViolation) as refused:
        save(research([fact("a", SHARE, SHARE, evidence_id)]))
    assert kinds(refused.value) == [("/facts/0/evidence_ids/0", "snapshot_changed")]
    assert versions.list_versions(Workspace("acme")) == []


def test_a_fact_that_cites_no_evidence_is_not_saved(acme):
    """증거를 하나도 들지 않은 사실은 대조할 것이 없다: 저장되지 않는다(스키마가 막는다)."""
    with pytest.raises(ContractViolation) as refused:
        save(research([{"id": "f1", "text": "근거 없이 적은 사실", "quote": SHARE, "evidence_ids": []}]))
    assert [item["field"] for item in refused.value.violations] == ["/facts/0/evidence_ids"]
    assert versions.list_versions(Workspace("acme")) == []


def test_checking_a_draft_revalidates_its_evidence(acme):
    eid = page()
    store.match_claim("acme", AGENT, eid, SHARE, None)
    draft = save(research([fact("a", SHARE, SHARE, eid)]))
    (layout.evidence_dir("acme", eid) / "text.txt").write_text(TEXT + " 변경", encoding="utf-8")
    with pytest.raises(ContractViolation) as refused:
        versions.mark_checked(acme, AGENT, draft["artifact_id"], 1)
    assert kinds(refused.value) == [("/facts/0/evidence_ids/0", "snapshot_changed")]
    assert not versions.get(acme, draft["artifact_id"], 1)["effective"]


def test_wrong_scale_cannot_use_an_already_matched_snapshot(acme):
    quote = "이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다."
    eid = page(quote)
    assert store.match_claim("acme", AGENT, eid, quote, quote)["matched"]
    with pytest.raises(ContractViolation) as refused:
        save(research([fact("ad", "광고비는 3천억 원이었다.", quote, eid)]))
    assert kinds(refused.value) == [("/facts/0/text", "numeric_sentence_mismatch")]
    assert not versions.list_versions(acme)


def test_an_already_matched_second_source_cannot_justify_a_fragment(acme):
    first, second = page(), page("인용이 잘못된 예로 " + SHARE)
    for eid in (first, second):
        assert store.match_claim("acme", AGENT, eid, SHARE, None)["matched"]
    with pytest.raises(ContractViolation) as refused:
        save(research([fact("share", SHARE, SHARE, first, second)]))
    assert kinds(refused.value) == [("/facts/0/text", "numeric_sentence_mismatch")]
    assert second in refused.value.violations[0]["message"]
