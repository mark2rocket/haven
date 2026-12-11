"""M0 실행 결합 PoC용 가짜 플레이북.

Hermes 칸반 작업자가 Haven 도구만으로 단계를 밟는지 확인하는 용도다(docs/m0-findings.md).
실제 플레이북(부록 C.5)과 실행기는 M1에서 들어오고, 그때 이 파일은 지운다.
"""
from __future__ import annotations

_DRAFT_SCHEMA = {
    "type": "object",
    "required": ["title"],
    "additionalProperties": False,
    "properties": {"title": {"type": "string", "minLength": 1}},
}


def _judge(key: str) -> dict:
    return {
        "key": key,
        "type": "judge",
        "instruction": "캠페인 이름 초안 하나를 title 에 적어 haven_submit 으로 낸다.",
        "schema": _DRAFT_SCHEMA,
    }


PLAYBOOKS = {
    # 단계 2개: judge 하나, 게이트 하나.
    "poc.two_step": {
        "id": "poc.two_step",
        "version": 1,
        "agent": "producer",
        "steps": [_judge("draft"), {"key": "confirm", "type": "gate"}],
    },
    # 같은 카드가 게이트에서 두 번 멈추는 경우(수정 요청 뒤 다시 승인 대기)를 재현한다.
    "poc.two_gates": {
        "id": "poc.two_gates",
        "version": 1,
        "agent": "producer",
        "steps": [
            _judge("draft"),
            {"key": "confirm", "type": "gate"},
            _judge("revise"),
            {"key": "confirm_again", "type": "gate"},
        ],
    },
}
