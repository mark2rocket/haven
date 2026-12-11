"""인박스(부록 B의 InboxItem, C.1): 사람의 차례인 것들. 저장하지 않고 승인 카드와 실행 상태에서 그때그때 뽑는다."""
from __future__ import annotations

import json

from ..state import projects
from ..state.workspace import Workspace
from .. import playbooks
from . import records


def items(project: str | None = None) -> list[dict]:
    """`approval`: 사람을 기다리는 승인 카드(pending, drifted). `input_needed`: 입력을 기다리거나 끊긴 실행.
    `stalled` 는 정체 감지(M2)가 들어오면 생긴다."""
    found: list[dict] = []
    for meta in projects.list_all():
        slug = meta["slug"]
        if project is not None and slug != project:
            continue
        with Workspace(slug).read() as db:
            cards = db.execute(
                "SELECT p.*, a.type, a.title FROM approval p JOIN artifact a ON a.project_id=p.project_id AND a.id=p.artifact_id"
                " WHERE p.project_id=? AND p.status IN ('pending', 'drifted') ORDER BY p.created_at, p.id", (slug,),
            ).fetchall()
            runs = db.execute(
                "SELECT * FROM run WHERE project_id=? AND status IN ('waiting_human', 'interrupted') ORDER BY updated_at, id",
                (slug,),
            ).fetchall()
        waiting = {}
        for row in runs:
            reason = json.loads(row["reason"]) if row["reason"] else {}
            if reason.get("kind") == "approval":
                waiting.update({approval_id: row["id"] for approval_id in reason["approval_ids"]})
        for card in cards:
            found.append({
                "tag": "approval", "ref": {"kind": "approval", "id": card["id"]}, "origin": card["origin"], "project_id": slug,
                "status": card["status"], "artifact_id": card["artifact_id"], "version": card["version"], "type": card["type"],
                "title": card["title"], "batch_id": card["batch_id"], "run_id": waiting.get(card["id"]), "since": card["created_at"],
            })
        for row in runs:
            run = records.as_run(row)
            reason = run["reason"] or {}
            if reason.get("kind") == "approval":
                continue
            actions = ["resume", "cancel"] if run["status"] == "interrupted" else [
                action for action in ("retry-step", "resume", "skip-step", "cancel") if action != "skip-step" or _skippable(run)]
            found.append({
                "tag": "input_needed", "ref": {"kind": "run", "id": run["id"]}, "origin": run["origin"], "project_id": slug,
                "status": run["status"], "playbook_id": run["playbook_id"], "step": run["current_step"], "reason": reason,
                "title": reason.get("message") or run["status"], "kanban_task_id": run["kanban_task_id"], "actions": actions,
                "since": run["updated_at"],
            })
    return sorted(found, key=lambda item: item["since"])


def _skippable(run: dict) -> bool:
    """건너뛰기는 플레이북이 `skippable` 로 선언한 단계에서만 된다(부록 C.4). gate 는 건너뛸 수 없다."""
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    return step is not None and step.skippable and step.type != "gate"
