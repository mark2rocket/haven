"""플레이북 실행기(부록 C.4). 실행 상태의 원본은 state_log 의 `run.updated`·`step.updated` 줄이다.

- 단계 4종: code·call 은 여기서 돌고, judge 는 에이전트가 `haven_submit` 으로 내며, gate 는 승인 카드를 만들고 멈춘다.
- 재시도의 주인은 실행기 하나다(transitions.RETRY_BUDGET). 에이전트는 재시도를 정하지 않는다.
- 칸반 카드가 있는 실행은 그 카드의 작업자가 `haven_next` 로 몬다. 카드가 없는 실행은 부른 프로세스 안에서 돈다.
- 어디서 끊겨도 현재 단계는 인덱스에서 나온다. 끝난 단계는 입력 해시가 같으면 다시 돌지 않는다.
- 승인 결정 뒤의 이어 가기와 사람이 누르는 것(재개·재시도·건너뛰기·취소)은 `controls.py` 에 있다.

단계 함수는 실행기의 쓰기 밖에서 돈다(단계가 버전 저장 같은 자기 쓰기를 한다). 실행기의 쓰기는 짧은 묶음이다.
"""
from __future__ import annotations

import json
from dataclasses import replace

import jsonschema

from .. import agents, custom_tasks, pipelines, playbooks
from ..approvals import cards
from ..browser import research
from ..contracts import artifact_types, store
from ..playbooks import custom_run, perf
from ..state import hashing, layout, lock, projects
from ..state.transitions import RETRY_BUDGET, judge_retries
from ..state.workspace import AttemptMoved, Ctx, StateError, Tx, Workspace, new_id
from . import attempts, review, threads
from .delegation import card_body, request_origin
from .playbook import Playbook, Step, StepContext, StepFailed, Transient, refuse_user_only
from .records import (  # 읽기와 호출자 형은 실행기의 표면으로 그대로 내보낸다
    USER, Board, Caller, RunError, apply_gate_decision, check_revision_target, find_by_task, get, link_task, list_runs, locate, mark_step, move_run, read_output,
    resume_interrupted, review_of_version, run_in, run_reply, steps_in, write_output,
)

__all__ = ["USER", "Board", "Caller", "RunError", "find_by_task", "get", "list_runs", "locate", "review_of_version"]  # records 에서 온 공개 이름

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
    return StepContext(project=project, run_id=run["id"], agent=run["agent"], args=run["args"], origin=run["origin"], ctx=attempts.context(caller, run),
                       task=custom_run.frozen(run) if playbook.id == "custom.run" and upto != "approve" else None,
                       request_origin=run["request_origin"], outputs=outputs, feedback=feedback, previous=earlier["output"] if earlier else None)


def _input_hash(playbook: Playbook, step: Step, context: StepContext) -> str:
    material = {
        "playbook": f"{playbook.id}@{playbook.version}", "step": step.key, "args": context.args, "outputs": context.outputs,
        "contracts": context.contracts.versions(), "reads": step.reads(context) if step.reads else None,
    }
    return hashing.sha256_hex(json.dumps(material, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8"))


def _problem(error: Exception, playbook_id: str) -> tuple[str, list[dict]]:
    if isinstance(error, artifact_types.ContractViolation):
        if playbook_id == "custom.run":
            return "기본 검사를 통과하지 못했습니다.", error.violations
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


def start(playbook_id: str, project: str, args: dict | None, caller: Caller, *, origin: str = "user",
          board: Board | None = None, session_id: str | None = None, pipeline: str | None = None) -> dict:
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
    refusal = refuse_user_only(playbook_id, playbook.args_schema, args, caller.actor)
    if refusal:
        raise RunError(refusal)
    projects.load(project)
    if caller.actor == "agent" and session_id:
        threads.require_delegation_project(project, session_id, caller.agent)
    if playbook.id == "perf.summarize":
        if (caller.actor != "agent" or caller.worker_task or caller.agent != agents.find("cmo").profile
                or origin != "user" or board is None):
            raise RunError("성과 요약은 채팅의 CMO만 시작할 수 있습니다.")
        args = perf.snapshot(project, args)
    unmet = [*unmet_requirements(project, playbook), *(playbook.precheck(project, args) if playbook.precheck else [])]
    run_id = new_id("run")
    run = {"id": run_id, "origin": origin, "status": None}
    original = request_origin(caller, origin, session_id, args)
    # 비활성화 쪽도 같은 잠금 안에서 진행 중인 실행을 센다. 설정 → 프로젝트 순서로 잠근다.
    with lock.locked(layout.config_dir()):
        try:
            task = None
            if playbook.id == "custom.run":
                if (caller.actor != "agent" or caller.worker_task or caller.agent != agents.find("cmo").profile
                        or origin != "user" or board is None):
                    raise RunError("내 작업은 채팅의 CMO만 시작할 수 있습니다.")
                task = custom_tasks.select(args["task"])
                playbook = replace(playbook, agent=task["agent"], title=task["name"])
            pipeline_id = pipelines.select(custom_tasks.member(task["id"]) if task else playbook.id, pipeline)
            if unmet:
                raise RunError(f"{playbook_id} 를 시작할 수 없다: {'; '.join(unmet)}")
            owner = agents.require_enabled(playbooks.owner_of(playbook, origin=origin))
            if playbook.id == "research.run" and owner.id == "cmo":
                research.require_solo_read(project, Ctx(actor=caller.actor, agent=caller.agent, origin=origin), owner.id)
        except StateError as off:
            raise RunError(str(off)) from None
        with Workspace(project).write(caller.ctx(run)) as tx:
            check_revision_target(tx, playbook, args)
            if task:
                args = custom_run.snapshot(tx, run_id, task)
            move_run(tx, run, "created", step=playbook.steps[0].key, playbook_id=playbook.id, playbook_version=playbook.version,
                     args=args, agent=owner.id, origin=original, session_id=session_id, title=playbook.title,
                     **pipelines.snapshot(tx, run_id, playbook, origin, pipeline_id))
    uses_card = board is not None and (origin == "user" or playbook.has_judge)
    if not uses_card:
        return drive(project, run, caller, None)
    try:
        task_id = board.create_card(title=f"[Haven] {playbook.title} · {run_id}", body=card_body(run_id, playbook, original),
                                    assignee=owner.profile, idempotency_key=run_id)
    except Exception as error:
        with Workspace(project).write(caller.ctx(run)) as tx:
            move_run(tx, run_in(tx.db, project, run_id), "failed", step=playbook.steps[0].key,
                  reason={"kind": "error", "message": f"칸반 카드를 만들지 못했다: {error}"})
        raise RunError(f"칸반 카드를 만들지 못했다: {error}") from error
    with Workspace(project).write(caller.ctx(run)) as tx:
        link_task(tx, task_id, run_id, playbook.steps[0].key)
    if playbook.id == "perf.summarize":
        return run_reply(get(project, run_id), unused_files=args["unused_files"])
    return run_reply(get(project, run_id))


# ---- 몰기 ----


def next_step(project: str, run_id: str, caller: Caller, board: Board | None = None) -> dict:
    """담당 에이전트의 `haven_next`: 현재 단계의 지시를 받는다. code·call 단계는 이 안에서 돈다."""
    workspace = Workspace(project)
    with workspace.read() as db:
        run = run_in(db, project, run_id)
    agents.find(run["agent"])
    if run["status"] == "waiting_human" and (run["reason"] or {}).get("kind") == "approval":
        with workspace.write(caller.ctx(run)) as tx:
            current = run_in(tx.db, project, run_id)
            if current["attempt_seq"] != run["attempt_seq"]:
                return run_reply(current)
            apply_gate_decision(tx, run)
    return drive(project, run, caller, board)


def drive(project: str, run: dict, caller: Caller, board: Board | None, *, local_only: bool = False) -> dict:
    """호출자가 넘긴 run에 직접 확정한 순번을 잇는다. 다른 처리의 순번은 넘겨받지 않는다."""
    workspace = Workspace(project)
    run_id = run["id"]
    try:
        while True:
            with workspace.read() as db:
                current = run_in(db, project, run_id)
                attempts.require_same(current, run)
                run.update(current)
                recorded = steps_in(db, project, run_id)
            if run["status"] in ("queued", "interrupted"):
                with workspace.write(attempts.context(caller, run)) as tx:
                    if run["status"] == "queued":
                        move_run(tx, run, "started", step=run["current_step"])
                    else:
                        resume_interrupted(tx, run)
                continue
            if run["status"] != "running":
                settle_card(run, caller, board)
                return run_reply(run)
            playbook = playbooks.find(run["playbook_id"])
            if playbook is None or playbook.version != run["playbook_version"]:
                _fail(project, run, caller, f"플레이북 {run['playbook_id']}@{run['playbook_version']} 의 정의가 없다")
                continue
            step = playbook.step(run["current_step"])
            if local_only and step is not None and step.type != "gate":
                return run_reply(run, type=step.type)  # 같은 시도를 작업자에게 인계한다.
            try:
                context = _context(project, run, playbook, step.key, caller, recorded) if step else None
                if step and step.type != "gate":
                    agents.find(run["agent"])
                    if step.type == "judge":
                        return _open_judge(project, run, playbook, step, context, caller, recorded.get(step.key))
            except custom_run.DamagedInput as error:
                attempt = recorded.get(step.key, {}).get("attempt") or 1
                _needs_input(project, run, step, caller, "error", str(error), [], attempt, cancel_only=True)
                continue
            if step is None or step.type == "gate":
                if review.hold(project, run, playbook, step, context, caller, board):
                    continue
                if step is None:
                    with workspace.write(attempts.context(caller, run)) as tx:
                        move_run(tx, run, "completed", step=None)
                else:
                    _open_gate(project, run, playbook, step, context, caller)
                continue
            _run_step(project, run, playbook, step, context, caller, recorded.get(step.key))
    except AttemptMoved:
        return attempts.current_reply(project, run_id)


def settle_card(run: dict, caller: Caller, board: Board | None) -> None:
    """멈춘 실행의 카드를 그 상태에 맞춘다(부록 C.1). 작업자는 제 카드를, 밖에서는 끝난 실행의 카드만 닫는다."""
    task_id = run["kanban_task_id"]
    if board is None or task_id is None:
        return
    reason = run["reason"] or {}
    summary = {"succeeded": "Haven 실행 완료", "cancelled": f"Haven 실행 취소: {reason.get('message') or '사용자가 취소'}"}
    with Workspace(run["project_id"]).write(attempts.context(caller, run)):
        if caller.worker_task == task_id:
            if run["status"] in summary:
                board.complete_own_card(summary[run["status"]])
            else:
                board.block_own_card(f"Haven: {reason.get('message') or run['status']}")
        elif run["status"] in summary:
            board.close_card(task_id, summary[run["status"]])


def _fail(project: str, run: dict, caller: Caller, message: str) -> None:
    with Workspace(project).write(attempts.context(caller, run)) as tx:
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
        with workspace.write(attempts.context(caller, run)) as tx:
            mark_step(tx, run, step, "succeeded", attempt=max(row["attempt"], 1), input_hash=input_hash,
                  output_path=row["output_path"])
            _advance(tx, run, playbook, step.key)
        return None
    attempt = 0
    while True:
        attempt += 1
        with workspace.write(attempts.context(caller, run)) as tx:
            mark_step(tx, run, step, "running", attempt=attempt, input_hash=input_hash)
        try:
            context.ctx = attempts.context(caller, run)
            output = step.run(context)
        except AttemptMoved:
            raise
        except Transient as error:
            if step.type == "call" and attempt <= RETRY_BUDGET["call"]:
                continue
            return _needs_input(project, run, step, caller, "call_failed", str(error), [], attempt, input_hash)
        except (StateError, store.ContractError, artifact_types.ContractViolation, StepFailed) as error:
            return _step_failed(project, run, playbook, step, caller, error, attempt=attempt, input_hash=input_hash)
        except Exception as error:  # 단계 코드의 오류: 스스로 다시 하지 않고 사람에게 넘긴다(고친 뒤 재시도하거나 취소한다)
            return _needs_input(project, run, step, caller, "error", f"{step.key} 단계가 오류로 끝났다: {type(error).__name__}: {error}",
                                [], attempt, input_hash)
        with workspace.write(attempts.context(caller, run)) as tx:
            path = write_output(project, run["id"], step.key, input_hash, output)
            mark_step(tx, run, step, "succeeded", attempt=attempt, input_hash=input_hash, output_path=path)
            _advance(tx, run, playbook, step.key)
        return None


def _needs_input(project: str, run: dict, step: Step, caller: Caller, kind: str, message: str, violations: list[dict],
                 attempt: int, input_hash: str | None = None, *, judged: bool = False, cancel_only: bool = False) -> None:
    with Workspace(project).write(caller.ctx(run) if judged else attempts.context(caller, run)) as tx:
        if judged:
            attempts.require_judge(tx, run)
        error = {"message": message, "violations": violations}
        mark_step(tx, run, step, "failed", attempt=attempt, input_hash=input_hash, error=error)
        tx.emit("check.failed", {"kind": "step", "id": f"{run['id']}/{step.key}"}, result="failed", detail=error)
        reason = {"kind": kind, "step": step.key, **error}
        if cancel_only:
            reason["cancel_only"] = True
        move_run(tx, run, "input_needed", step=step.key, reason=reason)


def _step_failed(project: str, run: dict, playbook: Playbook, step: Step, caller: Caller, error: Exception, *,
                 attempt: int, input_hash: str | None = None) -> None:
    """code 단계의 결정론적 실패: 입력을 만든 judge 의 예산으로 돌려보낸다. judge 가 없거나 예산이 없으면 사람에게 간다."""
    message, violations = _problem(error, playbook.id)
    judge = playbook.judge_before(step.key)
    with Workspace(project).read() as db:
        judged = steps_in(db, project, run["id"]).get(judge.key) if judge else None
    if judge is None or judged is None or judged["attempt"] > judge_retries(playbook.id):
        kind = "check_failed" if judge is None else "budget_exhausted"
        return _needs_input(project, run, step, caller, kind, message, violations, attempt, input_hash)
    with Workspace(project).write(attempts.context(caller, run)) as tx:
        failure = {"message": message, "violations": violations, "step": step.key}
        mark_step(tx, run, step, "failed", attempt=attempt, input_hash=input_hash, error=failure)
        tx.emit("check.failed", {"kind": "step", "id": f"{run['id']}/{step.key}"}, result="failed", detail=failure)
        mark_step(tx, run, judge, "running", attempt=judged["attempt"] + 1, error=failure)
        move_run(tx, run, "step_changed", step=judge.key)
    return None


# ---- judge ----


def _prompt(step: Step) -> str:
    return (playbooks.PROMPTS / step.prompt).read_text(encoding="utf-8") if step.prompt else ""


def _open_judge(project: str, run: dict, playbook: Playbook, step: Step, context: StepContext, caller: Caller,
                row: dict | None) -> dict:
    """judge 단계의 지시를 돌려준다. 결과는 에이전트가 `submit` 으로 낸다."""
    if row is None or row["status"] != "running":
        with Workspace(project).write(attempts.context(caller, run)) as tx:
            mark_step(tx, run, step, "running", attempt=1)
        row = {"attempt": 1, "error": None}
    return run_reply(
        run, type="judge", title=step.title, request_origin=run["request_origin"],
        instruction=(_prompt(step) + (custom_run.instruction(context.task) if context.task else "")
                     + pipelines.suffix(run) + review.section(row["error"])),
        input=step.inputs(context) if step.inputs else {},
        schema=step.schema(context) if step.schema else {"type": "object"}, attempt=row["attempt"],
        attempts_left=judge_retries(playbook.id) + 2 - row["attempt"], feedback=row["error"],
        how="지시와 입력으로 schema 에 맞는 결과를 만들어 haven_submit 의 result 로 낸다. feedback 이 있으면 그것부터 고친다.",
    )


def submit(project: str, run_id: str, result: object, caller: Caller, board: Board | None = None) -> dict:
    """현재 judge 단계의 결과를 받는다. 검사에 실패하면 위반 내용을 돌려주고, 예산이 다하면 사람에게 넘긴다."""
    workspace = Workspace(project)
    with workspace.read() as db:
        run = run_in(db, project, run_id)
        recorded = steps_in(db, project, run_id)
    agents.find(run["agent"])
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    row = recorded.get(step.key) if step else None
    if run["status"] != "running" or step is None or step.type != "judge" or row is None or row["status"] != "running":
        raise RunError(attempts.NOT_JUDGING)
    try:
        context = _context(project, run, playbook, step.key, caller, recorded)
    except custom_run.DamagedInput as error:
        _needs_input(project, run, step, caller, "error", str(error), [], row["attempt"], judged=True, cancel_only=True)
        return drive(project, run, caller, board)
    violations = _judge_violations(step, context, result)
    if not violations:
        with workspace.write(caller.ctx(run)) as tx:
            attempts.require_judge(tx, run)
            path = write_output(project, run_id, step.key, None, result)
            mark_step(tx, run, step, "succeeded", attempt=row["attempt"], output_path=path)
            _advance(tx, run, playbook, step.key)
        return drive(project, run, caller, board)
    if row["attempt"] > judge_retries(playbook.id):
        _needs_input(project, run, step, caller, "budget_exhausted", "검사를 통과하지 못했고 자동 재시도를 다 썼다",
                     violations, row["attempt"], judged=True)
        return drive(project, run, caller, board)
    failure = {"message": "검사를 통과하지 못했다", "violations": violations}
    with workspace.write(caller.ctx(run)) as tx:
        attempts.require_judge(tx, run)
        tx.emit("check.failed", {"kind": "step", "id": f"{run_id}/{step.key}"}, result="failed", detail=failure)
        mark_step(tx, run, step, "running", attempt=row["attempt"] + 1, error=failure)
    return run_reply(run, status="rejected", violations=violations, attempts_left=judge_retries(playbook.id) + 1 - row["attempt"],
                  how="violations 를 고쳐 haven_submit 으로 다시 낸다.")


def _judge_violations(step: Step, context: StepContext, result: object) -> list[dict]:
    schema = step.schema(context) if step.schema else {"type": "object"}
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    violations = [
        {"field": "".join(f"/{part}" for part in error.absolute_path), "kind": "schema", "message": error.message}
        for error in sorted(validator.iter_errors(result), key=lambda error: list(map(str, error.absolute_path)))
    ]
    if context.task and violations:
        # jsonschema의 기본 문구에는 거절한 원문도 들어간다. 로그에는 위치와 규칙만 남긴다.
        for violation in violations:
            violation["message"] = "필수 항목, 글자 수, 빈 글과 자료 형식을 확인해 주세요."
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
    # 중단 뒤에도 같은 쓰기 안에서 각 버전과 카드 상태를 확인하고 기존 대기 카드를 찾는다.
    grouped = playbook.produces == ("asset",)
    try:
        if grouped or len(wanted) > 1:
            batch = cards.create_batch(workspace, context.ctx, wanted, grouped=grouped)
            waiting = batch["cards"]
        else:
            card = cards.create(workspace, context.ctx, *wanted[0], latest_only=True, reuse=True)
            waiting = [] if card["status"] == "approved" else [card]
    except AttemptMoved:
        raise
    except StateError as error:
        return _needs_input(project, run, step, caller, "error", str(error), [], 1)
    with workspace.write(context.ctx) as tx:
        if not waiting:
            path = write_output(project, run["id"], step.key, None, {"approval_ids": []})
            mark_step(tx, run, step, "succeeded", attempt=1, output_path=path)
            # 이미 승인된 게이트를 건너도 완료나 다음 작업자 호출까지는 잇기가 끝나지 않았다.
            move_run(tx, run, "step_changed", step=playbook.after(step.key), needs_continuation=bool(run["pending_review"]))
            return
        mark_step(tx, run, step, "running", attempt=1)
        artifact_ids = [card["artifact_id"] for card in waiting]
        approval_ids = [card["id"] for card in waiting]
        move_run(tx, run, "gate_reached", step=step.key, reason={
            "kind": "approval", "step": step.key, "approval_ids": approval_ids, "artifact_ids": artifact_ids,
            "message": "승인을 기다린다",
        })
        if run["kanban_task_id"]:
            link_task(tx, run["kanban_task_id"], run["id"], step.key, artifact_ids, approval_ids[0])
        # 카드 생성 직후 사람이 결정하면 통지 시점에는 이 실행이 아직 running 이다.
        apply_gate_decision(tx, run)
        run["attempt_seq"] = tx.lines[-1]["seq"]
