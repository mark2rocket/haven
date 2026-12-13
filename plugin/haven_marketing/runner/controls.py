"""실행을 밖에서 움직이는 것(부록 C.4): 승인 결정 뒤의 이어 가기, 사람이 누르는 재개·재시도·건너뛰기·취소.

실행기(`engine.py`)가 단계를 돌리고, 여기는 멈춘 실행을 다시 `running` 으로 돌리거나 끝낸다.
"""
from __future__ import annotations

import jsonschema

from .. import playbooks
from ..state.workspace import Workspace, new_id
from .engine import card_body, drive, settle_card
from .playbook import Playbook, refuse_user_only
from .records import (
    USER, Board, Caller, RunError, as_run, check_revision_target, get, is_stalled, link_task, mark_step, move_run, reset_steps_from, run_in, run_reply,
    stall_in, steps_in, write_output,
)

# 사람의 입력을 기다리는 사유(승인 대기가 아닌 것). 재시도·건너뛰기·인자 고쳐 재개가 되는 상태다.
INPUT_REASONS = frozenset({"check_failed", "budget_exhausted", "call_failed", "changes_requested", "error"})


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
        settle_card(current, caller, board)
        return run_reply(current)
    return _kick(project, run["id"], caller, board)


def _kick(project: str, run_id: str, caller: Caller, board: Board | None, *, reclaim: bool = False) -> dict:
    """밖에서 `running` 으로 돌린 실행을 다시 움직인다: 카드가 있으면 카드를 풀어 작업자를 부르고, 없으면 여기서 돈다.
    reclaim: 정체된 실행이다. 응답 없는 작업자를 끝내고 카드를 다시 `ready` 로 돌린다."""
    run = get(project, run_id)
    task_id = run["kanban_task_id"]
    if board is None or task_id is None:
        return drive(project, run_id, caller, None)
    if (reclaim and board.reclaim_card(task_id, "Haven: 정체된 실행을 사용자가 다시 시켰다")) or board.release_card(task_id):
        return run_reply(run)
    status = (board.card_status(task_id) or {}).get("status")
    if status in ("todo", "ready", "running"):
        return run_reply(run)
    # 카드가 닫혔거나 없어졌다: 같은 실행에 새 카드를 건다.
    playbook = playbooks.find(run["playbook_id"])
    new_task = board.create_card(title=f"[Haven] {playbook.title} · {run_id}", body=card_body(run_id, playbook),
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
    # 인자를 바꿔 다시 돌리는 것도 시작과 같다: 사용자 전용 인자와 시작 전 검사를 같은 기준으로 본다.
    refusal = refuse_user_only(playbook.id, playbook.args_schema, args, caller.actor)
    unmet = playbook.precheck(project, args) if playbook.precheck else []
    if refusal or unmet:
        raise RunError(refusal or f"{playbook.id} 를 다시 시작할 수 없다: {'; '.join(unmet)}")
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run_id)
        check_revision_target(tx, playbook, args)
        reset_steps_from(tx, current, playbook, playbook.steps[0].key)
        move_run(tx, current, "retried", step=playbook.steps[0].key, args=args)
    return _kick(project, run_id, caller, board)


def _playbook_of(run: dict) -> Playbook:
    playbook = playbooks.find(run["playbook_id"])
    if playbook is None:
        raise RunError(f"플레이북 {run['playbook_id']} 의 정의가 없다")
    return playbook


def _still_stopped(tx, project: str, run_id: str) -> dict:
    """잠금 안에서 다시 본다: 정체라서 손대려던 실행이 그 사이에 다시 움직였으면(정체 기록이 지워졌으면) 건드리지 않는다."""
    current = run_in(tx.db, project, run_id)
    stall = stall_in(tx.db, project, run_id)
    if current["status"] == "running" and not (stall and stall["stall_retry_done"]):
        raise RunError("그 사이에 실행이 다시 움직였다. 지금 상태를 보고 다시 시도한다")
    return current


def retry_step(project: str, run_id: str, board: Board | None = None, *, caller: Caller = USER) -> dict:
    """멈춘 단계를 새 예산으로 다시 돌린다. 승인을 기다리는 실행에서는 처음부터 다시 만든다(drifted 카드의 "다시 만들기").
    정체된 실행(부록 C.1)은 `running` 인 채로 그 단계를 다시 시키고 작업자를 새로 띄운다."""
    run = get(project, run_id)
    stalled = is_stalled(project, run)
    if run["status"] != "waiting_human" and not stalled:
        raise RunError(f"재시도할 수 있는 상태가 아니다: {run['status']}")
    playbook = _playbook_of(run)
    kind = (run["reason"] or {}).get("kind")
    first = playbook.steps[0].key if kind in ("approval", "changes_requested") else run["current_step"]
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _still_stopped(tx, project, run_id)
        step = playbook.step(first)
        row = steps_in(tx.db, project, run_id).get(first)
        reset_steps_from(tx, current, playbook, first)
        if step.type == "judge":  # 새 예산으로 다시 연다. 지난 위반 내용은 그대로 전한다
            mark_step(tx, current, step, "running", attempt=1, agent=playbook.agent, error=(row or {}).get("error"))
        move_run(tx, current, "retried", step=first)
    return _kick(project, run_id, caller, board, reclaim=stalled)


def skip_step(project: str, run_id: str, board: Board | None = None, *, caller: Caller = USER) -> dict:
    """멈춘 단계를 건너뛴다. 플레이북이 `skippable` 로 선언한 단계만 된다. gate 는 건너뛸 수 없다."""
    run = get(project, run_id)
    playbook = _playbook_of(run)
    step = playbook.step(run["current_step"])
    stalled = is_stalled(project, run)
    if not (_waiting_for_input(run) or stalled) or step is None:
        raise RunError(f"건너뛸 수 있는 상태가 아니다: {run['status']}")
    if not step.skippable or step.type == "gate":
        raise RunError(f"{step.key} 단계는 건너뛸 수 없다")
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = _still_stopped(tx, project, run_id)
        mark_step(tx, current, step, "skipped", attempt=steps_in(tx.db, project, run_id).get(step.key, {}).get("attempt", 0))
        move_run(tx, current, "skipped", step=playbook.after(step.key))
    return _kick(project, run_id, caller, board, reclaim=stalled)


def cancel(project: str, run_id: str, board: Board | None = None, *, message: str | None = None, caller: Caller = USER,
           kind: str = "user") -> dict:
    run = get(project, run_id)
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run_id)
        move_run(tx, current, "cancelled", step=current["current_step"],
              reason={"kind": kind, "message": message or "사용자가 취소"})
    settle_card(current, caller, board)
    return run_reply(current)
