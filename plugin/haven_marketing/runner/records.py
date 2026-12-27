"""실행 기록(부록 B의 Run·StepResult·TaskExtra): 읽기와 로그 줄 쓰기. 상태를 옮기는 판단은 engine 이 한다.

실행 상태의 원본은 state_log 의 `run.updated`·`step.updated`·`task.linked` 줄이고, 여기의 읽기는 그 줄에서 만든 인덱스를 본다.
단계의 출력은 `runs/<run_id>/steps/<step_key>.json` 파일이다.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Protocol

from .. import agents, playbooks
from ..contracts.custom_result import SUMMARY
from ..pipeline_definitions import attribution
from ..state import artifacts, layout, projects, reviews
from ..state.atomic import atomic_write
from ..state.transitions import ENDED_RUN, RUN_TRANSITIONS
from ..state.workspace import Ctx, StateError, Tx, Workspace
from .playbook import Playbook, Step


class RunError(StateError):
    """호출자에게 그대로 돌려줄 거부 사유."""


class Board(Protocol):
    """실행기가 칸반에 대해 쓰는 동작. 실제 구현은 hermes_host.KanbanBoard."""

    def create_card(self, *, title: str, body: str, assignee: str, idempotency_key: str) -> str: ...
    def card_status(self, task_id: str) -> dict | None: ...
    def release_card(self, task_id: str) -> bool: ...  # 막힌 카드를 다시 ready 로
    def reclaim_card(self, task_id: str, reason: str) -> bool: ...  # 정체 재시도: 작업자를 끝내고 running 카드를 ready 로
    def close_card(self, task_id: str, summary: str) -> bool: ...  # 작업자 밖에서 카드를 done 으로
    def block_own_card(self, reason: str) -> None: ...  # 작업자 세션 안에서. 안 되면 예외
    def complete_own_card(self, summary: str) -> None: ...  # 작업자 세션 안에서. 안 되면 예외


@dataclass(frozen=True)
class Caller:
    """누가 실행기를 불렀는가."""

    actor: str = "system"  # agent | user | system
    agent: str | None = None  # actor 가 agent 일 때의 프로필 이름
    worker_task: str | None = None  # 칸반 작업자 세션이면 맡은 카드 ID

    def ctx(self, run: dict) -> Ctx:
        return Ctx(actor=self.actor, agent=self.agent, origin=run["origin"], run_id=run["id"])


USER = Caller(actor="user")


# ---- 읽기 ----


def as_run(row: sqlite3.Row) -> dict:
    run = dict(row)
    run["args"] = json.loads(run.pop("args_json"))
    if run["playbook_id"] == "custom.run":
        run.update(artifacts.task_info(run["args"]))
        run["args"] = {"task": run["task_name"]}
    run["request_origin"] = json.loads(run["request_origin"] or "null")
    run["reason"] = json.loads(run["reason"]) if run["reason"] else None
    return run


def as_step(row: sqlite3.Row) -> dict:
    step = {key: row[key] for key in ("step_key", "type", "status", "agent", "input_hash", "output_path", "attempt")}
    step["error"] = json.loads(row["error"]) if row["error"] else None
    return step


def run_in(db: sqlite3.Connection, project: str, run_id: str) -> dict:
    row = db.execute("SELECT * FROM run WHERE project_id=? AND id=?", (project, run_id)).fetchone()
    if row is None:
        raise RunError(f"없는 실행: {run_id}")
    return as_run(row)


def stopped_in(db: sqlite3.Connection, project: str) -> list[dict]:
    return [as_run(row) for row in db.execute(
        "SELECT * FROM run WHERE project_id=? AND status IN ('waiting_human', 'interrupted') ORDER BY updated_at, id", (project,))]


def approval_wait(run: dict) -> dict | None:
    """칸반 카드가 끊겨도 그 실행이 기다리던 승인 카드는 그대로다."""
    reason = run["reason"] or {}
    if run["status"] == "interrupted":
        return reason.get("approval")
    if run["status"] == "waiting_human" and reason.get("kind") == "approval":
        return reason
    return None


def gate_statuses(db: sqlite3.Connection, project: str, gate: dict) -> set[str]:
    ids = gate["approval_ids"]
    marks = ",".join("?" for _ in ids)
    return {row["status"] for row in db.execute(
        f"SELECT status FROM approval WHERE project_id=? AND id IN ({marks})", (project, *ids))}


def waiting_for(db: sqlite3.Connection, project: str, approval_ids: set[str]) -> list[dict]:
    """카드 하나를 여러 실행이 기다릴 수 있다. 결정 전 확인과 결정 후 통지가 같은 대상을 본다."""
    return [run for run in stopped_in(db, project)
            if (gate := approval_wait(run)) and not approval_ids.isdisjoint(gate["approval_ids"])]


def steps_in(db: sqlite3.Connection, project: str, run_id: str) -> dict[str, dict]:
    rows = db.execute("SELECT * FROM step_result WHERE project_id=? AND run_id=?", (project, run_id)).fetchall()
    return {row["step_key"]: as_step(row) for row in rows}


def _step_title(run: dict) -> dict:
    # 내 작업은 화면의 기본 작업 목록에 없으므로 실행과 함께 단계 이름을 준다.
    if run["playbook_id"] != "custom.run":
        return {}
    book = playbooks.find(run["playbook_id"])
    step = book.step(run["current_step"]) if book else None
    return {"step_title": step.title if step else None}


def _public(run: dict) -> dict:
    return {k: v for k, v in run.items() if k not in ("attempt_seq", "pending_review")} | _step_title(run)


def get(project: str, run_id: str) -> dict:
    """실행 하나와 그 단계들(플레이북 순서)."""
    with Workspace(project).read() as db:
        run = run_in(db, project, layout.check_id(run_id, "실행 ID"))
        agents.find(run["agent"])
        recorded = steps_in(db, project, run_id)
        made = reviews.of_run(db, project, run_id)
    playbook = playbooks.find(run["playbook_id"])
    order = [step.key for step in playbook.steps] if playbook else sorted(recorded)
    types = {step.key: step.type for step in playbook.steps} if playbook else {}
    run["steps"] = [
        recorded.get(key) or {"step_key": key, "type": types[key], "status": "pending", "agent": run["agent"], "input_hash": None,
                              "output_path": None, "attempt": 0, "error": None}
        for key in order
    ]
    if playbook and playbook.id == "custom.run":
        for row, step in zip(run["steps"], playbook.steps, strict=True):
            row["title"] = step.title
    # CMO 검수(6단계): 기록만으로 준다. 옛 실행은 recorded=false("검수 기록 없음").
    return {**_public(run), **attribution(run["pipeline_id"]), "review": reviews.summary(made, redo_open=redo_open(run)), "reviews": made}


def review_of_version(project: str, run_id: str | None, artifact_id: str, version: int) -> dict:
    """그 버전에 묶인 검수(승인 카드 상세). 다른 판의 의견은 붙이지 않는다(current 는 그 판을 담은 검수뿐)."""
    with Workspace(project).read() as db:
        made = reviews.of_run(db, project, run_id) if run_id else []
        row = db.execute("SELECT * FROM run WHERE project_id=? AND id=?", (project, run_id)).fetchone() if run_id else None
    return reviews.summary(made, artifact_id, version, redo_open=row is not None and redo_open(as_run(row)))


def redo_open(run: dict) -> bool:
    """CMO 검수의 다시 요청을 지금 받을 수 있는 실행인가: 끝나지 않았고, 돌아갈 판단 단계가 있다(검수 중이면 그 검수 기준)."""
    playbook = playbooks.find(run["playbook_id"])
    if run["status"] in ENDED_RUN or playbook is None:
        return False
    if run["status"] == "reviewing":
        return playbook.redo_judge(run["current_step"]) is not None
    return any(step.type == "judge" for step in playbook.steps)


def list_runs(project: str, *, active_only: bool = False, with_reviews: bool = False) -> list[dict]:
    """with_reviews: 실행마다 CMO 검수 요약(`review`)을 붙인다(작업 보드)."""
    with Workspace(project).read() as db:
        rows = db.execute("SELECT * FROM run WHERE project_id=? ORDER BY started_at DESC, id", (project,)).fetchall()
        made: dict[str, list[dict]] = {}
        if with_reviews:
            for row in db.execute("SELECT * FROM review WHERE project_id=? ORDER BY run_id, round", (project,)):
                made.setdefault(row["run_id"], []).append(reviews.as_dict(row))
    labels = {key: attribution(key) for key in {row["pipeline_id"] for row in rows}}
    runs = [{**as_run(row), **labels[row["pipeline_id"]],
             **({"review": reviews.summary(made.get(row["id"], []), redo_open=redo_open(as_run(row)))} if with_reviews else {})} for row in rows]
    return [run for run in runs if run["status"] not in ENDED_RUN] if active_only else [_public(run) for run in runs]


def stall_in(db: sqlite3.Connection, project: str, run_id: str) -> dict | None:
    """그 실행의 정체 기록(부록 C.1): {kanban_task_id, stalled_since, stall_retry_done}. 없으면 None."""
    row = db.execute(
        "SELECT kanban_task_id, stalled_since, stall_retry_done FROM task_extra WHERE project_id=? AND run_id=?"
        " AND stalled_since IS NOT NULL", (project, run_id)).fetchone()
    return None if row is None else {**dict(row), "stall_retry_done": bool(row["stall_retry_done"])}


def is_stalled(project: str, run: dict) -> bool:
    """정체 재시도까지 실패해 사람을 기다리는 실행인가(인박스의 `stalled`)."""
    if run["status"] != "running":
        return False
    with Workspace(project).read() as db:
        stall = stall_in(db, project, run["id"])
    return stall is not None and stall["stall_retry_done"]


def locate(run_id: str) -> str:
    """실행 ID 로 프로젝트를 찾는다(REST 경로에 프로젝트가 없다)."""
    return projects.owner_of("run", run_id)


def find_by_task(task_id: str) -> tuple[str, dict] | None:
    """칸반 카드에 실린 실행(프로젝트, 실행). 없으면 None."""
    for meta in projects.list_all():
        with Workspace(meta["slug"]).read() as db:
            row = db.execute(
                "SELECT * FROM run WHERE project_id=? AND kanban_task_id=? ORDER BY started_at DESC", (meta["slug"], task_id)
            ).fetchone()
        if row is not None:
            return meta["slug"], as_run(row)
    return None


# ---- 로그 줄 쓰기 ----


def check_revision_target(tx: Tx, playbook: Playbook, args: dict) -> None:
    """artifact_id는 수정 대상이다. 새 산출물의 ID는 저장소만 정한다."""
    if "artifact_id" not in args:
        return
    target = layout.check_id(args["artifact_id"], "수정할 산출물 ID")
    existing = artifacts.artifact_row(tx.db, tx.project, target)
    if not existing or existing["archived"] or existing["type"] not in playbook.produces:
        raise RunError(f"{playbook.id}에서 수정할 수 있는 산출물이 아니다: {target}")


def move_run(tx: Tx, run: dict, cause: str, *, step: str | None, reason: dict | None = None, **extra) -> None:
    sources, to = RUN_TRANSITIONS[cause]
    if run["status"] not in sources:
        raise RunError(f"실행 {run['id']} 은 {run['status']} 상태라 이 동작을 할 수 없다 ({cause})")
    # 작업자를 다시 불러야 하는 전이에 호출 의무를 함께 남긴다. 옛 로그에 없던 호출을 추측하지 않는다.
    if run.get("kanban_task_id") and cause in ("changes_requested", "gate_approved", "retried", "resumed", "skipped"):
        extra["needs_continuation"] = True
    line = tx.emit("run.updated", {"kind": "run", "id": run["id"]},
            detail={"from": run["status"], "to": to, "cause": cause, "current_step": step, "reason": reason, **extra})
    run.update(status=to, current_step=step, reason=reason, attempt_seq=line["seq"])


def resume_interrupted(tx: Tx, run: dict) -> None:
    """재개와 승인 대기 복원을 한 번에 기록해 그 사이에 받은 결정도 같은 게이트에서 처리한다."""
    gate = approval_wait(run)
    move_run(tx, run, "resumed", step=run["current_step"])
    if gate:
        move_run(tx, run, "gate_reached", step=run["current_step"], reason=gate)
        apply_gate_decision(tx, run)


def apply_gate_decision(tx: Tx, run: dict) -> bool:
    """대기 기록과 같은 잠금에서 카드 결정을 읽고, 진행하거나 되돌렸을 때만 True를 돌려준다."""
    if run["status"] != "waiting_human" or (run["reason"] or {}).get("kind") != "approval":
        return False
    ids = run["reason"]["approval_ids"]
    marks = ",".join("?" for _ in ids)
    decided = {row["id"]: row for row in tx.db.execute(
        f"SELECT id, status, comment FROM approval WHERE project_id=? AND id IN ({marks})", (tx.project, *ids))}
    rejected = next((decided[item] for item in ids if decided[item]["status"] == "rejected"), None)
    if rejected is None and not all(decided[item]["status"] == "approved" for item in ids):
        return False
    playbook = playbooks.find(run["playbook_id"])
    if playbook is None or playbook.version != run["playbook_version"]:
        move_run(tx, run, "gate_approved" if rejected is None else "changes_requested", step=run["current_step"])
        move_run(tx, run, "failed", step=run["current_step"], reason={
            "kind": "error", "message": f"플레이북 {run['playbook_id']}@{run['playbook_version']} 의 정의가 없다"})
        return True
    gate = playbook.step(run["current_step"])
    if rejected is not None:
        judge = playbook.judge_before(gate.key)
        comment = {"comment": rejected["comment"], "approval_id": rejected["id"]}
        if judge is None:
            move_run(tx, run, "changes_need_input", step=gate.key, reason={
                **comment, "kind": "changes_requested", "message": f"수정 요청: {rejected['comment']}", "step": gate.key})
        else:
            reset_steps_from(tx, run, playbook, judge.key)
            mark_step(tx, run, judge, "running", attempt=1, error={**comment, "message": "수정 요청"})
            move_run(tx, run, "changes_requested", step=judge.key)
        return True
    path = write_output(tx.project, run["id"], gate.key, None, {"approval_ids": ids})
    mark_step(tx, run, gate, "succeeded", attempt=1, output_path=path)
    move_run(tx, run, "gate_approved", step=playbook.after(gate.key))
    if run["current_step"] is None:
        move_run(tx, run, "completed", step=None)
    return True


def mark_step(tx: Tx, run: dict, step: Step, status: str, *, attempt: int, error: dict | None = None,
          input_hash: str | None = None, output_path: str | None = None) -> None:
    line = tx.emit("step.updated", {"kind": "step", "id": f"{run['id']}/{step.key}"},
            hashes={"input_hash": input_hash} if input_hash else None,
            detail={"type": step.type, "status": status, "agent": run["agent"], "attempt": attempt, "output_path": output_path,
                    "error": error})
    run["attempt_seq"] = line["seq"]


def reset_steps_from(tx: Tx, run: dict, playbook: Playbook, first: str) -> None:
    """그 단계부터 뒤를 `pending` 으로 돌린다. 입력 해시와 출력 경로는 남긴다(입력이 같으면 다시 돌지 않는다)."""
    recorded = steps_in(tx.db, tx.project, run["id"])
    keys = [step.key for step in playbook.steps]
    for step in playbook.steps[keys.index(first):]:
        row = recorded.get(step.key)
        if row is not None and row["status"] != "pending":
            mark_step(tx, run, step, "pending", attempt=0, input_hash=row["input_hash"], output_path=row["output_path"])


def _output_file(project: str, run_id: str, step_key: str):
    return layout.run_dir(project, run_id) / "steps" / f"{step_key}.json"


def write_output(project: str, run_id: str, step_key: str, input_hash: str | None, output: dict) -> str:
    path = _output_file(project, run_id, step_key)
    body = {"run_id": run_id, "step_key": step_key, "input_hash": input_hash, "output": output}
    atomic_write(path, (json.dumps(body, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return str(path.relative_to(layout.workspace_dir(project)))


def read_output(project: str, run_id: str, step_key: str) -> dict | None:
    path = _output_file(project, run_id, step_key)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def link_task(tx: Tx, task_id: str, run_id: str, stage: str | None, artifact_ids: list[str] | None = None,
               approval_id: str | None = None) -> None:
    tx.emit("task.linked", {"kind": "task", "id": task_id},
            detail={"run_id": run_id, "stage": stage, "artifact_ids": artifact_ids or [], "approval_id": approval_id})


def run_reply(run: dict, **more) -> dict:
    if run.get("basic_checks_only") and (run["status"] in ("reviewing", "succeeded")
                                        or (run["reason"] or {}).get("kind") == "approval"):
        more["check_summary"] = SUMMARY
    return {"run_id": run["id"], "project": run["project_id"], "playbook": run["playbook_id"], "status": run["status"],
            "step": run["current_step"], "reason": run["reason"], "kanban_task_id": run["kanban_task_id"],
            **attribution(run["pipeline_id"]), **artifacts.task_fields(run), **_step_title(run), **more}
