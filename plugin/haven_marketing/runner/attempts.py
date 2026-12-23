"""잠금 밖에서 시작한 처리는 시작할 때 본 실행의 로그 순번으로만 이어 간다."""
from __future__ import annotations

from dataclasses import replace

from ..state.workspace import AttemptMoved, Ctx, Workspace
from .records import Caller, RunError, run_in, run_reply


def context(caller: Caller, run: dict) -> Ctx:
    """단계 내부의 저장·카드 생성도 Workspace.write가 같은 잠금에서 검사하도록 순번을 전달한다."""
    return replace(caller.ctx(run), attempt_seq=run["attempt_seq"])


def current_reply(project: str, run_id: str) -> dict:
    with Workspace(project).read() as db:
        return run_reply(run_in(db, project, run_id))


def require_same(run: dict, expected: dict) -> None:
    if run["attempt_seq"] != expected["attempt_seq"]:
        raise AttemptMoved("실행이 다른 시도로 넘어갔다")


def require_judge(tx, run: dict) -> None:
    # 검사 도중 반려되거나 같은 판단 단계의 첫 시도로 돌아와도 앞선 제출은 거절한다.
    try:
        require_same(run_in(tx.db, tx.project, run["id"]), run)
    except AttemptMoved:
        raise RunError(NOT_JUDGING) from None


NOT_JUDGING = "지금은 결과를 받는 단계가 아니다. haven_next 로 현재 단계를 확인한다."
