"""Hermes 칸반 어댑터: 카드 변경이 받아들여졌는지 결과로 확인한다."""
from __future__ import annotations

import json
import os

import pytest

from haven_marketing import hermes_host

NUDGE_SWITCH = "HERMES_KANBAN_STOP_NUDGE"


@pytest.fixture(autouse=True)
def clean_switch(monkeypatch):
    monkeypatch.delenv(NUDGE_SWITCH, raising=False)


def _board(result):
    calls = []

    def dispatch_tool(name, args):
        calls.append((name, args))
        return result

    return hermes_host.KanbanBoard(dispatch_tool=dispatch_tool), calls


def test_blocking_sends_the_needs_input_kind_and_then_quiets_the_stop_nudge():
    board, calls = _board(json.dumps({"ok": True, "task_id": "t_1"}))
    board.block_own_card("사람의 확인을 기다린다")
    assert calls == [("kanban_block", {"reason": "사람의 확인을 기다린다", "kind": "needs_input"})]
    assert os.environ[NUDGE_SWITCH] == "0"


def test_completing_sends_the_summary():
    board, calls = _board(json.dumps({"ok": True}))
    board.complete_own_card("Haven 실행 완료")
    assert calls == [("kanban_complete", {"summary": "Haven 실행 완료"})]


@pytest.mark.parametrize(
    "result, reason",
    [
        (json.dumps({"error": "task t_1 is not running"}), "task t_1 is not running"),
        ("not json", "읽을 수 없는 결과"),
        (json.dumps(["unexpected"]), "읽을 수 없는 결과"),
        (json.dumps({"task_id": "t_1"}), "성공 표시가 없는 결과"),
    ],
)
def test_a_refused_change_raises_and_leaves_the_stop_nudge_on(result, reason):
    """카드가 안 바뀌었는데 재촉까지 끄면 작업자가 아무 표시 없이 끝난다."""
    board, _calls = _board(result)
    with pytest.raises(hermes_host.KanbanError, match=reason):
        board.block_own_card("사람의 확인을 기다린다")
    assert NUDGE_SWITCH not in os.environ


def test_outside_a_worker_session_there_is_no_card_to_change():
    with pytest.raises(hermes_host.KanbanError, match="작업자 세션 밖"):
        hermes_host.KanbanBoard().complete_own_card("x")
