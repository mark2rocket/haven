"""파이프라인 조회와 사용자 지침의 판 관리(부록 F)."""
from __future__ import annotations

import json
from dataclasses import asdict
from functools import cache

from fastapi import Body
from ruamel.yaml import YAML

from .. import pipeline_definitions as definitions
from .. import pipelines, settings
from ..cli.provision import packaged_skills_dir
from ..state import artifacts, projects
from ..state.workspace import StateError, Workspace
from . import as_object, error, new_router

router = new_router()


@cache
def _skills() -> dict[str, list[dict]]:
    """스킬은 플레이북을 부르는 안내다. 배포된 기본 팩의 머리말만 읽는다."""
    result = {}
    directory = packaged_skills_dir()
    if directory:
        for path in sorted(directory.glob("*/SKILL.md")):
            header = YAML(typ="safe").load(path.read_text(encoding="utf-8").split("---", 2)[1])
            meta = header["metadata"]["haven"]
            result.setdefault(meta["playbook"], []).append({
                "name": header["name"], "title": meta["title"], "description": header["description"],
            })
    return result


def _playbook(key: str) -> dict:
    book, reason = definitions.member(key)
    extra = {}
    if book.id == "custom.run":
        extra = {"available": reason is None, "unavailable_reason": reason, "basic_checks_only": True}
    return {
        **extra,
        "id": key, "title": book.title, "agent": book.agent,
        "requires": [asdict(req) for req in book.requires],
        "produces": list(book.produces),
        "steps": [
            {"key": step.key, "title": step.title, "type": step.type,
             "has_fixed_instruction": step.type == "judge" and bool(step.prompt)}
            for step in book.steps
        ],
        "uses_instructions": book.has_judge, "skills": _skills().get(key, []),
        "start": "form" if key == "lift.design" else "chat",
    }


def _recent(project: str | None, key: str, pipe: definitions.Pipeline) -> list[dict]:
    members = pipe.playbooks
    if project is None or not members:
        return []
    condition = "r.pipeline_id=?"
    params = [project, key]
    if key in definitions.DEFINITIONS:
        marks = ",".join("?" for _ in members)
        condition += f" OR (r.pipeline_id IS NULL AND r.playbook_id IN ({marks}))"
        params.extend(members)
    with Workspace(project).read() as db:
        # 이 묶음을 읽은 뒤에 고른 줄이라 기록이 있으면 정의도 읽힌다.
        rows = db.execute(
            "SELECT v.artifact_id, v.version, a.type, a.title, v.status, v.created_at, v.run_id,"
            " CASE WHEN r.playbook_id='custom.run' THEN r.args_json END task_json,"
            " r.playbook_id, r.pipeline_id, r.definition_revision, r.instruction_revision FROM artifact_version v"
            " JOIN artifact a ON a.project_id=v.project_id AND a.id=v.artifact_id"
            " JOIN run r ON r.project_id=v.project_id AND r.id=v.run_id"
            f" WHERE v.project_id=? AND ({condition}) AND a.archived=0"
            " ORDER BY v.created_at DESC, v.rowid DESC LIMIT 5", params).fetchall()
    recent = []
    for row in rows:
        item = dict(row)
        if task := item.pop("task_json"):
            info = artifacts.task_info(json.loads(task))
            item.update(info, title=info["task_name"])
        recent.append({**item, "pipeline_name": pipe.name if row["pipeline_id"] else None,
                       "pipeline_archived": pipe.archived if row["pipeline_id"] else None,
                       "pipeline_unreadable": False})
    return recent


def _view(key: str, project: str | None) -> dict:
    try:
        pipe = definitions.definition(key)
    except StateError as failure:
        if str(failure).startswith("없는 "):
            raise
        return {"id": key, "name": "읽을 수 없는 파이프라인", "description": "", "status": "없음",
                "custom": True, "definition_error": str(failure), "definition_revision": None,
                "archived": None, "definition_editable": False, "uses_instructions": False,
                "playbooks": [], "request": None, "editable": False, "max_length": settings.MAX_CUSTOM_INSTRUCTIONS,
                "current": None, "revisions": [], "recent": []}
    books = [_playbook(member) for member in pipe.playbooks]
    custom = key not in definitions.DEFINITIONS
    error = {}
    try:
        items = pipelines.history(key)
    except StateError as failure:
        items = []
        error = {"instruction_error": str(failure)}
    return {
        "id": key, "name": pipe.name, "description": pipe.description, "status": pipe.status,
        "custom": custom, "definition_revision": pipe.revision, "archived": pipe.archived,
        "definition_editable": definitions.can_write(key),
        "uses_instructions": any(b["uses_instructions"] for b in books),
        "playbooks": books, "request": pipe.request, **({"view": pipe.view} if pipe.view else {}),
        **error, "editable": not error and pipelines.editable(key), "max_length": settings.MAX_CUSTOM_INSTRUCTIONS,
        "current": {"revision": len(items), "text": items[-1]} if items and items[-1] else None,
        "revisions": list(range(len(items), 0, -1)), "recent": _recent(project, key, pipe),
    }


@router.get("/pipelines")
def list_pipelines(project: str | None = None, include_archived: bool = False):
    if project is not None:
        projects.load(project)
    rows = [_view(key, project) for key in definitions.keys()]
    return {"pipelines": [row for row in rows if include_archived or not row["archived"]],
            "can_create": definitions.can_write(),
            "limits": {"name": definitions.MAX_NAME, "description": definitions.MAX_DESCRIPTION,
                       "playbooks": definitions.MAX_PLAYBOOKS}}


@router.get("/pipelines/{pipeline_id}")
def get_pipeline(pipeline_id: str, project: str | None = None):
    if project is not None:
        projects.load(project)
    return _view(pipeline_id, project)


@router.put("/pipelines/{pipeline_id}/instructions")
def put_instruction(pipeline_id: str, body: dict = Body(...)):
    body = as_object(body)
    if "text" not in body or not set(body) <= {"text", "base_revision"}:
        raise ValueError("본문에는 text와 선택 항목 base_revision만 넣는다")
    base = body.get("base_revision")
    if "base_revision" in body and (type(base) is not int or base < 0):
        raise ValueError("base_revision은 0 이상의 정수다")
    try:
        return pipelines.save(pipeline_id, body["text"], base)
    except pipelines.Conflict as conflict:
        return error(409, str(conflict), current_revision=conflict.revision)


@router.get("/pipelines/{pipeline_id}/instructions/{revision}")
def get_instruction(pipeline_id: str, revision: int):
    items = pipelines.history(pipeline_id)
    if not 1 <= revision <= len(items):
        raise StateError("없는 내 지침 판")
    return {"revision": revision, "text": items[revision - 1]}


@router.post("/pipelines")
def create_pipeline(body: dict = Body(...)):
    return _view(definitions.create(as_object(body)), None)


def _change(key: str, body: dict, archive: bool | None = None):
    try:
        definitions.change(key, as_object(body), archive=archive)
    except definitions.Conflict as conflict:
        return error(409, str(conflict), current_revision=conflict.revision)
    return _view(key, None)


@router.put("/pipelines/{pipeline_id}")
def update_pipeline(pipeline_id: str, body: dict = Body(...)):
    return _change(pipeline_id, body)


@router.post("/pipelines/{pipeline_id}/archive")
def archive_pipeline(pipeline_id: str, body: dict = Body(...)):
    return _change(pipeline_id, body, True)


@router.post("/pipelines/{pipeline_id}/restore")
def restore_pipeline(pipeline_id: str, body: dict = Body(...)):
    return _change(pipeline_id, body, False)


@router.get("/pipelines/{pipeline_id}/definitions/{revision}")
def get_definition(pipeline_id: str, revision: int):
    pipe = definitions.definition(pipeline_id, revision)
    return {"definition_revision": pipe.revision, "name": pipe.name, "description": pipe.description,
            "archived": pipe.archived, "playbooks": list(pipe.playbooks)}
