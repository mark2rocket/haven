"""플레이북 실행기(부록 C.4). 실행 상태의 원본은 state_log 의 `run.updated`·`step.updated` 줄이다.

- 단계 4종: code·call 은 여기서 돌고, judge 는 에이전트가 `haven_submit` 으로 내며, gate 는 승인 카드를 만들고 멈춘다.
- 재시도의 주인은 실행기 하나다(transitions.RETRY_BUDGET). 에이전트는 재시도를 정하지 않는다.
- 칸반 카드가 있는 실행은 그 카드의 작업자가 `haven_next` 로 몬다. 카드가 없는 실행은 부른 프로세스 안에서 돈다.
- 어디서 끊겨도 현재 단계는 인덱스에서 나온다. 끝난 단계는 입력 해시가 같으면 다시 돌지 않는다.

단계 함수는 실행기의 쓰기 밖에서 돈다(단계가 버전 저장 같은 자기 쓰기를 한다). 실행기의 쓰기는 짧은 묶음이다.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

import jsonschema

from .. import playbooks
from ..approvals import cards
from ..contracts import artifact_types, store
from ..state import hashing, layout, projects
from ..state.atomic import atomic_write
from ..state.transitions import ENDED_RUN, RETRY_BUDGET, RUN_TRANSITIONS
from ..state.workspace import Ctx, StateError, Tx, Workspace, new_id
from .playbook import Playbook, Step, StepContext, StepFailed, Transient

# 사람의 입력을 기다리는 사유(승인 대기가 아닌 것). 재시도·건너뛰기·인자 고쳐 재개가 되는 상태다.
INPUT_REASONS = frozenset({"check_failed", "budget_exhausted", "call_failed", "changes_requested", "error"})
# 칸반 카드 없는 실행이 이만큼 움직이지 않으면 끊긴 것으로 본다(부록 C.4).
NO_PROGRESS = timedelta(minutes=10)


class RunError(StateError):
    """호출자에게 그대로 돌려줄 거부 사유."""


class Board(Protocol):
    """실행기가 칸반에 대해 쓰는 동작. 실제 구현은 hermes_host.KanbanBoard."""

    def create_card(self, *, title: str, body: str, assignee: str, idempotency_key: str) -> str: ...
    def card_status(self, task_id: str) -> dict | None: ...
    def release_card(self, task_id: str) -> bool: ...  # 막힌 카드를 다시 ready 로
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


def _as_run(row: sqlite3.Row) -> dict:
    run = dict(row)
    run["args"] = json.loads(run.pop("args_json"))
    run["reason"] = json.loads(run["reason"]) if run["reason"] else None
    return run


def _as_step(row: sqlite3.Row) -> dict:
    step = {key: row[key] for key in ("step_key", "type", "status", "agent", "input_hash", "output_path", "attempt")}
    step["error"] = json.loads(row["error"]) if row["error"] else None
    return step


def _run_in(db: sqlite3.Connection, project: str, run_id: str) -> dict:
    row = db.execute("SELECT * FROM run WHERE project_id=? AND id=?", (project, run_id)).fetchone()
    if row is None:
        raise RunError(f"없는 실행: {run_id}")
    return _as_run(row)


def _steps_in(db: sqlite3.Connection, project: str, run_id: str) -> dict[str, dict]:
    rows = db.execute("SELECT * FROM step_result WHERE project_id=? AND run_id=?", (project, run_id)).fetchall()
    return {row["step_key"]: _as_step(row) for row in rows}


def get(project: str, run_id: str) -> dict:
    """실행 하나와 그 단계들(플레이북 순서)."""
    with Workspace(project).read() as db:
        run = _run_in(db, project, layout.check_id(run_id, "실행 ID"))
        recorded = _steps_in(db, project, run_id)
    playbook = playbooks.find(run["playbook_id"])
    order = [step.key for step in playbook.steps] if playbook else sorted(recorded)
    types = {step.key: step.type for step in playbook.steps} if playbook else {}
    run["steps"] = [
        recorded.get(key) or {"step_key": key, "type": types[key], "status": "pending", "agent": None, "input_hash": None,
                              "output_path": None, "attempt": 0, "error": None}
        for key in order
    ]
    return run


def list_runs(project: str, *, active_only: bool = False) -> list[dict]:
    with Workspace(project).read() as db:
        rows = db.execute("SELECT * FROM run WHERE project_id=? ORDER BY started_at DESC, id", (project,)).fetchall()
    runs = [_as_run(row) for row in rows]
    return [run for run in runs if run["status"] not in ENDED_RUN] if active_only else runs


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
            return meta["slug"], _as_run(row)
    return None


# ---- 쓰기 도우미 ----


def _move(tx: Tx, run: dict, cause: str, *, step: str | None, reason: dict | None = None, **extra) -> None:
    sources, to = RUN_TRANSITIONS[cause]
    if run["status"] not in sources:
        raise RunError(f"실행 {run['id']} 은 {run['status']} 상태라 이 동작을 할 수 없다 ({cause})")
    tx.emit("run.updated", {"kind": "run", "id": run["id"]},
            detail={"from": run["status"], "to": to, "cause": cause, "current_step": step, "reason": reason, **extra})
    run.update(status=to, current_step=step, reason=reason)


def _mark(tx: Tx, run: dict, step: Step, status: str, *, attempt: int, error: dict | None = None,
          input_hash: str | None = None, output_path: str | None = None, agent: str | None = None) -> None:
    tx.emit("step.updated", {"kind": "step", "id": f"{run['id']}/{step.key}"},
            hashes={"input_hash": input_hash} if input_hash else None,
            detail={"type": step.type, "status": status, "agent": agent, "attempt": attempt, "output_path": output_path,
                    "error": error})


def _reset_from(tx: Tx, run: dict, playbook: Playbook, first: str) -> None:
    """그 단계부터 뒤를 `pending` 으로 돌린다. 입력 해시와 출력 경로는 남긴다(입력이 같으면 다시 돌지 않는다)."""
    recorded = _steps_in(tx.db, tx.project, run["id"])
    keys = [step.key for step in playbook.steps]
    for step in playbook.steps[keys.index(first):]:
        row = recorded.get(step.key)
        if row is not None and row["status"] != "pending":
            _mark(tx, run, step, "pending", attempt=0, input_hash=row["input_hash"], output_path=row["output_path"])


def _output_file(project: str, run_id: str, step_key: str):
    return layout.run_dir(project, run_id) / "steps" / f"{step_key}.json"


def _write_output(project: str, run_id: str, step_key: str, input_hash: str | None, output: dict) -> str:
    path = _output_file(project, run_id, step_key)
    body = {"run_id": run_id, "step_key": step_key, "input_hash": input_hash, "output": output}
    atomic_write(path, (json.dumps(body, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return str(path.relative_to(layout.workspace_dir(project)))


def _read_output(project: str, run_id: str, step_key: str) -> dict | None:
    path = _output_file(project, run_id, step_key)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _context(project: str, run: dict, playbook: Playbook, upto: str, caller: Caller, recorded: dict[str, dict]) -> StepContext:
    """그 단계가 받는 입력: 인자와 앞 단계들의 출력."""
    outputs: dict[str, dict | None] = {}
    for step in playbook.steps:
        if step.key == upto:
            break
        saved = _read_output(project, run["id"], step.key) if recorded.get(step.key, {}).get("status") == "succeeded" else None
        outputs[step.key] = saved["output"] if saved else None
    feedback = recorded.get(upto, {}).get("error")
    earlier = _read_output(project, run["id"], upto)
    return StepContext(project=project, run_id=run["id"], args=run["args"], origin=run["origin"], ctx=caller.ctx(run),
                       outputs=outputs, feedback=feedback, previous=earlier["output"] if earlier else None)


def _input_hash(playbook: Playbook, step: Step, context: StepContext) -> str:
    material = {
        "playbook": f"{playbook.id}@{playbook.version}", "step": step.key, "args": context.args, "outputs": context.outputs,
        "contracts": context.contracts.versions(), "reads": step.reads(context) if step.reads else None,
    }
    return hashing.sha256_hex(json.dumps(material, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8"))


def _problem(error: Exception) -> tuple[str, list[dict]]:
    if isinstance(error, artifact_types.ContractViolation):
        return "계약 검사를 통과하지 못했다", error.violations
    if isinstance(error, StepFailed):
        return str(error), error.violations
    if isinstance(error, store.ContractError):
        return "; ".join(error.problems), []
    return str(error), []


# ---- 시작 ----


def unmet_requirements(project: str, playbook: Playbook) -> list[str]:
    """선행 조건(부록 C.5) 가운데 채워지지 않은 것의 사유."""
    problems = []
    with Workspace(project).read() as db:
        for requirement in playbook.requires:
            rows = db.execute(
                "SELECT a.id, v.status FROM artifact a JOIN artifact_version v ON v.project_id=a.project_id"
                " AND v.artifact_id=a.id AND v.version=a.effective_version WHERE a.project_id=? AND a.type=? AND a.archived=0",
                (project, requirement.type),
            ).fetchall()
            if requirement.optional:
                continue
            if not rows:
                problems.append(f"{requirement.type} 산출물의 유효 버전이 없다")
            elif requirement.state == "approved" and not any(row["status"] == "approved" for row in rows):
                problems.append(f"승인된 {requirement.type} 이 없다")
    return problems


def _card_body(run_id: str, playbook: Playbook) -> str:
    return (
        f"Haven 실행 {run_id} ({playbook.title}) 의 작업 카드다.\n"
        "1. `haven_next` 를 불러 현재 단계의 지시를 받는다.\n"
        "2. 지시가 judge 단계면 지시대로 결과를 만들어 `haven_submit` 으로 낸다. 반려되면 위반 내용을 고쳐 다시 낸다.\n"
        "3. 응답의 status 가 running 이 아니면(waiting_human, succeeded 등) 더 부르지 말고 한 줄로 알린 뒤 끝낸다.\n"
        "카드 상태는 Haven이 바꾼다. kanban_complete / kanban_block 을 직접 부르지 않는다."
    )


def start(playbook_id: str, project: str, args: dict | None, caller: Caller, *, origin: str = "user",
          board: Board | None = None, assignee: str | None = None) -> dict:
    """실행을 만든다. 칸반 카드를 쓰는 실행은 `queued` 로 돌려주고(작업자가 몬다), 아니면 이 프로세스에서 돌린다.

    칸반 카드는 사람이 시킨 실행(`origin=user`)과 judge 단계가 있는 플레이북에 만든다.
    judge 단계가 없는 무인 실행(루틴)은 카드 없이 여기서 돈다: 모델을 부르지 않는다."""
    playbook = playbooks.find(playbook_id)
    if playbook is None:
        raise RunError(f"없는 플레이북: {playbook_id}. 쓸 수 있는 것: {', '.join(playbooks.ids())}")
    args = args or {}
    problems = [f"{'/'.join(str(part) for part in error.absolute_path) or '인자'}: {error.message}"
                for error in jsonschema.Draft202012Validator(playbook.args_schema).iter_errors(args)]
    if problems:
        raise RunError(f"{playbook_id} 의 인자가 맞지 않는다: {'; '.join(problems)}")
    projects.load(project)
    unmet = unmet_requirements(project, playbook)
    if unmet:
        raise RunError(f"{playbook_id} 를 시작할 수 없다: {'; '.join(unmet)}")
    run_id = new_id("run")
    run = {"id": run_id, "origin": origin, "status": None}
    with Workspace(project).write(caller.ctx(run)) as tx:
        _move(tx, run, "created", step=playbook.steps[0].key, playbook_id=playbook.id, playbook_version=playbook.version,
              args=args, agent=playbook.agent)
    uses_card = board is not None and (origin == "user" or any(step.type == "judge" for step in playbook.steps))
    if not uses_card:
        return drive(project, run_id, caller, None)
    try:
        task_id = board.create_card(title=f"[Haven] {playbook.title} · {run_id}", body=_card_body(run_id, playbook),
                                    assignee=assignee or playbook.agent, idempotency_key=run_id)
    except Exception as error:
        with Workspace(project).write(caller.ctx(run)) as tx:
            _move(tx, _run_in(tx.db, project, run_id), "failed", step=playbook.steps[0].key,
                  reason={"kind": "error", "message": f"칸반 카드를 만들지 못했다: {error}"})
        raise RunError(f"칸반 카드를 만들지 못했다: {error}") from error
    with Workspace(project).write(caller.ctx(run)) as tx:
        _link_task(tx, task_id, run_id, playbook.steps[0].key)
    return _reply(get(project, run_id))


def _link_task(tx: Tx, task_id: str, run_id: str, stage: str | None, artifact_ids: list[str] | None = None,
               approval_id: str | None = None) -> None:
    tx.emit("task.linked", {"kind": "task", "id": task_id},
            detail={"run_id": run_id, "stage": stage, "artifact_ids": artifact_ids or [], "approval_id": approval_id})


def _reply(run: dict, **more) -> dict:
    return {"run_id": run["id"], "project": run["project_id"], "playbook": run["playbook_id"], "status": run["status"],
            "step": run["current_step"], "reason": run["reason"], "kanban_task_id": run["kanban_task_id"], **more}


# ---- 몰기 ----


def next_step(project: str, run_id: str, caller: Caller, board: Board | None = None) -> dict:
    """담당 에이전트의 `haven_next`: 현재 단계의 지시를 받는다. code·call 단계는 이 안에서 돈다."""
    return drive(project, run_id, caller, board)


def drive(project: str, run_id: str, caller: Caller, board: Board | None = None) -> dict:
    """현재 단계부터, 에이전트나 사람이 필요한 곳 또는 끝까지 돌린다. 호출자에게 줄 응답을 돌려준다."""
    workspace = Workspace(project)
    while True:
        with workspace.read() as db:
            run = _run_in(db, project, run_id)
            recorded = _steps_in(db, project, run_id)
        playbook = playbooks.find(run["playbook_id"])
        if run["status"] in ("queued", "interrupted"):
            with workspace.write(caller.ctx(run)) as tx:
                run = _run_in(tx.db, project, run_id)
                if run["status"] in ("queued", "interrupted"):
                    _move(tx, run, "started" if run["status"] == "queued" else "resumed", step=run["current_step"])
            continue
        if run["status"] != "running":
            _settle_card(run, caller, board)
            return _reply(run)
        if playbook is None or playbook.version != run["playbook_version"]:
            _fail(project, run, caller, f"플레이북 {run['playbook_id']}@{run['playbook_version']} 의 정의가 없다")
            continue
        step = playbook.step(run["current_step"])
        if step is None:  # 마지막 단계까지 끝났다
            with workspace.write(caller.ctx(run)) as tx:
                run = _run_in(tx.db, project, run_id)
                if run["status"] == "running" and run["current_step"] is None:
                    _move(tx, run, "completed", step=None)
            continue
        context = _context(project, run, playbook, step.key, caller, recorded)
        if step.type == "judge":
            return _open_judge(project, run, playbook, step, context, caller, recorded.get(step.key))
        if step.type == "gate":
            _open_gate(project, run, playbook, step, context, caller)
        else:
            _run_step(project, run, playbook, step, context, caller, recorded.get(step.key))


def _settle_card(run: dict, caller: Caller, board: Board | None) -> None:
    """멈춘 실행의 카드를 그 상태에 맞춘다(부록 C.1). 작업자는 제 카드를, 밖에서는 끝난 실행의 카드만 닫는다."""
    task_id = run["kanban_task_id"]
    if board is None or task_id is None:
        return
    reason = run["reason"] or {}
    summary = {"succeeded": "Haven 실행 완료", "cancelled": f"Haven 실행 취소: {reason.get('message') or '사용자가 취소'}"}
    if caller.worker_task == task_id:
        if run["status"] in summary:
            board.complete_own_card(summary[run["status"]])
        else:
            board.block_own_card(f"Haven: {reason.get('message') or run['status']}")
    elif run["status"] in summary:
        board.close_card(task_id, summary[run["status"]])


def _fail(project: str, run: dict, caller: Caller, message: str) -> None:
    with Workspace(project).write(caller.ctx(run)) as tx:
        run = _run_in(tx.db, project, run["id"])
        if run["status"] == "running":
            _move(tx, run, "failed", step=run["current_step"], reason={"kind": "error", "message": message})


def _advance(tx: Tx, run: dict, playbook: Playbook, done: str) -> None:
    _move(tx, run, "step_changed", step=playbook.after(done))


def _run_step(project: str, run: dict, playbook: Playbook, step: Step, context: StepContext, caller: Caller,
              row: dict | None) -> None:
    """code·call 단계 하나를 돌린다. 입력 해시가 같은 끝난 결과가 있으면 다시 돌지 않는다."""
    workspace = Workspace(project)
    try:
        input_hash = _input_hash(playbook, step, context)
    except (StateError, store.ContractError, artifact_types.ContractViolation, StepFailed) as error:
        return _step_failed(project, run, playbook, step, caller, error, attempt=(row or {}).get("attempt", 0) + 1)
    saved = _read_output(project, run["id"], step.key)
    if row and row["input_hash"] == input_hash and saved and saved["input_hash"] == input_hash:
        with workspace.write(caller.ctx(run)) as tx:
            run = _run_in(tx.db, project, run["id"])
            _mark(tx, run, step, "succeeded", attempt=max(row["attempt"], 1), input_hash=input_hash,
                  output_path=row["output_path"], agent=caller.agent)
            _advance(tx, run, playbook, step.key)
        return None
    attempt = 0
    while True:
        attempt += 1
        with workspace.write(caller.ctx(run)) as tx:
            _mark(tx, _run_in(tx.db, project, run["id"]), step, "running", attempt=attempt, input_hash=input_hash,
                  agent=caller.agent)
        try:
            output = step.run(context)
        except Transient as error:
            if step.type == "call" and attempt <= RETRY_BUDGET["call"]:
                continue
            return _needs_input(project, run, step, caller, "call_failed", str(error), [], attempt, input_hash)
        except (StateError, store.ContractError, artifact_types.ContractViolation, StepFailed) as error:
            return _step_failed(project, run, playbook, step, caller, error, attempt=attempt, input_hash=input_hash)
        except Exception as error:  # 단계 코드의 오류: 스스로 다시 하지 않고 사람에게 넘긴다(고친 뒤 재시도하거나 취소한다)
            return _needs_input(project, run, step, caller, "error", f"{step.key} 단계가 오류로 끝났다: {type(error).__name__}: {error}",
                                [], attempt, input_hash)
        path = _write_output(project, run["id"], step.key, input_hash, output)
        with workspace.write(caller.ctx(run)) as tx:
            current = _run_in(tx.db, project, run["id"])
            _mark(tx, current, step, "succeeded", attempt=attempt, input_hash=input_hash, output_path=path, agent=caller.agent)
            _advance(tx, current, playbook, step.key)
        return None


def _needs_input(project: str, run: dict, step: Step, caller: Caller, kind: str, message: str, violations: list[dict],
                 attempt: int, input_hash: str | None = None) -> None:
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run["id"])
        error = {"message": message, "violations": violations}
        _mark(tx, current, step, "failed", attempt=attempt, input_hash=input_hash, agent=caller.agent, error=error)
        tx.emit("check.failed", {"kind": "step", "id": f"{run['id']}/{step.key}"}, result="failed", detail=error)
        _move(tx, current, "input_needed", step=step.key,
              reason={"kind": kind, "step": step.key, "message": message, "violations": violations})


def _step_failed(project: str, run: dict, playbook: Playbook, step: Step, caller: Caller, error: Exception, *,
                 attempt: int, input_hash: str | None = None) -> None:
    """code 단계의 결정론적 실패: 입력을 만든 judge 의 예산으로 돌려보낸다. judge 가 없거나 예산이 없으면 사람에게 간다."""
    message, violations = _problem(error)
    judge = playbook.judge_before(step.key)
    with Workspace(project).read() as db:
        judged = _steps_in(db, project, run["id"]).get(judge.key) if judge else None
    if judge is None or judged is None or judged["attempt"] > RETRY_BUDGET["judge"]:
        kind = "check_failed" if judge is None else "budget_exhausted"
        return _needs_input(project, run, step, caller, kind, message, violations, attempt, input_hash)
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run["id"])
        failure = {"message": message, "violations": violations, "step": step.key}
        _mark(tx, current, step, "failed", attempt=attempt, input_hash=input_hash, agent=caller.agent, error=failure)
        tx.emit("check.failed", {"kind": "step", "id": f"{run['id']}/{step.key}"}, result="failed", detail=failure)
        _mark(tx, current, judge, "running", attempt=judged["attempt"] + 1, agent=caller.agent, error=failure)
        _move(tx, current, "step_changed", step=judge.key)
    return None


# ---- judge ----


def _prompt(step: Step) -> str:
    return (playbooks.PROMPTS / step.prompt).read_text(encoding="utf-8") if step.prompt else ""


def _open_judge(project: str, run: dict, playbook: Playbook, step: Step, context: StepContext, caller: Caller,
                row: dict | None) -> dict:
    """judge 단계의 지시를 돌려준다. 결과는 에이전트가 `submit` 으로 낸다."""
    if row is None or row["status"] != "running":
        with Workspace(project).write(caller.ctx(run)) as tx:
            _mark(tx, _run_in(tx.db, project, run["id"]), step, "running", attempt=1, agent=playbook.agent)
        row = {"attempt": 1, "error": None}
    return _reply(
        run, type="judge", title=step.title, instruction=_prompt(step), input=step.inputs(context) if step.inputs else {},
        schema=step.schema(context) if step.schema else {"type": "object"}, attempt=row["attempt"],
        attempts_left=RETRY_BUDGET["judge"] + 2 - row["attempt"], feedback=row["error"],
        how="지시와 입력으로 schema 에 맞는 결과를 만들어 haven_submit 의 result 로 낸다. feedback 이 있으면 그것부터 고친다.",
    )


def submit(project: str, run_id: str, result: object, caller: Caller, board: Board | None = None) -> dict:
    """현재 judge 단계의 결과를 받는다. 검사에 실패하면 위반 내용을 돌려주고, 예산이 다하면 사람에게 넘긴다."""
    workspace = Workspace(project)
    with workspace.read() as db:
        run = _run_in(db, project, run_id)
        recorded = _steps_in(db, project, run_id)
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    row = recorded.get(step.key) if step else None
    if run["status"] != "running" or step is None or step.type != "judge" or row is None or row["status"] != "running":
        raise RunError("지금은 결과를 받는 단계가 아니다. haven_next 로 현재 단계를 확인한다.")
    context = _context(project, run, playbook, step.key, caller, recorded)
    violations = _judge_violations(step, context, result)
    if not violations:
        path = _write_output(project, run_id, step.key, None, result)
        with workspace.write(caller.ctx(run)) as tx:
            current = _run_in(tx.db, project, run_id)
            _mark(tx, current, step, "succeeded", attempt=row["attempt"], output_path=path, agent=caller.agent)
            _advance(tx, current, playbook, step.key)
        return drive(project, run_id, caller, board)
    if row["attempt"] > RETRY_BUDGET["judge"]:
        _needs_input(project, run, step, caller, "budget_exhausted", "검사를 통과하지 못했고 자동 재시도를 다 썼다",
                     violations, row["attempt"])
        return drive(project, run_id, caller, board)
    failure = {"message": "검사를 통과하지 못했다", "violations": violations}
    with workspace.write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run_id)
        tx.emit("check.failed", {"kind": "step", "id": f"{run_id}/{step.key}"}, result="failed", detail=failure)
        _mark(tx, current, step, "running", attempt=row["attempt"] + 1, agent=caller.agent, error=failure)
    return _reply(run, status="rejected", violations=violations, attempts_left=RETRY_BUDGET["judge"] + 1 - row["attempt"],
                  how="violations 를 고쳐 haven_submit 으로 다시 낸다.")


def _judge_violations(step: Step, context: StepContext, result: object) -> list[dict]:
    schema = step.schema(context) if step.schema else {"type": "object"}
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    violations = [
        {"field": "".join(f"/{part}" for part in error.absolute_path), "kind": "schema", "message": error.message}
        for error in sorted(validator.iter_errors(result), key=lambda error: list(map(str, error.absolute_path)))
    ]
    if violations or step.check is None:
        return violations
    return step.check(context, result)


# ---- gate ----


def _open_gate(project: str, run: dict, playbook: Playbook, step: Step, context: StepContext, caller: Caller) -> None:
    """승인 카드를 만들고 멈춘다. 이미 전부 승인된 버전이면 지나간다."""
    workspace = Workspace(project)
    wanted = [tuple(item) for item in step.cards(context)]
    waiting: list[tuple[str, int, str | None]] = []  # (산출물, 버전, 이미 있는 대기 카드)
    with workspace.read() as db:
        for artifact_id, version in wanted:
            key = (project, artifact_id, version)
            status = db.execute(
                "SELECT status FROM artifact_version WHERE project_id=? AND artifact_id=? AND version=?", key).fetchone()
            if status is not None and status["status"] == "approved":
                continue
            card = db.execute(
                "SELECT id FROM approval WHERE project_id=? AND artifact_id=? AND version=? AND status='pending'", key
            ).fetchone()
            waiting.append((artifact_id, version, card["id"] if card else None))
    # 카드 만들기는 코어의 쓰기다. 여기서 끊겨도 다음에 같은 카드를 다시 찾아 쓴다.
    approval_ids = [card_id or cards.create(workspace, caller.ctx(run), artifact_id, version)["id"]
                    for artifact_id, version, card_id in waiting]
    with workspace.write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run["id"])
        if not waiting:
            path = _write_output(project, run["id"], step.key, None, {"approval_ids": []})
            _mark(tx, current, step, "succeeded", attempt=1, output_path=path, agent=caller.agent)
            _advance(tx, current, playbook, step.key)
            return
        _mark(tx, current, step, "running", attempt=1, agent=caller.agent)
        artifact_ids = [artifact_id for artifact_id, _, _ in waiting]
        _move(tx, current, "gate_reached", step=step.key, reason={
            "kind": "approval", "step": step.key, "approval_ids": approval_ids, "artifact_ids": artifact_ids,
            "message": "승인을 기다린다",
        })
        if current["kanban_task_id"]:
            _link_task(tx, current["kanban_task_id"], run["id"], step.key, artifact_ids, approval_ids[0])


def after_decision(project: str, approval_id: str, board: Board | None = None, caller: Caller = USER) -> dict | None:
    """승인 카드의 결정 뒤에 부른다. 그 카드를 기다리던 실행을 잇거나 되돌린다. 기다리던 실행이 없으면 None."""
    workspace = Workspace(project)
    with workspace.read() as db:
        waiting = [_as_run(row) for row in db.execute(
            "SELECT * FROM run WHERE project_id=? AND status='waiting_human'", (project,))]
        run = next((item for item in waiting if (item["reason"] or {}).get("kind") == "approval"
                    and approval_id in item["reason"]["approval_ids"]), None)
        if run is None:
            return None
        ids = run["reason"]["approval_ids"]
        marks = ",".join("?" for _ in ids)
        decided = {row["id"]: row for row in db.execute(
            f"SELECT id, status, comment FROM approval WHERE project_id=? AND id IN ({marks})", (project, *ids))}
    playbook = playbooks.find(run["playbook_id"])
    gate = playbook.step(run["current_step"])
    rejected = next((decided[item] for item in ids if decided[item]["status"] == "rejected"), None)
    if rejected is not None:
        judge = playbook.judge_before(gate.key)
        comment = {"message": "수정 요청", "comment": rejected["comment"], "approval_id": rejected["id"]}
        with workspace.write(caller.ctx(run)) as tx:
            current = _run_in(tx.db, project, run["id"])
            if judge is None:
                _move(tx, current, "changes_need_input", step=gate.key, reason={
                    "kind": "changes_requested", "step": gate.key, "comment": rejected["comment"],
                    "approval_id": rejected["id"], "message": f"수정 요청: {rejected['comment']}",
                })
                return _reply(current)
            _reset_from(tx, current, playbook, judge.key)
            _mark(tx, current, judge, "running", attempt=1, agent=playbook.agent, error=comment)
            _move(tx, current, "changes_requested", step=judge.key)
        return _kick(project, run["id"], caller, board)
    if not all(decided[item]["status"] == "approved" for item in ids):
        return _reply(run)
    with workspace.write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run["id"])
        path = _write_output(project, run["id"], gate.key, None, {"approval_ids": ids})
        _mark(tx, current, gate, "succeeded", attempt=1, output_path=path)
        _move(tx, current, "gate_approved", step=playbook.after(gate.key))
        if current["current_step"] is None:
            _move(tx, current, "completed", step=None)
    if current["status"] == "succeeded":
        _settle_card(current, caller, board)
        return _reply(current)
    return _kick(project, run["id"], caller, board)


def _kick(project: str, run_id: str, caller: Caller, board: Board | None) -> dict:
    """밖에서 `running` 으로 돌린 실행을 다시 움직인다: 카드가 있으면 카드를 풀어 작업자를 부르고, 없으면 여기서 돈다."""
    run = get(project, run_id)
    task_id = run["kanban_task_id"]
    if board is None or task_id is None:
        return drive(project, run_id, caller, None)
    if board.release_card(task_id):
        return _reply(run)
    status = (board.card_status(task_id) or {}).get("status")
    if status in ("todo", "ready", "running"):
        return _reply(run)
    # 카드가 닫혔거나 없어졌다: 같은 실행에 새 카드를 건다.
    playbook = playbooks.find(run["playbook_id"])
    new_task = board.create_card(title=f"[Haven] {playbook.title} · {run_id}", body=_card_body(run_id, playbook),
                                 assignee=playbook.agent, idempotency_key=f"{run_id}-{new_id('card')}")
    with Workspace(project).write(caller.ctx(run)) as tx:
        _link_task(tx, new_task, run_id, run["current_step"])
    return _reply(get(project, run_id))


# ---- 사람이 누르는 것: 재개, 재시도, 건너뛰기, 취소 ----


def _waiting_for_input(run: dict) -> bool:
    return run["status"] == "waiting_human" and (run["reason"] or {}).get("kind") in INPUT_REASONS


def resume(project: str, run_id: str, board: Board | None = None, *, args: dict | None = None, caller: Caller = USER) -> dict:
    """끊긴 실행을 잇는다. 입력을 기다리는 실행은 인자를 고쳐 처음부터 다시 돌릴 수 있다(끝난 단계는 입력이 같으면 다시 돌지 않는다)."""
    run = get(project, run_id)
    if run["status"] == "interrupted":
        with Workspace(project).write(caller.ctx(run)) as tx:
            current = _run_in(tx.db, project, run_id)
            _move(tx, current, "resumed", step=current["current_step"])
        return _kick(project, run_id, caller, board)
    if not _waiting_for_input(run):
        raise RunError(f"재개할 수 있는 상태가 아니다: {run['status']}")
    if args is None:
        return retry_step(project, run_id, board, caller=caller)
    playbook = _playbook_of(run)
    problems = [error.message for error in jsonschema.Draft202012Validator(playbook.args_schema).iter_errors(args)]
    if problems:
        raise RunError(f"인자가 맞지 않는다: {'; '.join(problems)}")
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run_id)
        _reset_from(tx, current, playbook, playbook.steps[0].key)
        _move(tx, current, "retried", step=playbook.steps[0].key, args=args)
    return _kick(project, run_id, caller, board)


def _playbook_of(run: dict) -> Playbook:
    playbook = playbooks.find(run["playbook_id"])
    if playbook is None:
        raise RunError(f"플레이북 {run['playbook_id']} 의 정의가 없다")
    return playbook


def retry_step(project: str, run_id: str, board: Board | None = None, *, caller: Caller = USER) -> dict:
    """멈춘 단계를 새 예산으로 다시 돌린다. 승인을 기다리는 실행에서는 처음부터 다시 만든다(drifted 카드의 "다시 만들기")."""
    run = get(project, run_id)
    if run["status"] != "waiting_human":
        raise RunError(f"재시도할 수 있는 상태가 아니다: {run['status']}")
    playbook = _playbook_of(run)
    kind = (run["reason"] or {}).get("kind")
    first = playbook.steps[0].key if kind in ("approval", "changes_requested") else run["current_step"]
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run_id)
        step = playbook.step(first)
        row = _steps_in(tx.db, project, run_id).get(first)
        _reset_from(tx, current, playbook, first)
        if step.type == "judge":  # 새 예산으로 다시 연다. 지난 위반 내용은 그대로 전한다
            _mark(tx, current, step, "running", attempt=1, agent=playbook.agent, error=(row or {}).get("error"))
        _move(tx, current, "retried", step=first)
    return _kick(project, run_id, caller, board)


def skip_step(project: str, run_id: str, board: Board | None = None, *, caller: Caller = USER) -> dict:
    """멈춘 단계를 건너뛴다. 플레이북이 `skippable` 로 선언한 단계만 된다. gate 는 건너뛸 수 없다."""
    run = get(project, run_id)
    playbook = _playbook_of(run)
    step = playbook.step(run["current_step"])
    if not _waiting_for_input(run) or step is None:
        raise RunError(f"건너뛸 수 있는 상태가 아니다: {run['status']}")
    if not step.skippable or step.type == "gate":
        raise RunError(f"{step.key} 단계는 건너뛸 수 없다")
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run_id)
        _mark(tx, current, step, "skipped", attempt=_steps_in(tx.db, project, run_id).get(step.key, {}).get("attempt", 0))
        _move(tx, current, "skipped", step=playbook.after(step.key))
    return _kick(project, run_id, caller, board)


def cancel(project: str, run_id: str, board: Board | None = None, *, message: str | None = None, caller: Caller = USER,
           kind: str = "user") -> dict:
    run = get(project, run_id)
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _run_in(tx.db, project, run_id)
        _move(tx, current, "cancelled", step=current["current_step"],
              reason={"kind": kind, "message": message or "사용자가 취소"})
    _settle_card(current, caller, board)
    return _reply(current)


# ---- 칸반과 맞춰 보기 ----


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
                current = _run_in(tx.db, project, run["id"])
                if current["status"] in RUN_TRANSITIONS["interrupted"][0]:
                    _move(tx, current, "interrupted", step=current["current_step"], reason=reason)
                    changed.append(_reply(current))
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
