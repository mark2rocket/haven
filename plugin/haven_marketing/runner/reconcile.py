"""끊김 판정(부록 C.1·C.4): 끝나지 않은 실행을 칸반·승인 카드와 맞춰 본다. 인박스와 실행을 읽는 쪽이 부른다."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from .. import playbooks, settings
from ..state import layout, lock, projects, reviews
from ..state.log import LogCorrupt
from ..state.transitions import RUN_TRANSITIONS
from ..state.workspace import AttemptMoved, StateError, Workspace
from . import attempts, review
from .controls import DISPATCH_FAILURE, cancel, dispatch_card, lapse_review, pause_attempt, recover_continuation, sync_gate
from .records import Board, Caller, approval_wait, gate_statuses, link_task, list_runs, move_run, run_in, run_reply, stall_in

log = logging.getLogger("haven_marketing")

# 카드 없는 실행의 끊김과 작업자 없는 판단 단계의 복구를 정하는 기척 한도(부록 C.4).
NO_PROGRESS = timedelta(minutes=10)
# 판정·결정·재시도 뒤 진행이나 작업자 호출이 없으면 끊긴 것으로 보고 다시 잇는다.
CONTINUATION_GRACE = timedelta(seconds=60)


def reconcile(board: Board | None = None, *, now: datetime | None = None) -> list[dict]:
    """끝나지 않은 실행을 칸반·승인 카드와 맞춰 본다(부록 C.1·C.4). 바뀐 실행들을 돌려준다.

    - 카드가 사유 없는 `blocked`: 작업자가 종료 도구 없이 끝나기를 반복해 Hermes가 포기했다 → `interrupted`.
    - 판단 단계에서 작업 카드가 10분 넘게 일할 수 없다 → 한 번 다시 부른 뒤 실패하면 사람에게 넘긴다.
    - 그 밖에 카드가 실행 밖에서 닫혔거나 없어졌다 → `interrupted`.
    - 카드 없는 실행이 `running` 에서 오래 움직이지 않는다(돌리던 프로세스가 죽었다) → `interrupted`.
    - 기다리던 승인 카드가 다른 실행의 새 카드로 대체됐다 → `cancelled`.
    - 카드가 `running` 인 실행이 단계 유형의 임계치 넘게 기척이 없다 → 정체: 한 번 다시 시키고, 그래도 그대로면 인박스 `stalled`.
    """
    now = now or datetime.now(timezone.utc)
    changed: list[dict] = []
    for meta in projects.list_all():
        try:
            changed += _reconcile_project(meta["slug"], board, now)
        except (LogCorrupt, StateError):
            # 한 프로젝트의 깨진 로그가 다른 프로젝트의 판정(과 그것을 부르는 인박스)을 막지 않게 한다. 그 프로젝트를 읽는 쪽이 오류를 보인다.
            log.exception("끊김 판정을 건너뛴다: 프로젝트 %s 를 읽을 수 없다", meta["slug"])
    return changed


def review_clock(board: Board | None, now: datetime | None = None) -> list[dict]:
    """검수 한도와 미완료 잇기, 고립된 판단 단계를 본다(열린 앱의 이벤트 연결이 몇 초마다 부른다). 화면이 아무것도 읽지 않아도 한도 뒤 결과가 위로 올라가고,
    그때 생긴 로그 줄이 이벤트로 나가 화면이 다시 읽는다. 다른 끊김 판정은 하지 않는다."""
    changed: list[dict] = []
    observed = now or datetime.now(timezone.utc)
    for meta in projects.list_all():
        try:
            runs = list_runs(meta["slug"], active_only=True)
        except Exception:  # 한 프로젝트의 오류가 이벤트 연결이나 다른 프로젝트를 막지 않는다
            log.exception("검수 한도를 재지 못했다: 프로젝트 %s", meta["slug"])
            continue
        for run in runs:
            try:
                if run["pending_review"]:
                    changed += _reconcile_run(meta["slug"], run, board, observed)
                elif run["status"] == "reviewing":
                    if (lapsed := _review_lapse(meta["slug"], run, board, now)) is not None:
                        changed.append(lapsed)
                elif result := _rescue_judge(meta["slug"], run, board, observed):
                    changed.append(result)
            except Exception:  # 한 검수의 오류가 다른 검수를 막지 않는다
                log.exception("검수 한도를 재지 못했다: 실행 %s", run["id"])
    return changed


def _reconcile_project(project: str, board: Board | None, now: datetime) -> list[dict]:
    changed = []
    for run in list_runs(project, active_only=True):
        try:
            changed += _reconcile_run(project, run, board, now)
        except LogCorrupt:
            raise
        except Exception:  # 한 실행의 오류(칸반 장애 등)가 같은 프로젝트의 다른 실행과 읽기를 막지 않는다
            log.exception("끊김 판정을 건너뛴다: 실행 %s", run["id"])
    return changed


def _reconcile_run(project: str, run: dict, board: Board | None, now: datetime) -> list[dict]:
    found: list[dict] = []
    system = Caller(actor="system")
    if run["status"] == "reviewing":
        lapsed = _review_lapse(project, run, board, now)
        if lapsed is not None:
            found.append(lapsed)
        return found
    if run["pending_review"]:  # 판정 뒤 진행·호출 기록이 없는 시도만 복구한다.
        if now - datetime.fromisoformat(run["updated_at"]) > CONTINUATION_GRACE:
            found.append(recover_continuation(project, run, board))
        return found
    if gate := approval_wait(run):
        with Workspace(project).read() as db:
            statuses = gate_statuses(db, project, gate)
        if "superseded" in statuses:
            if result := cancel(project, run["id"], board, caller=system, superseded=run):
                found.append(result)
            return found
        if run["status"] == "waiting_human" and ("rejected" in statuses or statuses == {"approved"}):
            found.append(sync_gate(project, run, board, system))
            return found
    if result := _rescue_judge(project, run, board, now):
        return [result]
    reason = _lost(project, run, board, now)
    if reason is None:
        stalled = _stall(project, run, board, now)
        if stalled is not None:
            found.append(stalled)
        return found
    with Workspace(project).write(system.ctx(run)) as tx:
        current = run_in(tx.db, project, run["id"])
        if current["attempt_seq"] != run["attempt_seq"]:
            return found
        if current["status"] in RUN_TRANSITIONS["interrupted"][0]:
            if gate := approval_wait(current):
                reason["approval"] = gate
            move_run(tx, current, "interrupted", step=current["current_step"], reason=reason)
            found.append(run_reply(current))
    return found


def _review_lapse(project: str, run: dict, board: Board | None, now: datetime | None) -> dict | None:
    """검수가 끝나지 못한 실행(6단계): 검수 카드가 포기·닫힘이거나 한도(settings.review_seconds)를 넘겼으면 의견 없이 위로 올린다.
    한도는 REST 의 인박스·작업 보드·실행 상세 읽기와 이벤트 연결(열린 앱)이 재고, 판정이 들어올 때도 잰다. 검수가 사람을 막지 않게 하는 것이 목적이다."""
    wanted = (run["reason"] or {}).get("review_id")
    with Workspace(project).read() as db:
        found = next((item for item in reviews.of_run(db, project, run["id"]) if item["id"] == wanted and item["status"] == "open"), None)
    if found is None:
        return None
    lapse = None
    if (late := review.overdue(found, now)) is not None:  # 한도는 카드 조회 없이 판정한다(칸반 장애가 사람을 막지 않게)
        lapse = ("timeout", late)
    elif board is not None and found["task_id"]:
        try:
            card = board.card_status(found["task_id"])
        except Exception:
            log.exception("검수 카드를 읽지 못했다: %s (한도가 지나면 의견 없이 올린다)", found["task_id"])
            return None
        if card is None or card["status"] in ("done", "archived"):
            lapse = ("card_closed", "검수 카드가 판정 없이 닫혔다")
        elif card["status"] == "blocked" and not card.get("block_kind"):
            lapse = ("worker_gave_up", "검수 작업자가 판정을 내지 못하고 끝나기를 반복했다")
    if lapse is None:
        return None
    return lapse_review(project, run["id"], found["id"], *lapse, board=board)


def _lost(project: str, run: dict, board: Board | None, now: datetime) -> dict | None:
    if run["status"] == "interrupted" or (run["reason"] or {}).get("kind") == "error":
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
    if card is None and _linked_judge(run):
        return None  # 사라진 판단 카드는 기척 한도 뒤 다시 건다.
    if card is None or card["status"] in ("done", "archived"):
        return {"kind": "card_closed", "message": "칸반 카드가 Haven 실행 밖에서 닫혔다. 재개하면 새 카드로 잇는다."}
    if card["status"] == "blocked" and not card.get("block_kind") and run["status"] in ("queued", "running"):
        return {"kind": "worker_gave_up",
                "message": "작업자가 단계를 진행하지 못하고 끝나기를 반복했다. 재개하면 현재 단계부터 잇는다."}
    return None


def _silence(run: dict, card: dict, now: datetime) -> timedelta:
    """마지막 기척부터 지난 시간. 기척: 그 실행이 실린 로그 줄, Hermes 카드의 하트비트, 작업자가 카드를 잡은 때(부록 C.1)."""
    seen = [stamp for stamp in (run["active_at"], run["updated_at"], card.get("heartbeat_at"), card.get("claimed_at")) if stamp]
    return now - max(datetime.fromisoformat(stamp) for stamp in seen)


def _linked_judge(run: dict) -> bool:
    if run["status"] != "running" or not run["kanban_task_id"]:
        return False
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    return step is not None and step.type == "judge"


def _needs_worker(card: dict) -> bool:
    # 정체 중인 작업자와 명시적 종료·포기는 원래 규칙이 맡는다.
    status = card.get("status")
    return status not in ("ready", "running", "done", "archived") and not (status == "blocked" and not card.get("block_kind"))


def _rescue_judge(project: str, run: dict, board: Board | None, now: datetime) -> dict | None:
    """호출 기록이 사라져도 판단 단계에 작업자가 없으면 기존 정체 예산으로 한 번만 다시 부른다."""
    if board is None or _silence(run, {}, now) <= NO_PROGRESS or not _linked_judge(run):
        return None
    rid, task = run["id"], run["kanban_task_id"]
    if not _needs_worker(board.card_status(task) or {}):
        return None
    system = Caller(actor="system")
    workspace = Workspace(project)
    ctx = attempts.context(system, run)
    with lock.locked(layout.run_dir(project, rid), wait=False) as claimed:
        if not claimed:
            return None
        card = board.card_status(task) or {}
        if not _needs_worker(card):
            return None
        try:
            with workspace.write(ctx) as tx:
                current = run_in(tx.db, project, rid)
                stall = stall_in(tx.db, project, rid)
                if (_silence(current, card, now) <= NO_PROGRESS or (stall and stall["stall_retry_done"])
                        or any(item["status"] == "open" for item in reviews.of_run(tx.db, project, rid))):
                    return None
            if stall:
                return pause_attempt(project, run, system, "다시 부른 작업자가 판단 단계를 진행하지 못했습니다. 다시 시도하세요.")
            task, working = _redispatch(project, current, system, board, card)
            with workspace.write(ctx) as tx:
                if task != current["kanban_task_id"]:
                    link_task(tx, task, rid, current["current_step"])
                    current["kanban_task_id"] = task
                if not working:
                    step = current["current_step"]
                    move_run(tx, current, "input_needed", step=step, reason={
                        "kind": "error", "step": step, "message": DISPATCH_FAILURE})
                    return run_reply(current)
                _record_stall(tx, current, "judge", int(NO_PROGRESS.total_seconds()), None)
            return run_reply(current)
        except AttemptMoved:
            return None
        except Exception:
            log.exception("고립된 판단 단계의 작업자를 부르지 못했다: %s", rid)
            return pause_attempt(project, run, system, DISPATCH_FAILURE)


def _redispatch(project: str, run: dict, caller: Caller, board: Board, card: dict) -> tuple[str, bool]:
    """해제 응답을 잃거나 성공 뒤 다시 막힐 수 있어 실제 카드로 확인한다."""
    task = run["kanban_task_id"]
    try:
        _, task = dispatch_card(project, run, caller, board, card.get("status"))
    except AttemptMoved:
        raise
    except Exception:
        log.exception("판단 단계의 작업자 호출 응답을 받지 못했다: %s", run["id"])
    return task, (board.card_status(task) or {}).get("status") in ("ready", "running")


def _record_stall(tx, run: dict, step_type: str, threshold: int, previous: dict | None) -> None:
    tx.emit("task.stalled", {"kind": "task", "id": run["kanban_task_id"]}, detail={
        "run_id": run["id"], "stage": run["current_step"], "step_type": step_type, "threshold_seconds": threshold,
        "stalled_since": previous["stalled_since"] if previous else tx.ts, "stall_retry_done": previous is not None})


def _stall(project: str, run: dict, board: Board | None, now: datetime) -> dict | None:
    """정체 판정(부록 C.1). 처음 걸리면 기록하고 한 번 다시 시킨다. 다시 시킨 뒤에도 걸리면 사람에게 넘긴다(인박스 `stalled`)."""
    task_id = run["kanban_task_id"]
    playbook = playbooks.find(run["playbook_id"])
    step = playbook.step(run["current_step"]) if playbook else None
    if run["status"] != "running" or task_id is None or board is None or step is None or step.type == "gate":
        return None
    card = board.card_status(task_id)
    if card is None or card["status"] != "running":
        return None
    threshold = settings.stall_seconds()[step.type]
    if _silence(run, card, now) <= timedelta(seconds=threshold):
        return None
    with Workspace(project).write(Caller(actor="system").ctx(run)) as tx:
        # 잠금 안에서 다시 본다: 그 사이에 단계가 넘어갔거나 기척이 있었으면 정체가 아니다.
        current = run_in(tx.db, project, run["id"])
        stall = stall_in(tx.db, project, run["id"])
        card = board.card_status(task_id)
        if card is None or card["status"] != "running" or current["attempt_seq"] != run["attempt_seq"]:
            return None
        if (current["status"] != "running" or current["current_step"] != step.key or (stall and stall["stall_retry_done"])
                or _silence(current, card, now) <= timedelta(seconds=threshold)):
            return None
        _record_stall(tx, current, step.type, threshold, stall)
    handed_over = stall is not None
    if stall is None:
        try:
            reclaimed = board.reclaim_card(task_id, f"Haven: {step.key} 단계가 {threshold}초 넘게 응답이 없어 다시 시킨다")
        except Exception:
            log.exception("정체 재시도: 카드를 다시 줄 세우지 못했다 (%s)", task_id)
            reclaimed = False
        if not reclaimed:
            # 다시 시키지 못했으면 재시도를 기다릴 것이 없다. 바로 사람에게 넘긴다(인박스 `stalled`).
            with Workspace(project).write(Caller(actor="system").ctx(run)) as tx:
                recorded = stall_in(tx.db, project, run["id"])
                if recorded is not None and not recorded["stall_retry_done"]:
                    _record_stall(tx, run, step.type, threshold, recorded)
            handed_over = True
    return run_reply(current, stalled={"step": step.key, "retried": handed_over})
