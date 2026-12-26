"""고정 작업 custom.run. 시작 때 고른 작업과 상위 판만 읽고 승인받을 새 판을 만든다."""
from __future__ import annotations

import json

from .. import custom_tasks
from ..browser import research
from ..connectors import access
from ..contracts import custom_result
from ..evidence import store as evidence
from ..runner.playbook import StepContext, StepFailed
from ..state import hashing, layout, log, versions
from ..state.atomic import atomic_write
from ..state.workspace import StateError, Tx, guard_path, read_regular
from . import find


class DamagedInput(StateError):
    """실행에 고정한 입력을 읽지 못해 같은 실행을 다시 시도해도 풀리지 않는다."""


def _materials(tx: Tx, task: dict) -> list[dict]:
    """같은 유형이 여럿이면 가장 최근에 만든 유효 판을 고른다. 본문은 로그에 남기지 않는다."""
    refs = []
    for kind in task["reads"]:
        row = tx.db.execute(
            "SELECT a.type, a.id artifact_id, v.version, v.content_hash FROM artifact a JOIN artifact_version v"
            " ON v.project_id=a.project_id AND v.artifact_id=a.id AND v.version=a.effective_version"
            " WHERE a.project_id=? AND a.type=? AND a.archived=0 ORDER BY v.created_at DESC, v.rowid DESC LIMIT 1",
            (tx.project, kind)).fetchone()
        if not row:
            raise StateError(f"custom.run 를 시작할 수 없다: {kind} 산출물의 유효 버전이 없다")
        refs.append(dict(row))
    return refs


def snapshot(tx: Tx, run_id: str, task: dict) -> dict:
    # 실행 생성과 같은 프로젝트 잠금 안에서 확인한다. 이름이나 판이 달라도 같은 산출물에 쓴다.
    active = tx.db.execute(
        "SELECT args_json FROM run WHERE project_id=? AND playbook_id='custom.run' AND ended_at IS NULL",
        (tx.project,))
    if any(json.loads(row["args_json"])["task_id"] == task["id"] for row in active):
        raise StateError("이 프로젝트에서 같은 작업이 진행 중입니다. 먼저 진행 중인 작업을 끝내거나 취소해 주세요.")
    refs = _materials(tx, task)
    path = layout.run_dir(tx.project, run_id) / "custom-task.json"
    guard_path(path)
    atomic_write(path, json.dumps({**task, "materials": refs}, ensure_ascii=False).encode())
    tx.on_rollback(lambda: path.unlink(missing_ok=True))
    return {"task": task["name"], "task_id": task["id"], "task_revision": task["revision"]}


def refresh_materials(tx: Tx, run: dict) -> None:
    """승인 대기에서 사람이 다시 만들 때만, 시작 판에서 고른 자료 유형의 유효 판을 다시 읽는다."""
    path = layout.run_dir(tx.project, run["id"]) / "custom-task.json"
    task, before = _read_snapshot(path, run)
    refs = _materials(tx, task)
    if refs != task["materials"]:
        atomic_write(path, json.dumps({**task, "materials": refs}, ensure_ascii=False).encode())
        tx.on_rollback(lambda: atomic_write(path, before))


def _read_snapshot(path, run: dict) -> tuple[dict, bytes]:
    try:
        raw = read_regular(path)
        task = json.loads(raw)
        fields = custom_tasks.validated_fields(task)
        if (task["id"] != run["task_id"] or task["revision"] != run["task_revision"]
                or task["name"] != run["task_name"] or any(task[k] != value for k, value in fields.items())):
            raise ValueError
        refs = task["materials"]
        if not isinstance(refs, list) or [ref["type"] for ref in refs] != task["reads"]:
            raise ValueError
        for ref in refs:
            layout.check_id(ref["artifact_id"], "산출물")
            if type(ref["version"]) is not int or not isinstance(ref["content_hash"], str):
                raise ValueError
        return task, raw
    except (StateError, ValueError, KeyError, TypeError, RecursionError):
        raise DamagedInput("시작할 때 저장한 작업 정보가 없거나 손상됐습니다. 이 실행을 취소한 뒤 채팅에서 새로 요청해 주세요.") from None


def frozen(run: dict) -> dict:
    task, _ = _read_snapshot(layout.run_dir(run["project_id"], run["id"]) / "custom-task.json", run)
    return task


def instruction(task: dict) -> str:
    return "\n\n## 내 작업 지시 (사용자가 쓴 글)\n" + task["instruction"]


def _pages(context: StepContext) -> set[str]:
    # 증거 색인은 프로젝트별이다. 실행과의 연결은 증거를 만든 로그 줄이 원본이다.
    lines, _ = log.read_from(layout.state_log_file(context.project), 0, 0)
    return {line["target"]["id"] for line in lines if line["action"] == "evidence.saved"
            and line["run_id"] == context.run_id and line["detail"]["source_type"] == "web_url"
            and line["detail"]["event"] == "saved"}


def _inputs(context: StepContext) -> dict:
    task = context.task
    materials = []
    for ref in task["materials"]:
        try:
            data, basis = versions.read_fields(context.workspace, ref["artifact_id"], ref["version"], [""])
            if basis[ref["artifact_id"] + "#"] != ref["content_hash"]:
                raise ValueError
        except (StateError, ValueError, RecursionError):
            raise DamagedInput("읽을 자료가 없거나 손상됐습니다. 이 실행을 취소하고 자료를 다시 확정한 뒤 채팅에서 새로 요청해 주세요.") from None
        materials.append({"type": ref["type"], "artifact_id": ref["artifact_id"], "version": ref["version"], "data": data})
    connector, _ = research.chosen(context.project)
    return {"sections": task["sections"], "materials": materials, "current": context.previous,
            "web_allowed": access.level(context.agent, connector) in ("read", "write"),
            "opened_pages": sorted(_pages(context))}


def _check(context: StepContext, draft: dict) -> list[dict]:
    titles = context.task["sections"]
    if [item["title"] for item in draft["sections"]] != titles:
        return [{"field": "/sections", "kind": "sections", "message": "틀의 항목을 제목과 순서 그대로 모두 채워 주세요."}]
    try:
        for item in draft["sections"]:
            item["body"].encode("utf-8")
    except UnicodeError:
        return [{"field": "/sections", "kind": "text", "message": "본문을 읽을 수 있는 글로 써 주세요."}]
    pages = _pages(context)
    if pages and not draft["sources"]:
        return [{"field": "/sources", "kind": "required", "message": "이번 실행에서 읽은 웹 페이지의 출처를 붙여 주세요."}]
    cited = {s["evidence_id"] for s in draft["sources"]}
    known = evidence.levels_of(context.project, cited) if cited else {}
    for i, source in enumerate(draft["sources"]):
        if source["section"] not in titles:
            return [{"field": f"/sources/{i}/section", "kind": "section", "message": "틀에 있는 항목 이름을 써 주세요."}]
        key = source["evidence_id"]
        if key not in pages or key not in known:
            return [{"field": f"/sources/{i}/evidence_id", "kind": "evidence_missing",
                     "message": "이번 실행에서 haven_research_open으로 읽은 페이지의 evidence_id를 써 주세요."}]
    return []


def _save(context: StepContext) -> dict:
    task, draft = context.task, context.outputs["draft"]
    # 프로젝트를 생략한 산출물 조회도 한 건만 찾도록 두 ID로 고정한다.
    aid = "art_" + hashing.sha256_hex(f"{context.project}/{task['id']}".encode())[:56]
    basis = {ref["artifact_id"] + "#": ref["content_hash"] for ref in task["materials"]}
    data = {"schema_version": 1, "playbook_version": "custom.run@" + find("custom.run").version, **draft}

    def recheck(tx):
        if problems := _check(context.in_tx(tx), draft):
            raise StepFailed("내 작업 기본 검사를 다시 확인해 주세요.", problems)

    saved = versions.save_draft(context.workspace, context.ctx, artifact_type="custom_result", artifact_id=aid,
                                data=data, title=task["name"], deps=list(basis), basis=basis, recheck=recheck)
    versions.mark_checked(context.workspace, context.ctx, aid, saved["version"])
    return {"artifact_id": aid, "version": saved["version"]}


STEPS = {
    "draft": {"inputs": _inputs, "schema": lambda context: custom_result.DRAFT, "check": _check},
    "save": {"run": _save, "reads": lambda context: context.task},
    "approve": {"cards": lambda context: [(context.outputs["save"]["artifact_id"], context.outputs["save"]["version"])]},
}
