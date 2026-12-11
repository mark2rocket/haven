"""M0 실행 결합 PoC 실행기.

확인하려는 것(PRD §3.2): 실행 상태는 Haven이 파일로 쥐고, Hermes 칸반 작업자는 `haven_next` /
`haven_submit` 만 부른다. 작업자 세션이 바뀌어도(막힘을 풀면 새 세션이 뜬다) 현재 단계는 여기서 나온다.

실제 실행기(재시도 예산 전체, 재개, 정체 감지, 상태 로그)는 M1에서 들어오고 이 파일을 대체한다.
파일 모양(run.json, steps/<step_key>.json)과 필드 이름은 부록 A·B를 따른다.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from ..playbooks.poc import PLAYBOOKS
from ..state import layout
from ..state.atomic import atomic_write

JUDGE_RETRY_BUDGET = 2  # 부록 C.4: judge 검사 위반은 위반 내용을 돌려 2회 자동 재시도
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class Board(Protocol):
    """실행기가 칸반에 대해 쓰는 동작. 실제 구현은 hermes_host.KanbanBoard."""

    def create_card(self, *, title: str, body: str, assignee: str, idempotency_key: str) -> str: ...
    def card_status(self, task_id: str) -> dict | None: ...
    def release_card(self, task_id: str) -> bool: ...
    def block_own_card(self, reason: str) -> None: ...  # 안 되면 예외
    def complete_own_card(self, summary: str) -> None: ...  # 안 되면 예외


class RunError(Exception):
    """도구 호출자에게 그대로 돌려줄 거부 사유."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _check_slug(value: str, what: str) -> str:
    if not isinstance(value, str) or not _SLUG.match(value):
        raise RunError(f"{what} 형식이 맞지 않는다: {value!r}")
    return value


def _write(path: Path, data: dict) -> None:
    atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _run_file(project: str, run_id: str) -> Path:
    return layout.run_dir(project, run_id) / "run.json"


def _step_file(run: dict, step_key: str) -> Path:
    return layout.run_dir(run["project_id"], run["id"]) / "steps" / f"{step_key}.json"


def load_run(project: str, run_id: str) -> dict:
    path = _run_file(_check_slug(project, "프로젝트"), _check_slug(run_id, "실행 ID"))
    if not path.is_file():
        raise RunError(f"실행이 없다: {project}/{run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_run(run: dict) -> None:
    _write(_run_file(run["project_id"], run["id"]), run)


def _load_step(run: dict, step: dict) -> dict:
    path = _step_file(run, step["key"])
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "run_id": run["id"],
        "step_key": step["key"],
        "type": step["type"],
        "status": "pending",
        "agent": PLAYBOOKS[run["playbook_id"]]["agent"],
        "attempt": 0,
        "error": None,
        "output": None,
        "poc_probes": [],
    }


def _save_step(run: dict, step_state: dict, probe: dict | None) -> None:
    if probe is not None:
        step_state["poc_probes"].append(probe)
    _write(_step_file(run, step_state["step_key"]), step_state)


def _steps(run: dict) -> list[dict]:
    return PLAYBOOKS[run["playbook_id"]]["steps"]


def _current(run: dict) -> dict | None:
    return next((step for step in _steps(run) if step["key"] == run["current_step"]), None)


def _advance(run: dict) -> None:
    keys = [step["key"] for step in _steps(run)]
    position = keys.index(run["current_step"]) + 1
    run["current_step"] = keys[position] if position < len(keys) else None


def find_run_by_task(task_id: str) -> dict | None:
    """칸반 카드 ID로 실행을 찾는다. PoC라서 파일을 훑는다(M1은 인덱스 DB)."""
    for path in (layout.haven_home() / "workspaces").glob("*/runs/*/run.json"):
        run = json.loads(path.read_text(encoding="utf-8"))
        if run.get("kanban_task_id") == task_id:
            return run
    return None


def start_run(playbook_id: str, args: dict, project: str, assignee_profile: str, board: Board) -> dict:
    if playbook_id not in PLAYBOOKS:
        raise RunError(f"없는 플레이북: {playbook_id}. 쓸 수 있는 것: {', '.join(sorted(PLAYBOOKS))}")
    playbook = PLAYBOOKS[playbook_id]
    run = {
        "id": f"run_{uuid.uuid4().hex[:12]}",
        "project_id": _check_slug(project, "프로젝트"),
        "playbook_id": playbook_id,
        "playbook_version": playbook["version"],
        "args_json": args,
        "origin": "user",
        "status": "queued",
        "current_step": playbook["steps"][0]["key"],
        "kanban_task_id": None,
        "started_at": _now(),
        "ended_at": None,
    }
    _save_run(run)
    run["kanban_task_id"] = board.create_card(
        title=f"[Haven] {playbook_id} · {run['id']}",
        body=(
            f"Haven 실행 {run['id']} 의 작업 카드다.\n"
            "1. `haven_next` 를 불러 현재 단계의 지시를 받는다.\n"
            "2. 지시가 judge 단계면 결과를 `haven_submit` 으로 낸다.\n"
            "3. 응답의 status 가 waiting_human 이나 succeeded 면 더 부르지 말고 끝낸다.\n"
            "카드 상태는 Haven이 바꾼다. kanban_complete / kanban_block 을 직접 부르지 않는다."
        ),
        assignee=assignee_profile,
        idempotency_key=run["id"],
    )
    _save_run(run)
    return run


def next_step(run: dict, board: Board, probe: dict | None = None) -> dict:
    """현재 단계의 지시를 돌려준다. 게이트에 닿으면 카드를 막고, 단계가 끝났으면 카드를 끝낸다."""
    if run["status"] in ("succeeded", "failed", "cancelled"):
        if run["status"] == "succeeded" and (board.card_status(run["kanban_task_id"]) or {}).get("status") != "done":
            # 지난번에 실행은 끝났는데 카드를 끝내지 못했다. 다시 끝낸다.
            _sync_card(board.complete_own_card, f"Haven 실행 {run['id']} 완료")
        return {"status": run["status"], "message": "끝난 실행이다. 더 할 일이 없다."}
    while True:
        step = _current(run)
        if step is None:
            run.update(status="succeeded", ended_at=_now())
            _save_run(run)
            _sync_card(board.complete_own_card, f"Haven 실행 {run['id']} 완료")
            return {"status": "succeeded", "message": "모든 단계가 끝났다. 더 할 일이 없다."}
        step_state = _load_step(run, step)
        if step["type"] == "gate" and step_state["status"] == "succeeded":
            _advance(run)  # 승인된 게이트는 지나간다
            _save_run(run)
            continue
        break

    if step["type"] == "gate":
        step_state["status"] = "running"
        _save_step(run, step_state, probe)
        run["status"] = "waiting_human"
        _save_run(run)
        _sync_card(board.block_own_card, f"Haven 실행 {run['id']}: '{step['key']}' 단계가 사람의 확인을 기다린다")
        return {"status": "waiting_human", "step_key": step["key"], "message": "사람의 확인을 기다린다. 지금 멈춘다."}

    step_state["status"] = "running"
    step_state["attempt"] = max(step_state["attempt"], 1)
    _save_step(run, step_state, probe)
    run["status"] = "running"
    _save_run(run)
    return {
        "status": "running",
        "step_key": step["key"],
        "type": step["type"],
        "instruction": step["instruction"],
        "schema": step["schema"],
        "attempt": step_state["attempt"],
    }


def submit(run: dict, result: object, board: Board, probe: dict | None = None) -> dict:
    """현재 judge 단계의 결과를 받는다. 다른 단계의 결과는 받지 않으므로 순서를 건너뛸 수 없다."""
    import jsonschema

    step = _current(run)
    if run["status"] != "running" or step is None or step["type"] != "judge":
        raise RunError("지금은 결과를 낼 단계가 아니다. `haven_next` 로 현재 단계를 확인한다.")
    step_state = _load_step(run, step)
    if step_state["status"] != "running":
        raise RunError("먼저 `haven_next` 로 이 단계의 지시를 받는다.")

    violations = [error.message for error in jsonschema.Draft202012Validator(step["schema"]).iter_errors(result)]
    if violations:
        step_state["error"] = "; ".join(violations)
        if step_state["attempt"] > JUDGE_RETRY_BUDGET:
            step_state["status"] = "failed"
            _save_step(run, step_state, probe)
            run["status"] = "waiting_human"
            _save_run(run)
            _sync_card(board.block_own_card, f"Haven 실행 {run['id']}: '{step['key']}' 단계가 검사를 통과하지 못했다")
            return {"status": "waiting_human", "violations": violations, "message": "재시도를 다 썼다. 지금 멈춘다."}
        step_state["attempt"] += 1
        _save_step(run, step_state, probe)
        return {"status": "rejected", "violations": violations, "attempt": step_state["attempt"]}

    step_state.update(status="succeeded", output=result, error=None)
    _save_step(run, step_state, probe)
    _advance(run)
    _save_run(run)
    return next_step(run, board, probe)


def approve_gate(project: str, run_id: str, board: Board) -> dict:
    """사람이 게이트를 승인했다. 단계를 통과시키고 카드를 풀어 작업자가 이어 가게 한다."""
    run = load_run(project, run_id)
    step = _current(run)
    if run["status"] != "waiting_human" or step is None or step["type"] != "gate":
        raise RunError(f"승인을 기다리는 실행이 아니다 (status={run['status']}, step={run['current_step']})")
    # 카드를 먼저 푼다. 풀리지 않았는데 실행만 넘기면 아무도 이어 가지 않는 실행이 남는다.
    released = board.release_card(run["kanban_task_id"])
    card = board.card_status(run["kanban_task_id"])
    if not released and (card or {}).get("status") not in ("todo", "ready", "running"):
        raise RunError(f"칸반 카드를 풀지 못해 승인을 반영하지 않았다 (카드 상태: {(card or {}).get('status')})")
    step_state = _load_step(run, step)
    step_state["status"] = "succeeded"
    _save_step(run, step_state, None)
    _advance(run)
    run["status"] = "running"
    _save_run(run)
    return {"run_id": run["id"], "status": run["status"], "released": released, "card": card}


def probe(profile: str, session_id: object, process_facts: dict) -> dict:
    """PoC 관찰용: 이 도구 호출이 어느 프로세스·프로필·세션에서 실행됐는지.
    process_facts 는 Hermes가 프로세스에 준 환경이다(hermes_host.worker_process_facts)."""
    return {"at": _now(), "profile": profile, "session_id": session_id, **process_facts, "haven_home": str(layout.haven_home())}


def _sync_card(change, text: str) -> None:
    """Haven 실행 상태를 저장한 뒤 칸반 카드를 맞춘다. 카드가 안 바뀌면 숨기지 않고 알린다.
    실행 상태는 그대로 둔다(판정의 원본은 Haven 실행 상태다). 다음 `haven_next` 가 다시 맞춘다."""
    try:
        change(text)
    except Exception as error:  # 보드 구현이 던지는 예외 종류에 기대지 않는다
        raise RunError(f"Haven 실행 상태는 기록했지만 칸반 카드를 바꾸지 못했다: {error}") from error


def changed_runs(since_ns: int) -> tuple[int, list[dict]]:
    """since_ns 뒤에 바뀐 실행들. `WS /events` 골격이 폴링한다(작업자는 다른 프로세스에서 돌 수 있다)."""
    newest = since_ns
    changed = []
    for path in (layout.haven_home() / "workspaces").glob("*/runs/*/run.json"):
        try:
            modified = path.stat().st_mtime_ns
            if modified <= since_ns:
                continue
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # 쓰는 도중이면 다음 폴링에서 다시 본다
        newest = max(newest, modified)
        changed.append(run)
    return newest, changed


def now_ns() -> int:
    return time.time_ns()
