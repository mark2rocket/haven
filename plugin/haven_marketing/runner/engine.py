"""플레이북 실행기(부록 C.4). 실행 상태의 원본은 state_log 의 `run.updated`·`step.updated` 줄이다.

- 단계 4종: code·call 은 여기서 돌고, judge 는 에이전트가 `haven_submit` 으로 내며, gate 는 승인 카드를 만들고 멈춘다.
- 재시도의 주인은 실행기 하나다(transitions.RETRY_BUDGET). 에이전트는 재시도를 정하지 않는다.
- 칸반 카드가 있는 실행은 그 카드의 작업자가 `haven_next` 로 몬다. 카드가 없는 실행은 부른 프로세스 안에서 돈다.
- 어디서 끊겨도 현재 단계는 인덱스에서 나온다. 끝난 단계는 입력 해시가 같으면 다시 돌지 않는다.

단계 함수는 실행기의 쓰기 밖에서 돈다(단계가 버전 저장 같은 자기 쓰기를 한다). 실행기의 쓰기는 짧은 묶음이다.
"""
from __future__ import annotations

import json

import jsonschema

from .. import playbooks
from ..approvals import cards
from ..contracts import artifact_types, store
from ..state import hashing, projects
from ..state.transitions import RETRY_BUDGET
from ..state.workspace import StateError, Tx, Workspace, new_id
from .playbook import Playbook, Step, StepContext, StepFailed, Transient
from .records import (  # 읽기와 호출자 형은 실행기의 표면으로 그대로 내보낸다
    USER, Board, Caller, RunError, as_run, find_by_task, get, link_task, list_runs, locate, mark_step, move_run, read_output,
    reset_steps_from, run_in, run_reply, steps_in, write_output,
)

__all__ = ["USER", "Board", "Caller", "RunError", "find_by_task", "get", "list_runs", "locate"]  # records 에서 온 공개 이름

# 사람의 입력을 기다리는 사유(승인 대기가 아닌 것). 재시도·건너뛰기·인자 고쳐 재개가 되는 상태다.
INPUT_REASONS = frozenset({"check_failed", "budget_exhausted", "call_failed", "changes_requested", "error"})


def _context(project: str, run: dict, playbook: Playbook, upto: str, caller: Caller, recorded: dict[str, dict]) -> StepContext:
    """그 단계가 받는 입력: 인자와 앞 단계들의 출력."""
    outputs: dict[str, dict | None] = {}
    for step in playbook.steps:
        if step.key == upto:
            break
        saved = read_output(project, run["id"], step.key) if recorded.get(step.key, {}).get("status") == "succeeded" else None
        outputs[step.key] = saved["output"] if saved else None
    feedback = recorded.get(upto, {}).get("error")
    earlier = read_output(project, run["id"], upto)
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
        move_run(tx, run, "created", step=playbook.steps[0].key, playbook_id=playbook.id, playbook_version=playbook.version,
              args=args, agent=playbook.agent)
    uses_card = board is not None and (origin == "user" or any(step.type == "judge" for step in playbook.steps))
    if not uses_card:
        return drive(project, run_id, caller, None)
    try:
        task_id = board.create_card(title=f"[Haven] {playbook.title} · {run_id}", body=_card_body(run_id, playbook),
                                    assignee=assignee or playbook.agent, idempotency_key=run_id)
    except Exception as error:
        with Workspace(project).write(caller.ctx(run)) as tx:
            move_run(tx, run_in(tx.db, project, run_id), "failed", step=playbook.steps[0].key,
                  reason={"kind": "error", "message": f"칸반 카드를 만들지 못했다: {error}"})
        raise RunError(f"칸반 카드를 만들지 못했다: {error}") from error
    with Workspace(project).write(caller.ctx(run)) as tx:
        link_task(tx, task_id, run_id, playbook.steps[0].key)
    return run_reply(get(project, run_id))


# ---- 몰기 ----


def next_step(project: str, run_id: str, caller: Caller, board: Board | None = None) -> dict:
    """담당 에이전트의 `haven_next`: 현재 단계의 지시를 받는다. code·call 단계는 이 안에서 돈다."""
    return drive(project, run_id, caller, board)


def drive(project: str, run_id: str, caller: Caller, board: Board | None = None) -> dict:
    """현재 단계부터, 에이전트나 사람이 필요한 곳 또는 끝까지 돌린다. 호출자에게 줄 응답을 돌려준다."""
    workspace = Workspace(project)
    while True:
        with workspace.read() as db:
            run = run_in(db, project, run_id)
            recorded = steps_in(db, project, run_id)
        playbook = playbooks.find(run["playbook_id"])
        if run["status"] in ("queued", "interrupted"):
            with workspace.write(caller.ctx(run)) as tx:
                run = run_in(tx.db, project, run_id)
                if run["status"] in ("queued", "interrupted"):
                    move_run(tx, run, "started" if run["status"] == "queued" else "resumed", step=run["current_step"])
            continue
        if run["status"] != "running":
            _settle_card(run, caller, board)
            return run_reply(run)
        if playbook is None or playbook.version != run["playbook_version"]:
            _fail(project, run, caller, f"플레이북 {run['playbook_id']}@{run['playbook_version']} 의 정의가 없다")
            continue
        step = playbook.step(run["current_step"])
        if step is None:  # 마지막 단계까지 끝났다
            with workspace.write(caller.ctx(run)) as tx:
                run = run_in(tx.db, project, run_id)
                if run["status"] == "running" and run["current_step"] is None:
                    move_run(tx, run, "completed", step=None)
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
        run = run_in(tx.db, project, run["id"])
        if run["status"] == "running":
            move_run(tx, run, "failed", step=run["current_step"], reason={"kind": "error", "message": message})


def _advance(tx: Tx, run: dict, playbook: Playbook, done: str) -> None:
    move_run(tx, run, "step_changed", step=playbook.after(done))


def _run_step(project: str, run: dict, playbook: Playbook, step: Step, context: StepContext, caller: Caller,
              row: dict | None) -> None:
    """code·call 단계 하나를 돌린다. 입력 해시가 같은 끝난 결과가 있으면 다시 돌지 않는다."""
    workspace = Workspace(project)
    try:
        input_hash = _input_hash(playbook, step, context)
    except (StateError, store.ContractError, artifact_types.ContractViolation, StepFailed) as error:
        return _step_failed(project, run, playbook, step, caller, error, attempt=(row or {}).get("attempt", 0) + 1)
    saved = read_output(project, run["id"], step.key)
    if row and row["input_hash"] == input_hash and saved and saved["input_hash"] == input_hash:
        with workspace.write(caller.ctx(run)) as tx:
            run = run_in(tx.db, project, run["id"])
            mark_step(tx, run, step, "succeeded", attempt=max(row["attempt"], 1), input_hash=input_hash,
                  output_path=row["output_path"], agent=caller.agent)
            _advance(tx, run, playbook, step.key)
        return None
    attempt = 0
    while True:
        attempt += 1
        with workspace.write(caller.ctx(run)) as tx:
            mark_step(tx, run_in(tx.db, project, run["id"]), step, "running", attempt=attempt, input_hash=input_hash,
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
        path = write_output(project, run["id"], step.key, input_hash, output)
        with workspace.write(caller.ctx(run)) as tx:
            current = run_in(tx.db, project, run["id"])
            mark_step(tx, current, step, "succeeded", attempt=attempt, input_hash=input_hash, output_path=path, agent=caller.agent)
            _advance(tx, current, playbook, step.key)
        return None


def _needs_input(project: str, run: dict, step: Step, caller: Caller, kind: str, message: str, violations: list[dict],
                 attempt: int, input_hash: str | None = None) -> None:
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run["id"])
        error = {"message": message, "violations": violations}
        mark_step(tx, current, step, "failed", attempt=attempt, input_hash=input_hash, agent=caller.agent, error=error)
        tx.emit("check.failed", {"kind": "step", "id": f"{run['id']}/{step.key}"}, result="failed", detail=error)
        move_run(tx, current, "input_needed", step=step.key,
              reason={"kind": kind, "step": step.key, "message": message, "violations": violations})


def _step_failed(project: str, run: dict, playbook: Playbook, step: Step, caller: Caller, error: Exception, *,
                 attempt: int, input_hash: str | None = None) -> None:
    """code 단계의 결정론적 실패: 입력을 만든 judge 의 예산으로 돌려보낸다. judge 가 없거나 예산이 없으면 사람에게 간다."""
    message, violations = _problem(error)
    judge = playbook.judge_before(step.key)
    with Workspace(project).read() as db:
        judged = steps_in(db, project, run["id"]).get(judge.key) if judge else None
    if judge is None or judged is None or judged["attempt"] > RETRY_BUDGET["judge"]:
        kind = "check_failed" if judge is None else "budget_exhausted"
        return _needs_input(project, run, step, caller, kind, message, violations, attempt, input_hash)
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run["id"])
        failure = {"message": message, "violations": violations, "step": step.key}
        mark_step(tx, current, step, "failed", attempt=attempt, input_hash=input_hash, agent=caller.agent, error=failure)
        tx.emit("check.failed", {"kind": "step", "id": f"{run['id']}/{step.key}"}, result="failed", detail=failure)
        mark_step(tx, current, judge, "running", attempt=judged["attempt"] + 1, agent=caller.agent, error=failure)
        move_run(tx, current, "step_changed", step=judge.key)
    return None


# ---- judge ----


def _prompt(step: Step) -> str:
    return (playbooks.PROMPTS / step.prompt).read_text(encoding="utf-8") if step.prompt else ""


def _open_judge(project: str, run: dict, playbook: Playbook, step: Step, context: StepContext, caller: Caller,
                row: dict | None) -> dict:
    """judge 단계의 지시를 돌려준다. 결과는 에이전트가 `submit` 으로 낸다."""
    if row is None or row["status"] != "running":
        with Workspace(project).write(caller.ctx(run)) as tx:
            mark_step(tx, run_in(tx.db, project, run["id"]), step, "running", attempt=1, agent=playbook.agent)
        row = {"attempt": 1, "error": None}
    return run_reply(
        run, type="judge", title=step.title, instruction=_prompt(step), input=step.inputs(context) if step.inputs else {},
        schema=step.schema(context) if step.schema else {"type": "object"}, attempt=row["attempt"],
        attempts_left=RETRY_BUDGET["judge"] + 2 - row["attempt"], feedback=row["error"],
        how="지시와 입력으로 schema 에 맞는 결과를 만들어 haven_submit 의 result 로 낸다. feedback 이 있으면 그것부터 고친다.",
    )


def submit(project: str, run_id: str, result: object, caller: Caller, board: Board | None = None) -> dict:
    """현재 judge 단계의 결과를 받는다. 검사에 실패하면 위반 내용을 돌려주고, 예산이 다하면 사람에게 넘긴다."""
    workspace = Workspace(project)
    with workspace.read() as db:
        run = run_in(db, project, run_id)
        recorded = steps_in(db, project, run_id)
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    row = recorded.get(step.key) if step else None
    if run["status"] != "running" or step is None or step.type != "judge" or row is None or row["status"] != "running":
        raise RunError("지금은 결과를 받는 단계가 아니다. haven_next 로 현재 단계를 확인한다.")
    context = _context(project, run, playbook, step.key, caller, recorded)
    violations = _judge_violations(step, context, result)
    if not violations:
        path = write_output(project, run_id, step.key, None, result)
        with workspace.write(caller.ctx(run)) as tx:
            current = run_in(tx.db, project, run_id)
            mark_step(tx, current, step, "succeeded", attempt=row["attempt"], output_path=path, agent=caller.agent)
            _advance(tx, current, playbook, step.key)
        return drive(project, run_id, caller, board)
    if row["attempt"] > RETRY_BUDGET["judge"]:
        _needs_input(project, run, step, caller, "budget_exhausted", "검사를 통과하지 못했고 자동 재시도를 다 썼다",
                     violations, row["attempt"])
        return drive(project, run_id, caller, board)
    failure = {"message": "검사를 통과하지 못했다", "violations": violations}
    with workspace.write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run_id)
        tx.emit("check.failed", {"kind": "step", "id": f"{run_id}/{step.key}"}, result="failed", detail=failure)
        mark_step(tx, current, step, "running", attempt=row["attempt"] + 1, agent=caller.agent, error=failure)
    return run_reply(run, status="rejected", violations=violations, attempts_left=RETRY_BUDGET["judge"] + 1 - row["attempt"],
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
    if not wanted:  # 승인받을 것이 없는 게이트는 지나가는 것이 아니라 잘못된 것이다(전부 이미 승인된 게이트와 다르다)
        return _needs_input(project, run, step, caller, "error", f"{step.key} 게이트가 승인받을 버전을 하나도 내지 않았다", [], 1)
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
        current = run_in(tx.db, project, run["id"])
        if not waiting:
            path = write_output(project, run["id"], step.key, None, {"approval_ids": []})
            mark_step(tx, current, step, "succeeded", attempt=1, output_path=path, agent=caller.agent)
            _advance(tx, current, playbook, step.key)
            return
        mark_step(tx, current, step, "running", attempt=1, agent=caller.agent)
        artifact_ids = [artifact_id for artifact_id, _, _ in waiting]
        move_run(tx, current, "gate_reached", step=step.key, reason={
            "kind": "approval", "step": step.key, "approval_ids": approval_ids, "artifact_ids": artifact_ids,
            "message": "승인을 기다린다",
        })
        if current["kanban_task_id"]:
            link_task(tx, current["kanban_task_id"], run["id"], step.key, artifact_ids, approval_ids[0])


def after_decision(project: str, approval_id: str, board: Board | None = None, caller: Caller = USER) -> dict | None:
    """승인 카드의 결정 뒤에 부른다. 그 카드를 기다리던 실행을 전부 잇거나 되돌린다(같은 카드를 두 실행이 기다릴 수 있다).
    가장 먼저 기다리기 시작한 실행의 응답을 돌려준다. 기다리던 실행이 없으면 None. 같은 카드로 다시 불러도 된다."""
    with Workspace(project).read() as db:
        waiting = [as_run(row) for row in db.execute(
            "SELECT * FROM run WHERE project_id=? AND status='waiting_human' ORDER BY updated_at, id", (project,))]
    replies = [_decided(project, run, board, caller) for run in waiting
               if (run["reason"] or {}).get("kind") == "approval" and approval_id in run["reason"]["approval_ids"]]
    return replies[0] if replies else None


def _decided(project: str, run: dict, board: Board | None, caller: Caller) -> dict:
    """승인을 기다리는 실행 하나를 그 카드들의 지금 결정에 맞춘다."""
    workspace = Workspace(project)
    ids = run["reason"]["approval_ids"]
    with workspace.read() as db:
        marks = ",".join("?" for _ in ids)
        decided = {row["id"]: row for row in db.execute(
            f"SELECT id, status, comment FROM approval WHERE project_id=? AND id IN ({marks})", (project, *ids))}
    rejected = next((decided[item] for item in ids if decided[item]["status"] == "rejected"), None)
    if rejected is None and not all(decided[item]["status"] == "approved" for item in ids):
        return run_reply(run)
    playbook = playbooks.find(run["playbook_id"])
    if playbook is None or playbook.version != run["playbook_version"]:
        # 결정은 이미 확정됐다. 이어 갈 정의가 없는 실행은 여기서 끝낸다(부록 C.4의 `failed`).
        with workspace.write(caller.ctx(run)) as tx:
            current = run_in(tx.db, project, run["id"])
            move_run(tx, current, "gate_approved" if rejected is None else "changes_requested", step=current["current_step"])
            move_run(tx, current, "failed", step=current["current_step"], reason={
                "kind": "error", "message": f"플레이북 {run['playbook_id']}@{run['playbook_version']} 의 정의가 없다"})
        return run_reply(current)
    gate = playbook.step(run["current_step"])
    if rejected is not None:
        judge = playbook.judge_before(gate.key)
        comment = {"message": "수정 요청", "comment": rejected["comment"], "approval_id": rejected["id"]}
        with workspace.write(caller.ctx(run)) as tx:
            current = run_in(tx.db, project, run["id"])
            if judge is None:
                move_run(tx, current, "changes_need_input", step=gate.key, reason={
                    "kind": "changes_requested", "step": gate.key, "comment": rejected["comment"],
                    "approval_id": rejected["id"], "message": f"수정 요청: {rejected['comment']}",
                })
                return run_reply(current)
            reset_steps_from(tx, current, playbook, judge.key)
            mark_step(tx, current, judge, "running", attempt=1, agent=playbook.agent, error=comment)
            move_run(tx, current, "changes_requested", step=judge.key)
        return _kick(project, run["id"], caller, board)
    with workspace.write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run["id"])
        path = write_output(project, run["id"], gate.key, None, {"approval_ids": ids})
        mark_step(tx, current, gate, "succeeded", attempt=1, output_path=path)
        move_run(tx, current, "gate_approved", step=playbook.after(gate.key))
        if current["current_step"] is None:
            move_run(tx, current, "completed", step=None)
    if current["status"] == "succeeded":
        _settle_card(current, caller, board)
        return run_reply(current)
    return _kick(project, run["id"], caller, board)


def _kick(project: str, run_id: str, caller: Caller, board: Board | None) -> dict:
    """밖에서 `running` 으로 돌린 실행을 다시 움직인다: 카드가 있으면 카드를 풀어 작업자를 부르고, 없으면 여기서 돈다."""
    run = get(project, run_id)
    task_id = run["kanban_task_id"]
    if board is None or task_id is None:
        return drive(project, run_id, caller, None)
    if board.release_card(task_id):
        return run_reply(run)
    status = (board.card_status(task_id) or {}).get("status")
    if status in ("todo", "ready", "running"):
        return run_reply(run)
    # 카드가 닫혔거나 없어졌다: 같은 실행에 새 카드를 건다.
    playbook = playbooks.find(run["playbook_id"])
    new_task = board.create_card(title=f"[Haven] {playbook.title} · {run_id}", body=_card_body(run_id, playbook),
                                 assignee=playbook.agent, idempotency_key=f"{run_id}-{new_id('card')}")
    with Workspace(project).write(caller.ctx(run)) as tx:
        link_task(tx, new_task, run_id, run["current_step"])
    return run_reply(get(project, run_id))


# ---- 사람이 누르는 것: 재개, 재시도, 건너뛰기, 취소 ----


def _waiting_for_input(run: dict) -> bool:
    return run["status"] == "waiting_human" and (run["reason"] or {}).get("kind") in INPUT_REASONS


def resume(project: str, run_id: str, board: Board | None = None, *, args: dict | None = None, caller: Caller = USER) -> dict:
    """끊긴 실행을 잇는다. 입력을 기다리는 실행은 인자를 고쳐 처음부터 다시 돌릴 수 있다(끝난 단계는 입력이 같으면 다시 돌지 않는다)."""
    run = get(project, run_id)
    if run["status"] == "interrupted":
        with Workspace(project).write(caller.ctx(run)) as tx:
            current = run_in(tx.db, project, run_id)
            move_run(tx, current, "resumed", step=current["current_step"])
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
        current = run_in(tx.db, project, run_id)
        reset_steps_from(tx, current, playbook, playbook.steps[0].key)
        move_run(tx, current, "retried", step=playbook.steps[0].key, args=args)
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
        current = run_in(tx.db, project, run_id)
        step = playbook.step(first)
        row = steps_in(tx.db, project, run_id).get(first)
        reset_steps_from(tx, current, playbook, first)
        if step.type == "judge":  # 새 예산으로 다시 연다. 지난 위반 내용은 그대로 전한다
            mark_step(tx, current, step, "running", attempt=1, agent=playbook.agent, error=(row or {}).get("error"))
        move_run(tx, current, "retried", step=first)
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
        current = run_in(tx.db, project, run_id)
        mark_step(tx, current, step, "skipped", attempt=steps_in(tx.db, project, run_id).get(step.key, {}).get("attempt", 0))
        move_run(tx, current, "skipped", step=playbook.after(step.key))
    return _kick(project, run_id, caller, board)


def cancel(project: str, run_id: str, board: Board | None = None, *, message: str | None = None, caller: Caller = USER,
           kind: str = "user") -> dict:
    run = get(project, run_id)
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run_id)
        move_run(tx, current, "cancelled", step=current["current_step"],
              reason={"kind": kind, "message": message or "사용자가 취소"})
    _settle_card(current, caller, board)
    return run_reply(current)
