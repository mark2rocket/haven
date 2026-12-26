"""인박스(부록 B의 InboxItem, C.1): 사람의 차례인 것들(`items`)과 완료·안 읽음(`unread`, PRD §6.1).
저장하지 않고 승인 카드·실행 상태·버전 상태에서 그때그때 뽑는다."""
from __future__ import annotations

from .. import enums, playbooks, settings
from ..state import artifacts, projects
from ..state.workspace import Workspace
from . import records, review


def items(project: str | None = None) -> list[dict]:
    """`approval`: 사람을 기다리는 승인 카드(pending, drifted). `input_needed`: 입력을 기다리거나 끊긴 실행.
    `stalled`: 정체 재시도까지 실패한 실행(부록 C.1)."""
    found: list[dict] = []
    for meta in projects.list_all():
        slug = meta["slug"]
        if project is not None and slug != project:
            continue
        with Workspace(slug).read() as db:
            # 한 쓰기의 카드는 시각이 같다. 인덱스가 로그 순으로 삽입한 순서를 유지한다.
            cards = db.execute(
                "SELECT p.*, a.type, a.title FROM approval p JOIN artifact a ON a.project_id=p.project_id AND a.id=p.artifact_id"
                " WHERE p.project_id=? AND p.status IN ('pending', 'drifted') ORDER BY p.created_at, p.rowid", (slug,),
            ).fetchall()
            runs = records.stopped_in(db, slug)
            stalled = db.execute(
                "SELECT r.*, t.stalled_since FROM run r JOIN task_extra t ON t.project_id=r.project_id AND t.run_id=r.id"
                " WHERE r.project_id=? AND r.status='running' AND t.stall_retry_done=1 ORDER BY t.stalled_since, r.id", (slug,),
            ).fetchall()
        waiting = {}
        for run in runs:
            if gate := records.approval_wait(run):
                waiting.update({approval_id: run["id"] for approval_id in gate["approval_ids"]})
        for card in cards:
            info = {}
            if card["type"] == "custom_result":
                from ..state import versions
                info = artifacts.task_fields(versions.get(Workspace(slug), card["artifact_id"], card["version"]))
            found.append({
                **info,
                "tag": "approval", "ref": {"kind": "approval", "id": card["id"]}, "origin": card["origin"], "project_id": slug,
                "status": card["status"], "artifact_id": card["artifact_id"], "version": card["version"], "type": card["type"],
                "title": info.get("task_name", card["title"]), "batch_id": card["batch_id"], "run_id": waiting.get(card["id"]), "since": card["created_at"],
            })
        for run in runs:
            reason = run["reason"] or {}
            if reason.get("kind") == "approval":
                continue
            actions = ["resume", "cancel"] if run["status"] == "interrupted" else [
                action for action in ("retry-step", "resume", "skip-step", "cancel") if action != "skip-step" or _skippable(run)]
            if reason.get("cancel_only"):
                actions = ["cancel"]
            found.append({
                **artifacts.task_fields(run), "tag": "input_needed", "ref": {"kind": "run", "id": run["id"]}, "origin": run["origin"], "project_id": slug,
                "status": run["status"], "playbook_id": run["playbook_id"], "step": run["current_step"], "reason": reason,
                "title": reason.get("message") or run["status"], "kanban_task_id": run["kanban_task_id"], "actions": actions,
                "since": run["updated_at"],
            })
        for row in stalled:
            run = records.as_run(row)
            found.append({
                **artifacts.task_fields(run), "tag": "stalled", "ref": {"kind": "run", "id": run["id"]}, "origin": run["origin"], "project_id": slug,
                "status": run["status"], "playbook_id": run["playbook_id"], "step": run["current_step"], "reason": None,
                "title": f"{run['current_step']} 단계가 응답이 없다. 한 번 다시 시켰지만 그대로다.",
                "kanban_task_id": run["kanban_task_id"],
                "actions": ["retry-step", *(["skip-step"] if _skippable(run) else []), "cancel"], "since": row["stalled_since"],
                "stall": {"step_type": _step_type(run), "threshold_seconds": _threshold(run)},
            })
    return sorted(found, key=lambda item: item["since"])


def unread(project: str | None = None) -> list[dict]:
    """완료·안 읽음: 승인이 필요 없는 유형의 `checked` 버전 가운데 아직 열어 보지 않은 것(오래된 것부터).
    보관한 산출물은 뺀다. 내 차례가 아니므로 알림을 보내지 않는다."""
    types = enums.values("non_gate_artifact_type")
    found: list[dict] = []
    for meta in projects.list_all():
        slug = meta["slug"]
        if project is not None and slug != project:
            continue
        with Workspace(slug).read() as db:
            rows = db.execute(
                "SELECT v.artifact_id, v.version, v.run_id, v.created_at, a.type, a.title FROM artifact_version v"
                " JOIN artifact a ON a.project_id=v.project_id AND a.id=v.artifact_id"
                " WHERE v.project_id=? AND v.status='checked' AND v.read_at IS NULL AND a.archived=0"
                f" AND a.type IN ({','.join('?' * len(types))})"
                # CMO 검수(부록 C.6): 검수 중인 실행의 결과는 아직 사람에게 올라오지 않았다.
                " AND NOT EXISTS (SELECT 1 FROM run r WHERE r.project_id=v.project_id AND r.id=v.run_id AND r.status='reviewing')"
                " ORDER BY v.created_at, v.artifact_id, v.version",
                (slug, *types),
            ).fetchall()
            back = review.not_gone_up(db, slug, {row["run_id"] for row in rows if row["run_id"]})
        found.extend({"project_id": slug, "artifact_id": row["artifact_id"], "version": row["version"], "type": row["type"],
                      "title": row["title"], "run_id": row["run_id"], "since": row["created_at"]}
                     for row in rows if (row["artifact_id"], row["version"]) not in back)
    return sorted(found, key=lambda item: item["since"])


def _skippable(run: dict) -> bool:
    """건너뛰기는 플레이북이 `skippable` 로 선언한 단계에서만 된다(부록 C.4). gate 는 건너뛸 수 없다."""
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    return step is not None and step.skippable and step.type != "gate"


def _step_type(run: dict) -> str | None:
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    return step.type if step else None


def _threshold(run: dict) -> int | None:
    return settings.stall_seconds().get(_step_type(run))
