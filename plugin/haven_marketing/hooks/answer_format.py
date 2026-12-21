"""답변 형식 시스템 프롬프트 섹션과 답변 칩 검사(PRD §4.3, 부록 H).

섹션은 세션이 시작될 때 한 번 만들어져 고정된다. 설정을 바꾸면 새 세션부터 적용된다.
칩 검사는 답변을 막지 않는다. 없는 증거 ID 를 가리키는 칩을 로그에 `citation.broken` 으로 남길 뿐이다.
"""
from __future__ import annotations

import logging
import re
from typing import Callable, Mapping

from .. import settings
from ..runner import threads
from ..state import layout
from ..state.workspace import Ctx, Workspace

log = logging.getLogger("haven_marketing")
SECTION_ID = "haven_response_format"
CHIP = re.compile(r"\[E:([^\]\s]+)\]")
_RULES = {
    "conclusion_first": "결론을 첫 문단에 먼저 쓴다. 배경과 과정은 그 뒤에 둔다.",
    "cite_sources": (
        "출처를 밝힌다. 증거에서 온 문장 끝에 `[E:<evidence_id>]` 칩을 단다. 증거 ID 는 haven_read 나 단계 입력이 준 것만 쓴다. "
        "ID 를 지어내지 않는다. 출처가 없으면 없다고 쓴다."
    ),
    "separate_fact_inference": (
        "확인된 사실(fact), 추론(inference), 미확인(open)을 나눠 적는다. 추론을 사실처럼 쓰지 않는다."
    ),
    "key_summary": "끝에 '핵심 요약'을 세 줄 이내로 붙인다.",
}


def render(response_format: Mapping) -> str:
    """답변 형식 설정을 시스템 프롬프트 섹션의 글로. 켜진 규칙이 하나도 없고 사용자 지시도 없으면 빈 글이다."""
    rules = [text for key, text in _RULES.items() if response_format.get(key)]
    custom = str(response_format.get("custom_instructions") or "").strip()
    if not rules and not custom:
        return ""
    lines = ["## Haven 답변 형식", "사용자에게 하는 답변에 적용한다. 100자 미만의 확인·진행 응답과 도구에 내는 결과(JSON)에는 적용하지 않는다.", ""]
    lines += [f"- {rule}" for rule in rules]
    if custom:
        lines += ["", "사용자가 정한 지시:", custom]
    return "\n".join(lines)


def make_section(agent_of: Callable[[str], str | None]) -> Callable[[Mapping], str]:
    """Hermes가 새 세션마다 부르는 섹션 함수. Haven 프로필이 아니면 빈 글을 준다.
    agent_of(프로필 이름): 그 프로필의 에이전트 ID. 세션마다 묻는다(나중에 더한 에이전트도 같은 형식을 받는다)."""

    def section(context: Mapping) -> str:
        try:
            agent = agent_of(str(context.get("profile_name") or ""))
        except Exception:  # 로스터를 읽지 못해도 세션은 떠야 한다
            log.exception("로스터를 읽지 못했다")
            return render(settings.DEFAULT_RESPONSE_FORMAT)
        if agent is None:
            return ""
        rule = ""
        if agent == "cmo":
            rule = ("채팅에서 haven_start로 위임하기 전에 사용자 원문과 위임 지시를 대조한다. "
                    "사용자 글이 「이름」 파이프라인을 지목하면 그 이름을 haven_start의 pipeline에 넘긴다. "
                    "recommended_order는 권장 순서다. 다음 작업을 자동으로 시작하지 않는다. "
                    "대상·범위·예산·기간을 좁히거나 바꾸려면 실행을 시작하지 말고 대화에서 먼저 묻고 답을 기다린다.\n")
        try:
            project = threads.project_of(context.get("session_id"))
            return rule + render(settings.response_format(agent, project))
        except Exception:  # 설정을 읽지 못해도 세션은 떠야 한다
            log.exception("답변 형식 섹션을 만들지 못했다")
            return rule + render(settings.DEFAULT_RESPONSE_FORMAT)

    return section


def broken_citations(text: str, project: str) -> list[str]:
    """답변의 `[E:<id>]` 칩 가운데 그 프로젝트의 증거 저장소에 없는 ID(나온 순서, 중복 없이)."""
    broken = []
    for evidence_id in dict.fromkeys(CHIP.findall(text or "")):
        try:
            exists = (layout.evidence_dir(project, layout.check_id(evidence_id, "증거 ID")) / "meta.json").is_file()
        except ValueError:
            exists = False
        if not exists:
            broken.append(evidence_id)
    return broken


def make_citation_check(active_profile: Callable[[], str], standing: Callable[[str], str | None]) -> Callable[..., None]:
    """`post_llm_call` 훅: 답변의 칩을 검사하고 깨진 출처를 그 세션이 이어진 프로젝트의 로그에 남긴다."""

    def on_post_llm_call(session_id: str | None = None, assistant_response: str | None = None, **_context) -> None:
        try:
            if not assistant_response or not CHIP.search(assistant_response):
                return
            profile = active_profile()
            project = threads.project_of(session_id) if standing(profile) is not None else None
            if project is None:
                return
            broken = broken_citations(assistant_response, project)
            if broken:
                with Workspace(project).write(Ctx(actor="agent", agent=profile)) as tx:
                    tx.emit("citation.broken", {"kind": "thread", "id": session_id}, result="failed",
                            detail={"evidence_ids": broken, "agent": profile})
        except Exception:  # 검사는 답변을 막지 않는다
            log.exception("답변 칩 검사 실패")

    return on_post_llm_call
