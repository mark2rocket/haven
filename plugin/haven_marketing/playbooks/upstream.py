"""플레이북이 따르는 상위 산출물 고르기(부록 C.5): 인자가 가리킨 것, 없으면 하나뿐인 것."""
from __future__ import annotations

from ..runner.playbook import StepContext, StepFailed
from ..state import versions

LABELS = {"brief": "브리프", "research": "리서치", "strategy": "전략", "media_plan": "미디어 플랜", "incrementality": "증분 분석",
          "content_plan": "콘텐츠 기획", "copy": "카피", "creative_brief": "소재 브리프"}


def effective(context: StepContext, artifact_type: str, *, approved: bool) -> list[dict]:
    """그 유형의 유효 버전들(보관한 것은 뺀다). `approved` 면 승인된 것만. 만든 순서다."""
    found = [item for item in versions.list_versions(context.workspace)
             if item["type"] == artifact_type and item["effective"] and not item["archived"]
             and (item["status"] == "approved" or not approved)]
    return sorted(found, key=lambda item: (item["created_at"], item["artifact_id"]))


def pick(context: StepContext, artifact_type: str, arg: str, *, approved: bool) -> dict:
    """이 실행이 따르는 상위 산출물의 유효 버전. 여럿이면 인자로 하나를 고르게 한다."""
    label = LABELS[artifact_type] + (" (승인된 것)" if approved else "")
    found = effective(context, artifact_type, approved=approved)
    wanted = context.args.get(arg)
    if wanted:
        chosen = next((item for item in found if item["artifact_id"] == wanted), None)
        if chosen is None:
            raise StepFailed(f"{label} 의 유효 버전이 아니다: {wanted}")
        return chosen
    if len(found) != 1:
        raise StepFailed(f"{label} 이 {len(found)}개다. 인자 {arg} 로 하나를 고른다: {', '.join(item['artifact_id'] for item in found)}")
    return found[0]


def basis(item: dict) -> dict:
    """입력 해시에 넣을 것: 어느 산출물의 어느 버전, 어떤 내용이었나."""
    return {"artifact_id": item["artifact_id"], "version": item["version"], "content_hash": item["content_hash"]}
