"""상태 전이 표(부록 C.2·C.3). 쓰는 쪽(machine.py)과 인덱스 리듀서(index.py)가 같은 표를 본다.

표는 부록의 표와 같아야 한다(tests/test_state_tables.py 가 부록을 읽어 대조한다).
리듀서도 이 표를 검사하므로 `Tx.emit` 으로 줄을 직접 내도 표 밖 전이는 일어나지 않는다.
"""
from __future__ import annotations

# 원인 키 → (출발 상태들, 도착 상태). 부록 C.2.
VERSION_TRANSITIONS: dict[str, tuple[frozenset[str], str]] = {
    "checks_passed": (frozenset({"draft"}), "checked"),
    "card_created": (frozenset({"checked"}), "in_review"),
    "approved": (frozenset({"in_review"}), "approved"),
    "changes_requested": (frozenset({"in_review"}), "checked"),
    "card_drifted": (frozenset({"in_review"}), "checked"),
    "card_superseded": (frozenset({"in_review"}), "checked"),
    "approved_as_is": (frozenset({"checked"}), "approved"),
    "new_effective": (frozenset({"draft", "checked", "approved"}), "superseded"),
}
# 사건 키 → (출발 상태들, 도착 상태). 부록 C.3.
APPROVAL_TRANSITIONS: dict[str, tuple[frozenset[str], str]] = {
    "approve": (frozenset({"pending"}), "approved"),
    "request_changes": (frozenset({"pending"}), "rejected"),
    "new_card": (frozenset({"pending", "drifted"}), "superseded"),
    "basis_changed": (frozenset({"pending"}), "drifted"),
    "approve_as_is": (frozenset({"drifted"}), "approved"),
}
OPEN_CARD = ("pending", "drifted")  # 사람을 기다리는 카드. 산출물마다 많아야 한 장이다.
# 사람(actor=user)만 일으키는 전이. 에이전트·시스템이 낸 줄은 리듀서가 거부한다(부록 C.3).
HUMAN_CAUSES = frozenset({"approved", "changes_requested", "approved_as_is"})
HUMAN_EVENTS = frozenset({"approve", "request_changes", "approve_as_is"})

# 실행(부록 C.4): 원인 키 → (출발 상태들, 도착 상태). 출발의 None 은 "아직 없음"(생성)이다.
RUN_TRANSITIONS: dict[str, tuple[frozenset[str | None], str]] = {
    "created": (frozenset({None}), "queued"),
    "started": (frozenset({"queued"}), "running"),
    "step_changed": (frozenset({"running"}), "running"),
    "gate_reached": (frozenset({"running"}), "waiting_human"),
    "input_needed": (frozenset({"running"}), "waiting_human"),
    "gate_approved": (frozenset({"waiting_human"}), "running"),
    "changes_requested": (frozenset({"waiting_human"}), "running"),
    "changes_need_input": (frozenset({"waiting_human"}), "waiting_human"),
    "retried": (frozenset({"waiting_human", "running"}), "running"),  # running 에서는 정체된 실행의 재시도뿐이다(C.1)
    "skipped": (frozenset({"waiting_human", "running"}), "running"),
    "interrupted": (frozenset({"queued", "running", "waiting_human"}), "interrupted"),
    "resumed": (frozenset({"interrupted"}), "running"),
    "review_opened": (frozenset({"running"}), "reviewing"),  # 앱 검사를 통과한 결과를 CMO 검수에 걸었다
    "review_forwarded": (frozenset({"reviewing"}), "running"),  # 그대로 올림·다시 요청 거절·의견 없음: 게이트나 완료로 간다
    "review_returned": (frozenset({"reviewing"}), "running"),  # 다시 요청: 가까운 앞 judge 로 돌아간다
    "completed": (frozenset({"running"}), "succeeded"),
    "failed": (frozenset({"queued", "running"}), "failed"),
    "cancelled": (frozenset({"queued", "running", "reviewing", "waiting_human", "interrupted"}), "cancelled"),
}
ENDED_RUN = frozenset({"succeeded", "failed", "cancelled"})
# 자동 재시도 예산(부록 C.4): 단계 유형 → 실패 뒤 실행기가 스스로 다시 시키는 횟수.
RETRY_BUDGET = {"judge": 2, "call": 1, "code": 0}


def judge_retries(playbook_id: str) -> int:
    return 3 if playbook_id == "custom.run" else RETRY_BUDGET["judge"]


# CMO 검수(6단계). 다시 요청은 실행 하나에 이만큼만 엔진이 받는다(사람의 수정 요청·재시도로 되살아나지 않는다).
REVIEW_REDO_LIMIT = 1
# 검수 의견 글의 상한(자). 빈 글도 받지 않는다.
REVIEW_COMMENT_LIMIT = 2000
# 검수가 끝나지 않은 채 이만큼 지나면 의견 없이 위로 올린다(초). settings.json 의 review_seconds 가 덮어쓴다.
REVIEW_SECONDS = 600
# 그 값의 하한·상한(초). 0·음수로 검수를 사실상 끄는 길은 없다(검수는 항상 켠다). 범위 밖이거나 정수가 아니면 기본값을 쓴다.
REVIEW_SECONDS_MIN = 60
REVIEW_SECONDS_MAX = 86_400
# 정체 임계치(부록 C.1): 단계 유형 → 기척 없이 지나도 되는 초. settings.json 의 stall_seconds 가 덮어쓴다.
STALL_SECONDS = {"code": 120, "call": 300, "judge": 600}
