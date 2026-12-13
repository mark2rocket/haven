"""샘플 프로젝트(PRD §2.2, flow.md §1): 설치할 때 실제 실행기로 만든 한 벌. 설치 직후의 홈이 flow.md §1 의 끝 상태다."""
from __future__ import annotations

from haven_marketing import sample
from haven_marketing.evidence import claims, store as evidence
from haven_marketing.runner import inbox
from haven_marketing.state import projects, versions
from haven_marketing.state.workspace import Workspace


def test_the_sample_project_is_a_full_set_made_by_the_real_playbooks(home, hermes):
    slug = sample.create()

    assert slug == "sample" and projects.load(slug)["sample"] is True
    workspace = Workspace(slug)
    effective = {item["type"]: item for item in versions.list_versions(workspace) if item["effective"]}
    assert {kind: item["status"] for kind, item in effective.items()} == {
        "brief": "approved", "naming_table": "approved", "utm_table": "approved", "research": "checked",
        "strategy": "approved", "content_plan": "checked"}
    # flow.md §1 의 끝: 내 차례 1장(미디어 플랜), 완료·안 읽음 2건(리서치, 콘텐츠 기획).
    assert [(item["tag"], item["type"]) for item in inbox.items(slug)] == [("approval", "media_plan")]
    assert sorted(item["type"] for item in inbox.unread(slug)) == ["content_plan", "research"]
    # 리서치의 사실은 전부 인용구 대조를 통과했다(강등된 것이 없다).
    research = versions.read_data(workspace, effective["research"]["artifact_id"])
    assert len(research["facts"]) == 3 and [item["id"] for item in research["open_questions"]] == ["o1"]
    cited = {evidence_id for fact in research["facts"] for evidence_id in fact["evidence_ids"]}
    assert set(evidence.levels_of(slug, cited).values()) == {"L2"} and claims.trust(slug)["evidence_ratio"]["rate"] == 1.0
    # 미디어 플랜은 가져온 더미 CSV 의 값(meta)과 추정값(google)을 함께 쓴다: 추정값 경고가 붙어 있다.
    (plan,) = [item for item in versions.list_versions(workspace) if item["type"] == "media_plan"]
    sources = {channel["channel"]: {given["source"] for given in channel["assumptions"].values() if given}
               for channel in versions.read_data(workspace, plan["artifact_id"], plan["version"])["channels"]}
    assert "imported" in sources["meta"] and "llm_guess" in sources["google"]
    assert versions.verify(workspace) == []


def test_the_sample_is_made_once_and_left_alone_after_that(home, hermes):
    assert sample.create() == "sample"
    before = versions.list_versions(Workspace("sample"))

    assert sample.create() is None
    assert versions.list_versions(Workspace("sample")) == before
