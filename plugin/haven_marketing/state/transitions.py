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
