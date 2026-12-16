"""답변 형식(부록 H): 설정의 우선순위, 시스템 프롬프트 섹션, 답변 칩의 증거 ID 검사(c3)."""
from __future__ import annotations

import json

import pytest
from conftest import read_log

from haven_marketing import settings
from haven_marketing.hooks import answer_format
from haven_marketing.roster import load_roster
from haven_marketing.runner import threads
from haven_marketing.state import layout, projects
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")
HAVEN = frozenset({"haven-cmo", "haven-researcher"})


def STANDING(profile: str) -> str | None:
    return "active" if profile in HAVEN else None


def test_the_default_format_is_the_appendix_one():
    from appendix import section

    documented = json.loads(section("## H. 답변 형식 설정과 운용 방식").split("```json\n")[1].split("```")[0])
    assert settings.load_global() == documented and settings.response_format() == documented["response_format"]


def test_agent_settings_override_project_settings_which_override_global_ones_key_by_key(acme):
    settings.save_global({"response_format": {**settings.DEFAULT_RESPONSE_FORMAT, "key_summary": False, "custom_instructions": "존댓말"}})
    projects.update("acme", {"settings": {"response_format": {"cite_sources": False, "custom_instructions": "숫자는 표로"}}}, USER)
    settings.save_agent("researcher", {"response_format": {"cite_sources": True}})

    assert settings.response_format() == {**settings.DEFAULT_RESPONSE_FORMAT, "key_summary": False, "custom_instructions": "존댓말"}
    assert settings.response_format(project="acme")["cite_sources"] is False
    merged = settings.response_format("researcher", "acme")
    assert (merged["cite_sources"], merged["key_summary"], merged["custom_instructions"]) == (True, False, "숫자는 표로")
    assert settings.load_agent("cmo") == {"response_format": {}}


@pytest.mark.parametrize("bad", [
    {"response_format": {"conclusion_first": "yes"}}, {"response_format": {"tone": "formal"}}, {"other": 1},
    {"response_format": {"custom_instructions": "가" * 2001}}, {"response_format": {"conclusion_first": True}},
])
def test_settings_of_the_wrong_shape_are_refused(bad):
    with pytest.raises(ValueError):  # 형식이 틀린 요청이다(REST 400)
        settings.save_global(bad)
    assert not layout.settings_file().exists()


def test_the_prompt_section_carries_only_the_rules_that_are_on(acme):
    section = answer_format.make_section(load_roster().id_of)
    text = section({"profile_name": "haven-cmo", "session_id": "s1"})
    assert all(word in text for word in ("결론을 첫 문단에", "[E:<evidence_id>]", "추론(inference)", "핵심 요약", "100자 미만"))

    settings.save_agent("cmo", {"response_format": {"key_summary": False, "cite_sources": False, "custom_instructions": "반말 금지"}})
    text = section({"profile_name": "haven-cmo", "session_id": "s1"})
    assert "핵심 요약" not in text and "[E:" not in text and "결론을 첫 문단에" in text and text.endswith("반말 금지")

    threads.link("acme", "s2", Ctx(actor="user"))  # 화면이 프로젝트 안에서 만든 세션: 프로젝트 설정이 적용된다
    projects.update("acme", {"settings": {"response_format": {"conclusion_first": False, "separate_fact_inference": False}}}, USER)
    assert "결론을 첫 문단에" not in section({"profile_name": "haven-researcher", "session_id": "s2"})
    assert "결론을 첫 문단에" in section({"profile_name": "haven-researcher", "session_id": "other"})

    assert section({"profile_name": "default", "session_id": "s1"}) == ""  # 사용자의 다른 프로필에는 끼어들지 않는다
    assert answer_format.render({key: False for key in settings.DEFAULT_RESPONSE_FORMAT} | {"custom_instructions": ""}) == ""


def _evidence(evidence_id: str) -> None:
    folder = layout.evidence_dir("acme", evidence_id)
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text("{}", encoding="utf-8")


def test_a_chip_pointing_at_missing_evidence_is_logged_as_a_broken_citation_and_the_answer_is_not_blocked(acme):
    _evidence("ev_real")
    threads.link("acme", "chat-1", Ctx(actor="user"))
    check = answer_format.make_citation_check(lambda: "haven-researcher", STANDING)
    answer = "가격이 핵심이다 [E:ev_real]. 경쟁사는 12% 올렸다 [E:ev_made_up] [E:ev_made_up], 출처 [E:../../etc] 참고."

    assert answer_format.broken_citations(answer, "acme") == ["ev_made_up", "../../etc"]
    assert check(session_id="chat-1", assistant_response=answer, user_message="?") is None  # 답변을 막지 않는다

    (line,) = [line for line in read_log() if line["action"] == "citation.broken"]
    assert line["target"] == {"kind": "thread", "id": "chat-1"} and line["result"] == "failed"
    assert line["detail"] == {"evidence_ids": ["ev_made_up", "../../etc"], "agent": "haven-researcher"}

    before = len(read_log())
    check(session_id="chat-1", assistant_response="모두 확인했다 [E:ev_real].")  # 깨진 칩이 없으면 남기지 않는다
    check(session_id="unlinked", assistant_response="[E:ev_made_up]")  # 프로젝트에 이어지지 않은 세션
    answer_format.make_citation_check(lambda: "default", STANDING)(session_id="chat-1", assistant_response="[E:ev_made_up]")
    assert len(read_log()) == before
