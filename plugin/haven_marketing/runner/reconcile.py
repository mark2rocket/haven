"""끊김 판정(부록 C.1·C.4): 끝나지 않은 실행을 칸반·승인 카드와 맞춰 본다. 인박스와 실행을 읽는 쪽이 부른다."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..state import projects
from ..state.transitions import RUN_TRANSITIONS
from ..state.workspace import Workspace
from .controls import cancel
from .records import Board, Caller, list_runs, move_run, run_in, run_reply

# 칸반 카드 없는 실행이 이만큼 움직이지 않으면 끊긴 것으로 본다(부록 C.4).
NO_PROGRESS = timedelta(minutes=10)


def reconcile(board: Board | None = None, *, now: datetime | None = None) -> list[dict]:
    """끝나지 않은 실행을 칸반·승인 카드와 맞춰 본다(부록 C.1·C.4). 바뀐 실행들을 돌려준다.

    - 카드가 사유 없는 `blocked`: 작업자가 종료 도구 없이 끝나기를 반복해 Hermes가 포기했다 → `interrupted`.
    - 카드가 실행 밖에서 닫혔거나 없어졌다 → `interrupted`.
    - 카드 없는 실행이 `running` 에서 오래 움직이지 않는다(돌리던 프로세스가 죽었다) → `interrupted`.
    - 기다리던 승인 카드가 다른 실행의 새 카드로 대체됐다 → `cancelled`.
    """
    now = now or datetime.now(timezone.utc)
    changed = []
    for meta in projects.list_all():
        project = meta["slug"]
        for run in list_runs(project, active_only=True):
            reason = _lost(project, run, board, now)
            if reason is None:
                continue
            system = Caller(actor="system")
            if reason["kind"] == "card_superseded":
                changed.append(cancel(project, run["id"], board, message=reason["message"], caller=system, kind=reason["kind"]))
                continue
            with Workspace(project).write(system.ctx(run)) as tx:
                current = run_in(tx.db, project, run["id"])
                if current["status"] in RUN_TRANSITIONS["interrupted"][0]:
                    move_run(tx, current, "interrupted", step=current["current_step"], reason=reason)
                    changed.append(run_reply(current))
    return changed


def _lost(project: str, run: dict, board: Board | None, now: datetime) -> dict | None:
    if run["status"] == "waiting_human" and (run["reason"] or {}).get("kind") == "approval":
        with Workspace(project).read() as db:
            ids = run["reason"]["approval_ids"]
            marks = ",".join("?" for _ in ids)
            statuses = [row["status"] for row in db.execute(
                f"SELECT status FROM approval WHERE project_id=? AND id IN ({marks})", (project, *ids))]
        if "superseded" in statuses:
            return {"kind": "card_superseded", "message": "기다리던 승인 카드가 새 카드로 대체됐다"}
    if run["status"] == "interrupted":
        return None
    task_id = run["kanban_task_id"]
    if task_id is None:
        idle = now - datetime.fromisoformat(run["updated_at"])
        if run["status"] == "running" and idle > NO_PROGRESS:
            return {"kind": "no_progress", "message": "실행을 돌리던 프로세스가 끝났다. 재개하면 현재 단계부터 잇는다."}
        return None
    if board is None:
        return None
    card = board.card_status(task_id)
    if card is None or card["status"] in ("done", "archived"):
        return {"kind": "card_closed", "message": "칸반 카드가 Haven 실행 밖에서 닫혔다. 재개하면 새 카드로 잇는다."}
    if card["status"] == "blocked" and not card.get("block_kind") and run["status"] in ("queued", "running"):
        return {"kind": "worker_gave_up",
                "message": "작업자가 단계를 진행하지 못하고 끝나기를 반복했다. 재개하면 현재 단계부터 잇는다."}
    return None
