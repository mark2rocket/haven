"""실행을 밖에서 움직이는 것(부록 C.4): 승인 결정 뒤의 이어 가기, 사람이 누르는 재개·재시도·건너뛰기·취소.

실행기(`engine.py`)가 단계를 돌리고, 여기는 멈춘 실행을 다시 `running` 으로 돌리거나 끝낸다.
"""
from __future__ import annotations

import logging
from dataclasses import replace

import jsonschema

from .. import agents, playbooks
from ..playbooks import custom_run
from ..state import layout, lock, reviews
from ..state.transitions import ENDED_RUN
from ..state.workspace import AttemptMoved, StateError, Workspace
from . import attempts, review
from .delegation import card_body
from .engine import drive, settle_card
from .playbook import Playbook, refuse_user_only
from .records import (
    USER, Board, Caller, RunError, check_revision_target, is_stalled, link_task, mark_step, move_run, reset_steps_from, run_in, run_reply,
    apply_gate_decision, approval_wait, gate_statuses, resume_interrupted, stall_in, steps_in, waiting_for,
)

DISPATCH_FAILURE = "작업자를 부르지 못했습니다. 칸반 연결을 확인하고 다시 시도하세요."

# 사람의 입력을 기다리는 사유(승인 대기가 아닌 것). 재시도·건너뛰기·인자 고쳐 재개가 되는 상태다.
INPUT_REASONS = frozenset({"check_failed", "budget_exhausted", "call_failed", "changes_requested", "error"})


def after_decision(project: str, approval_id: str, board: Board | None = None, caller: Caller = USER) -> dict | None:
    """승인 카드의 결정 뒤에 부른다. 그 카드를 기다리던 실행을 전부 잇거나 되돌린다(같은 카드를 두 실행이 기다릴 수 있다).
    가장 먼저 기다리기 시작한 실행의 응답을 돌려준다. 기다리던 실행이 없으면 None. 같은 카드로 다시 불러도 된다."""
    with Workspace(project).read() as db:
        waiting = waiting_for(db, project, {approval_id})
    replies = [sync_gate(project, run, board, caller) for run in waiting]
    return replies[0] if replies else None


def sync_gate(project: str, run: dict, board: Board | None, caller: Caller) -> dict:
    """결정 통지와 복구가 겹쳐도 같은 게이트를 한 번만 진행한다."""
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run["id"])
        if current["attempt_seq"] != run["attempt_seq"] or not apply_gate_decision(tx, current):
            return run_reply(current)
        if current["status"] == "running":
            # 결정 저장 직후 통지가 끊기고 복구 전에 담당이 사라진 경우에도 인박스에 남긴다.
            try:
                agents.find(current["agent"])
            except StateError as missing:
                step = current["current_step"]
                move_run(tx, current, "input_needed", step=step,
                         reason={"kind": "error", "step": step, "message": str(missing)})
    if current["status"] == "running":
        return _kick(project, current, caller, board)
    if current["status"] == "succeeded":
        settle_card(current, caller, board)
    return run_reply(current)


def pause_attempt(project: str, run: dict, caller: Caller, message: str) -> dict:
    """뒤늦게 도착한 실패로 다른 시도를 멈추지 않는다."""
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run["id"])
        if current["attempt_seq"] == run["attempt_seq"] and current["status"] == "running":
            step = current["current_step"]
            move_run(tx, current, "input_needed", step=step, reason={"kind": "error", "step": step, "message": message})
        return run_reply(current)


def _kick(project: str, run: dict, caller: Caller, board: Board | None, *, reclaim: bool = False,
          returning: bool = False) -> dict:
    """카드 호출은 실행마다 한 곳만 맡는다. 칸반을 기다리는 동안 프로젝트·색인 잠금은 잡지 않는다."""
    run_id = run["id"]
    if run["kanban_task_id"] is None:
        reply = drive(project, run, caller, None)
        if board is None or reply.get("type") != "judge":
            return reply
    try:
        if board is None:
            raise RunError("칸반 연결을 확인하고 다시 시도하세요.")
        with lock.locked(layout.run_dir(project, run_id), wait=False) as claimed:
            if not claimed:  # 이 시도의 호출 기록은 남아 있어 잠금이 풀린 뒤 다시 잇는다.
                return attempts.current_reply(project, run_id)
            return _wake(project, run, caller, board, reclaim)
    except AttemptMoved:
        return attempts.current_reply(project, run_id)
    except Exception:
        if returning:  # 검수 직후의 일시 장애는 끊김 판정에서 한 번 더 시도한다.
            raise
        logging.getLogger(__name__).exception("작업자를 부르지 못했다: %s", run_id)
        return pause_attempt(project, run, caller, DISPATCH_FAILURE)


def _wake(project: str, run: dict, caller: Caller, board: Board, reclaim: bool) -> dict:
    run_id, task = run["id"], run["kanban_task_id"]
    workspace = Workspace(project)
    ctx = attempts.context(caller, run)
    status = (board.card_status(task) or {}).get("status") if task else None
    current, task = dispatch_card(project, run, caller, board, status, reclaim=reclaim)
    if task != current["kanban_task_id"] or current["pending_review"]:
        with workspace.write(ctx) as tx:
            gate = approval_wait(current)
            link_task(tx, task, run_id, current["current_step"], gate["artifact_ids"] if gate else None,
                      gate["approval_ids"][0] if gate else None)
            current["kanban_task_id"] = task
    return run_reply(current)


def dispatch_card(project: str, run: dict, caller: Caller, board: Board, status: str | None, *,
                  reclaim: bool = False) -> tuple[dict, str]:
    """실행별 호출 잠금을 가진 쪽이 부른다. 칸반 호출 직전에 시작한 시도를 다시 확인한다."""
    run_id, task = run["id"], run["kanban_task_id"]
    owner = agents.find(run["agent"])
    with Workspace(project).write(attempts.context(caller, run)) as tx:
        run = run_in(tx.db, project, run_id)
    # 해제 직후 끊겼다면 이미 호출된 카드를 다시 깨우지 않고 연결만 확정한다.
    if status in (None, "done", "archived"):
        playbook = _playbook_of(run)
        if run.get("task_name"):
            playbook = replace(playbook, title=run["task_name"])
        task = board.create_card(title=f"[Haven] {playbook.title} · {run_id}",
                                 body=card_body(run_id, playbook, run["request_origin"]), assignee=owner.profile,
                                 idempotency_key=f"{run_id}-card-{run['attempt_seq']}")
    elif reclaim:
        if not board.reclaim_card(task, "Haven: 정체된 실행을 사용자가 다시 시켰다"):
            raise RunError("정체된 작업자를 다시 부르지 못했습니다.")
    elif status not in ("todo", "ready", "running") and not board.release_card(task):
        raise RunError("칸반 카드를 다시 열 수 없습니다.")
    return run, task


# ---- 사람이 누르는 것: 재개, 재시도, 건너뛰기, 취소 ----


def _waiting_for_input(run: dict) -> bool:
    return run["status"] == "waiting_human" and (run["reason"] or {}).get("kind") in INPUT_REASONS


def resume(project: str, run_id: str, board: Board | None = None, *, args: dict | None = None, caller: Caller = USER) -> dict:
    """끊긴 실행을 잇는다. 입력을 기다리는 실행은 인자를 고쳐 처음부터 다시 돌릴 수 있다(끝난 단계는 입력이 같으면 다시 돌지 않는다)."""
    run = run_in_project(project, run_id)
    agents.find(run["agent"])
    if run["status"] == "interrupted":
        with Workspace(project).write(attempts.context(caller, run)) as tx:
            current = run_in(tx.db, project, run_id)
            resume_interrupted(tx, current)
        if current["status"] in ENDED_RUN:
            return run_reply(current)
        return _kick(project, current, caller, board)
    if not _waiting_for_input(run):
        raise RunError(f"재개할 수 있는 상태가 아니다: {run['status']}")
    if run["playbook_id"] == "perf.summarize":
        if args is not None and args != run["args"]:
            raise RunError("시작한 성과 요약의 자료와 기간은 바꿀 수 없습니다.")
        return retry_step(project, run_id, board, caller=caller)
    if run["playbook_id"] == "custom.run" and args is not None and args != run["args"]:
        raise RunError("시작한 내 작업은 바꿀 수 없습니다.")
    if args is None or run["playbook_id"] == "custom.run":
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
    with Workspace(project).write(attempts.context(caller, run)) as tx:
        current = run_in(tx.db, project, run_id)
        check_revision_target(tx, playbook, args)
        reset_steps_from(tx, current, playbook, playbook.steps[0].key)
        move_run(tx, current, "retried", step=playbook.steps[0].key, args=args)
    return _kick(project, current, caller, board)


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
    run = run_in_project(project, run_id)
    stalled = is_stalled(project, run)
    if run["status"] != "waiting_human" and not stalled:
        raise RunError(f"재시도할 수 있는 상태가 아니다: {run['status']}")
    if (run["reason"] or {}).get("cancel_only"):
        raise RunError(run["reason"]["message"])
    playbook = _playbook_of(run)
    kind = (run["reason"] or {}).get("kind")
    first = playbook.steps[0].key if kind in ("approval", "changes_requested") else run["current_step"]
    step = playbook.step(first)
    local = first is None or (step is not None and step.type == "gate")
    if not local:
        try:
            agents.find(run["agent"])
        except StateError:
            if kind == "error":
                return run_reply(run)
            raise
    with Workspace(project).write(attempts.context(caller, run)) as tx:
        current = _still_stopped(tx, project, run_id)
        if kind == "approval" and playbook.id == "custom.run":
            custom_run.refresh_materials(tx, current)
        if first is not None:
            row = steps_in(tx.db, project, run_id).get(first)
            reset_steps_from(tx, current, playbook, first)
            if step.type == "judge":
                mark_step(tx, current, step, "running", attempt=1, error=(row or {}).get("error"))
        move_run(tx, current, "retried", step=first)
    if local:
        return _carry_on_logged(project, current, caller, board, recovering=True)
    return _kick(project, current, caller, board, reclaim=stalled)


def skip_step(project: str, run_id: str, board: Board | None = None, *, caller: Caller = USER) -> dict:
    """멈춘 단계를 건너뛴다. 플레이북이 `skippable` 로 선언한 단계만 된다. gate 는 건너뛸 수 없다."""
    run = run_in_project(project, run_id)
    agents.find(run["agent"])
    playbook = _playbook_of(run)
    step = playbook.step(run["current_step"])
    stalled = is_stalled(project, run)
    if not (_waiting_for_input(run) or stalled) or step is None:
        raise RunError(f"건너뛸 수 있는 상태가 아니다: {run['status']}")
    if not step.skippable or step.type == "gate":
        raise RunError(f"{step.key} 단계는 건너뛸 수 없다")
    with Workspace(project).write(attempts.context(caller, run)) as tx:
        current = _still_stopped(tx, project, run_id)
        mark_step(tx, current, step, "skipped", attempt=steps_in(tx.db, project, run_id).get(step.key, {}).get("attempt", 0))
        move_run(tx, current, "skipped", step=playbook.after(step.key))
    return _kick(project, current, caller, board, reclaim=stalled)


def cancel(project: str, run_id: str, board: Board | None = None, *, message: str | None = None, caller: Caller = USER,
           superseded: dict | None = None) -> dict | None:
    # 담당이 사라진 실행도 취소할 수 있다.
    workspace = Workspace(project)
    run = superseded or run_in_project(project, run_id)
    kind = "user"
    with workspace.write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run_id)
        if superseded is not None:
            gate = approval_wait(current)
            if (current["attempt_seq"] != run["attempt_seq"] or not gate or gate != approval_wait(run)
                    or "superseded" not in gate_statuses(tx.db, project, gate)):
                return None
            kind, message = "card_superseded", "기다리던 승인 카드가 새 카드로 대체됐다"
        open_review = _open_review(tx, current)
        if open_review is not None:  # 검수 중인 실행의 취소: 검수는 의견 없이 닫고 검수 카드도 닫는다
            review.close_line(tx, current, open_review["id"], "cancelled", "run_cancelled", message or "사용자가 취소")
        move_run(tx, current, "cancelled", step=current["current_step"],
              reason={"kind": kind, "message": message or "사용자가 취소"})
    settle_card(current, caller, board)
    if open_review is not None and open_review["task_id"] and board is not None:
        review.tidy_card(board.close_card, open_review["task_id"], "Haven 검수: 실행이 취소됐다")
    return run_reply(current)


# ---- CMO 검수의 판정과 의견 없음(6단계) ----


def _open_review(tx, run: dict) -> dict | None:
    """그 실행이 기다리는 열린 검수(실행이 reviewing 이고 사유의 review_id 가 가리키는 것)."""
    if run["status"] != "reviewing":
        return None
    wanted = (run["reason"] or {}).get("review_id")
    return next((item for item in reviews.of_run(tx.db, tx.project, run["id"]) if item["id"] == wanted and item["status"] == "open"),
                None)


ENDED = "이 검수는 이미 끝났다(판정, 의견 없음, 취소). 더 부르지 않는다"


def decide_review(project: str, review_id: str, verdict: object, comment: object, caller: Caller,
                  board: Board | None = None) -> dict:
    """검수 세션의 판정. 판정은 그 검수 카드의 작업자만 낸다(호출자가 맡은 카드가 그 검수의 카드여야 한다).
    다시 요청은 실행 하나에 REVIEW_REDO_LIMIT 번, 돌아갈 판단 단계가 있을 때만 받는다. 아니면 의견과 함께 그대로 올린다.
    승인 카드와 버전 상태는 바꾸지 않는다: 그대로 올림은 게이트를 열거나(사람이 결정) 게이트 없는 실행을 끝낸다."""
    if verdict not in ("pass", "redo"):
        raise RunError("판정은 pass(그대로 올림) 또는 redo(다시 요청)다")
    try:
        text = reviews.check_comment(comment)
    except ValueError as refused:
        raise RunError(str(refused)) from None
    with Workspace(project).read() as db:
        row = db.execute("SELECT run_id FROM review WHERE project_id=? AND id=?", (project, review_id)).fetchone()
    if row is None:
        raise RunError(f"없는 검수: {review_id}")
    run = run_in_project(project, row["run_id"])
    playbook = _playbook_of(run)
    with Workspace(project).write(caller.ctx(run)) as tx:
        current = run_in(tx.db, project, run["id"])
        found = _open_review(tx, current)
        if found is None or found["id"] != review_id:
            raise RunError(ENDED)
        if caller.worker_task is None or caller.worker_task != found["task_id"]:
            raise RunError("이 검수의 카드를 맡은 검수 세션만 판정할 수 있다")
        late = review.overdue(found)
        if late is not None:  # 한도 뒤 도착한 판정: 그 사이 조회가 없었어도 의견 없음으로 닫고 판정은 받지 않는다
            review.close_line(tx, current, review_id, "lapsed", "timeout", late)
            move_run(tx, current, "review_forwarded", step=current["current_step"])
        else:
            judge = playbook.redo_judge(current["current_step"])
            refusal = None
            if verdict == "redo" and judge is None:
                refusal = review.NO_JUDGE
            elif verdict == "redo" and reviews.redo_used(tx.db, project, run["id"]) >= review.REVIEW_REDO_LIMIT:
                refusal = review.LIMIT_REACHED
            elif verdict == "redo" and current.get("basic_checks_only") and review.review_task_snapshot(current) is None:
                refusal = review.DAMAGED_TASK
            returned = verdict == "redo" and refusal is None
            tx.emit("review.decided", {"kind": "review", "id": review_id}, detail={
                "run_id": run["id"], "verdict": verdict, "outcome": "returned" if returned else "forwarded", "comment": text,
                "refusal": refusal})
            if returned:
                reset_steps_from(tx, current, playbook, judge.key)
                mark_step(tx, current, judge, "running", attempt=1, error=review.feedback(review_id, text))
                move_run(tx, current, "review_returned", step=judge.key)
            else:
                move_run(tx, current, "review_forwarded", step=current["current_step"])
    if late is not None:
        _carry_on_logged(project, current, caller, board)
        if board is not None:
            review.tidy_card(board.close_card, found["task_id"], f"Haven 검수: 의견 없음 ({late})")
        raise RunError(ENDED)
    reply = _carry_on_logged(project, current, caller, board)  # 실행을 먼저 잇는다: 카드 정리 실패가 게이트를 막지 않는다
    if board is not None:
        review.tidy_card(board.complete_own_card, "Haven 검수: 다시 요청" if returned else "Haven 검수: 그대로 올림")
    return {**reply, "review": {"id": review_id, "verdict": verdict, "outcome": "returned" if returned else "forwarded",
                                "refusal": refusal}}


def lapse_review(project: str, run_id: str, review_id: str, kind: str, message: str, board: Board | None = None,
                 caller: Caller = Caller(actor="system")) -> dict | None:
    """검수가 끝나지 못했다: 의견 없이(까닭을 적고) 결과를 그대로 위로 올린다. 이미 끝난 검수면 None."""
    with Workspace(project).write(caller.ctx(run_in_project(project, run_id))) as tx:
        current = run_in(tx.db, project, run_id)
        found = _open_review(tx, current)
        if found is None or found["id"] != review_id:
            return None
        review.close_line(tx, current, review_id, "lapsed", kind, message)
        move_run(tx, current, "review_forwarded", step=current["current_step"])
    reply = _carry_on_logged(project, current, caller, board)
    if board is not None and found["task_id"]:
        review.tidy_card(board.close_card, found["task_id"], f"Haven 검수: 의견 없음 ({message})")
    return reply


def recover_continuation(project: str, run: dict, board: Board | None) -> dict:
    return _carry_on_logged(project, run, Caller(actor="system"), board, recovering=True)


def _carry_on_logged(project: str, run: dict, caller: Caller, board: Board | None, *, recovering: bool = False) -> dict:
    """판정은 확정됐다. 첫 호출이 끊기면 재개하고, 복구까지 실패하면 사람에게 넘긴다."""
    try:
        return _carry_on(project, run, caller, board)
    except AttemptMoved:
        return attempts.current_reply(project, run["id"])
    except StateError as error:
        return pause_attempt(project, run, caller, str(error))
    except Exception:
        logging.getLogger(__name__).exception("실행을 잇지 못했다: %s", run["id"])
        if recovering:
            return pause_attempt(project, run, caller, "작업을 잇지 못했습니다. 다시 시도하세요.")
        return attempts.current_reply(project, run["id"])


def run_in_project(project: str, run_id: str) -> dict:
    with Workspace(project).read() as db:
        return run_in(db, project, layout.check_id(run_id, "실행 ID"))


def _carry_on(project: str, run: dict, caller: Caller, board: Board | None) -> dict:
    """게이트와 완료는 여기서 처리한다. 그 사이 수정 요청을 반영했으면 새로 확정한 시도의 작업자를 부른다."""
    local = Caller(actor=caller.actor, agent=caller.agent)
    reply = drive(project, run, local, board, local_only=True)
    if reply["status"] == "running" and reply.get("type"):
        return _kick(project, run, caller, board, returning=True)
    return reply
