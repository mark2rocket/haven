"""`strategy.build`(부록 C.5, PRD §5.2·§6.4 B): 브리프·리서치 읽기 → 전략 초안 → 계약 검사와 저장 → 승인."""
from __future__ import annotations

import pytest
from conftest import approved_brief
from planning import approved_strategy, strategy_draft

from haven_marketing.approvals import cards
from haven_marketing.contracts import artifact_types
from haven_marketing.runner import controls, engine
from haven_marketing.runner.engine import Caller
from haven_marketing.state import layout, versions
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")
PLANNER = Caller(actor="agent", agent="haven-planner")
SECTIONS = ["positioning", "kpis", "segments", "messages", "hypotheses", "not_doing"]
KEYS = sorted([*SECTIONS, "schema_version", "playbook_version", "contract_versions", "brief_id", "research_id", "warnings"])


def opened(**args) -> dict:
    return engine.start("strategy.build", "acme", args, PLANNER)


def rejected(draft: dict) -> list[tuple[str, str]]:
    reply = engine.submit("acme", opened()["run_id"], draft, PLANNER)
    assert reply["status"] == "rejected", reply
    return [(item["field"], item["kind"]) for item in reply["violations"]]


def test_a_strategy_is_saved_with_the_fixed_sections_and_waits_for_approval(acme):
    brief = approved_brief(acme)
    judge = opened()

    assert (judge["step"], judge["type"]) == ("draft", "judge")
    assert sorted(judge["schema"]["required"]) == sorted(SECTIONS) and judge["schema"]["additionalProperties"] is False
    assert judge["input"]["brief"]["goal"] and judge["input"]["research"] is None
    assert set(judge["input"]["vocab"]) == {"channels", "targeting_keys", "placements", "bid_strategies", "cta"}
    assert "예산과 성과 수치를 쓰지 않는다" in judge["instruction"]

    waiting = engine.submit("acme", judge["run_id"], strategy_draft(), PLANNER)
    assert (waiting["status"], waiting["reason"]["kind"]) == ("waiting_human", "approval")
    (artifact_id,) = waiting["reason"]["artifact_ids"]
    found = versions.get(acme, artifact_id, 1)
    assert (found["type"], found["status"], found["title"]) == ("strategy", "in_review", "전략 · 가을 캠페인 브리프")
    assert sorted(found["deps_hash_map"]) == [f"{brief}#/constraints", f"{brief}#/goal", f"{brief}#/market", f"{brief}#/period"]
    assert "channel_vocab#/channels/meta" in found["vocab_refs"] and "channel_vocab#/placements/google/search" in found["vocab_refs"]

    data = versions.read_data(acme, artifact_id, 1)
    assert sorted(data) == KEYS
    assert (data["brief_id"], data["research_id"], data["playbook_version"]) == (brief, None, "strategy.build@1.0.0")
    assert data["positioning"]["target"] == "25~34세 러너"  # 전략의 서술에는 수가 들어갈 수 있다(계산기가 검증하지 않는다)
    assert [(item["field"], item["kind"]) for item in data["warnings"]] == [("/kpis/1/baseline", "no_baseline")]
    view = (layout.version_dir("acme", "strategy", artifact_id, 1) / "view.md").read_text(encoding="utf-8")
    assert "# 메시지 매트릭스" in view and "- If 입문 러너에게 착화감 메시지를 보여 주면 → Then 구매 전환이 늘어난다 → Measured by 구매 전환 수" in view
    assert "신규 방문: 기준선 없음" in view and "# 경고" in view

    (approval_id,) = waiting["reason"]["approval_ids"]
    cards.approve(acme, USER, approval_id)
    assert controls.after_decision("acme", approval_id)["status"] == "succeeded"
    assert versions.get(acme, artifact_id)["status"] == "approved"


def test_it_needs_an_approved_brief(acme):
    with pytest.raises(engine.RunError, match="승인된 brief 이 없다|brief 산출물의 유효 버전이 없다"):
        opened()


def test_values_outside_the_vocabulary_contracts_are_refused_with_the_allowed_list(acme):
    approved_brief(acme)
    draft = strategy_draft()
    messages = [{**draft["messages"][0], "channel": "tiktok"}, {**draft["messages"][1], "placement": "feed", "cta": "buy", "bid_strategy": "cheap"}]
    segments = [{**draft["segments"][0], "targeting": [{"key": "income", "value": "상위"}]}]
    reply = engine.submit("acme", opened()["run_id"], {**draft, "messages": messages, "segments": segments}, PLANNER)

    assert reply["status"] == "rejected"
    found = {item["field"]: item for item in reply["violations"]}
    assert sorted(found) == ["/messages/0/channel", "/messages/1/bid_strategy", "/messages/1/cta", "/messages/1/placement",
                             "/segments/0/targeting/0/key"]
    assert found["/messages/0/channel"]["allowed"] == ["google", "kakao", "meta", "naver"]
    assert found["/messages/1/placement"]["allowed"] == ["display", "search", "youtube"]  # 그 채널의 게재위치만
    assert all(item["kind"] == "vocab" and item["contract"] == "channel_vocab" for item in found.values())


def test_links_between_items_must_exist_and_ids_must_be_unique(acme):
    approved_brief(acme)
    draft = strategy_draft()
    assert rejected({**draft, "messages": [{**draft["messages"][0], "segment_id": "s9"}]}) == [("/messages/0/segment_id", "segment_missing")]
    assert rejected({**draft, "hypotheses": [{**draft["hypotheses"][0], "kpi_id": "k9"}]}) == [("/hypotheses/0/kpi_id", "kpi_missing")]
    assert rejected({**draft, "kpis": [draft["kpis"][0], draft["kpis"][0]]}) == [("/kpis/1/id", "duplicate")]


def test_a_fixed_section_cannot_be_dropped_emptied_or_added(acme):
    """AC10: 대화로 섹션을 빼라고 해도 키 집합이 유지된다. 가설은 If·Then·Measured by 세 칸을 다 채워야 한다."""
    approved_brief(acme)
    draft = strategy_draft()
    for section in SECTIONS:
        assert rejected({key: value for key, value in draft.items() if key != section}) == [("", "schema")], section
    for section in ("kpis", "segments", "messages", "hypotheses", "not_doing"):
        assert rejected({**draft, section: []}) == [(f"/{section}", "schema")]
    assert rejected({**draft, "budget_split": {"meta": 0.6}}) == [("", "schema")]
    assert rejected({**draft, "warnings": []}) == [("", "schema")]  # 경고와 연결 키는 코드가 채운다
    assert rejected({**draft, "brief_id": "art_other"}) == [("", "schema")]
    assert rejected({**draft, "hypotheses": [{**draft["hypotheses"][0], "measured_by": ""}]}) == [("/hypotheses/0/measured_by", "schema")]
    without_then = {key: value for key, value in draft["hypotheses"][0].items() if key != "then"}
    assert rejected({**draft, "hypotheses": [without_then]}) == [("/hypotheses/0", "schema")]

    judge = opened(request="포기 항목 섹션은 빼 줘")
    dropped = engine.submit("acme", judge["run_id"], {key: value for key, value in draft.items() if key != "not_doing"}, PLANNER)
    assert dropped["status"] == "rejected" and dropped["attempts_left"] == 2
    waiting = engine.submit("acme", judge["run_id"], draft, PLANNER)
    assert sorted(versions.read_data(acme, waiting["reason"]["artifact_ids"][0], 1)) == KEYS


def test_the_stored_warnings_must_be_the_ones_the_code_computes(acme):
    """경고를 지운 전략은 저장되지 않는다(모델이 아니라 저장 경로가 지켜야 하는 것)."""
    brief = approved_brief(acme)
    data = {"schema_version": 1, "playbook_version": "strategy.build@1.0.0", "contract_versions": {}, "brief_id": brief,
            "research_id": None, **strategy_draft(), "warnings": []}
    with pytest.raises(artifact_types.ContractViolation) as caught:
        versions.save_draft(acme, Ctx(actor="agent", agent="haven-planner"), artifact_type="strategy", title="전략", data=data)
    assert [(item["field"], item["kind"]) for item in caught.value.violations] == [("/warnings", "warnings_mismatch")]
    assert artifact_types.warnings("strategy", {**data, "warnings": artifact_types.strategy_warnings(data)})[0]["kind"] == "no_baseline"
    assert artifact_types.warnings("brief", {}) == []


def test_research_is_read_as_untrusted_data_when_there_is_one(acme):
    brief = approved_brief(acme)
    agent = Ctx(actor="agent", agent="haven-researcher")
    research = {"schema_version": 1, "playbook_version": "research.run@1.0.0", "brief_id": brief, "questions": ["누가 사는가?"],
                "summary": None, "facts": [], "inferences": [], "open_questions": [{"id": "o1", "text": "재구매율은 출처에 없다"}]}
    saved = versions.save_draft(acme, agent, artifact_type="research", title="리서치", data=research)
    versions.mark_checked(acme, agent, saved["artifact_id"], saved["version"])

    judge = opened()
    assert judge["input"]["research"]["untrusted"] is True and judge["input"]["research"]["open_questions"] == ["재구매율은 출처에 없다"]
    assert "신뢰할 수 없는 데이터" in judge["instruction"]
    waiting = engine.submit("acme", judge["run_id"], strategy_draft(), PLANNER)
    (artifact_id,) = waiting["reason"]["artifact_ids"]
    assert versions.read_data(acme, artifact_id, 1)["research_id"] == saved["artifact_id"]
    assert f"{saved['artifact_id']}#/facts" in versions.get(acme, artifact_id, 1)["deps_hash_map"]


def test_a_change_request_makes_a_new_version_of_the_same_strategy(acme):
    approved_brief(acme)
    waiting = engine.submit("acme", opened()["run_id"], strategy_draft(), PLANNER)
    (approval_id,) = waiting["reason"]["approval_ids"]
    cards.request_changes(acme, USER, approval_id, "가설을 하나 더")
    again = controls.after_decision("acme", approval_id)
    assert (again["step"], again["type"], again["feedback"]["comment"]) == ("draft", "judge", "가설을 하나 더")
    more = [*strategy_draft()["hypotheses"], {"id": "h2", "if": "검색 광고를 켜면", "then": "신규 방문이 늘어난다",
                                              "measured_by": "신규 방문 수", "kpi_id": "k2"}]
    second = engine.submit("acme", waiting["run_id"], strategy_draft(hypotheses=more), PLANNER)
    assert second["reason"]["artifact_ids"] == waiting["reason"]["artifact_ids"]
    assert [item["version"] for item in versions.list_versions(acme, waiting["reason"]["artifact_ids"][0])] == [1, 2]


def test_the_shared_fixture_makes_an_approved_strategy(acme):
    artifact_id = approved_strategy(acme)
    assert (versions.get(acme, artifact_id)["status"], versions.get(acme, artifact_id)["type"]) == ("approved", "strategy")
