"""파이프라인 조회와 사용자 지침의 판 관리(부록 F)."""
from __future__ import annotations

from functools import cache

from fastapi import Body
from ruamel.yaml import YAML

from .. import pipelines, playbooks, settings
from ..cli.provision import packaged_skills_dir
from ..state import projects
from ..state.workspace import StateError, Workspace
from . import as_object, new_router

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
    book = playbooks.find(key)
    return {
        "id": key, "title": book.title, "agent": book.agent,
        "steps": [
            {"key": step.key, "title": step.title, "type": step.type,
             "has_fixed_instruction": step.type == "judge" and bool(step.prompt)}
            for step in book.steps
        ],
        "uses_instructions": book.has_judge, "skills": _skills().get(key, []),
        "start": "form" if key == "lift.design" else "chat",
    }


def _recent(project: str | None, members: tuple[str, ...]) -> list[dict]:
    if project is None or not members:
        return []
    marks = ",".join("?" for _ in members)
    with Workspace(project).read() as db:
        return [dict(row) for row in db.execute(
            "SELECT v.artifact_id, v.version, a.type, a.title, v.status, v.created_at, v.run_id,"
            " r.playbook_id, r.pipeline_id, r.instruction_revision FROM artifact_version v"
            " JOIN artifact a ON a.project_id=v.project_id AND a.id=v.artifact_id"
            " JOIN run r ON r.project_id=v.project_id AND r.id=v.run_id"
            f" WHERE v.project_id=? AND r.playbook_id IN ({marks}) AND a.archived=0"
            " ORDER BY v.created_at DESC, v.rowid DESC LIMIT 5", (project, *members))]


def _view(key: str, project: str | None) -> dict:
    pipe = pipelines.definition(key)
    error = {}
    try:
        items = pipelines.history(key)
    except StateError as failure:
        items = []
        error = {"instruction_error": str(failure)}
    return {
        "id": key, "name": pipe.name, "description": pipe.description, "status": pipe.status,
        "playbooks": [_playbook(member) for member in pipe.playbooks], "request": pipe.request,
        **error, "editable": not error and pipelines.editable(key), "max_length": settings.MAX_CUSTOM_INSTRUCTIONS,
        "current": {"revision": len(items), "text": items[-1]} if items and items[-1] else None,
        "revisions": list(range(len(items), 0, -1)), "recent": _recent(project, pipe.playbooks),
    }


@router.get("/pipelines")
def list_pipelines(project: str | None = None):
    if project is not None:
        projects.load(project)
    return {"pipelines": [_view(key, project) for key in pipelines.DEFINITIONS]}


@router.get("/pipelines/{pipeline_id}")
def get_pipeline(pipeline_id: str, project: str | None = None):
    if project is not None:
        projects.load(project)
    return _view(pipeline_id, project)


@router.put("/pipelines/{pipeline_id}/instructions")
def put_instruction(pipeline_id: str, body: dict = Body(...)):
    body = as_object(body)
    if set(body) != {"text"}:
        raise ValueError("본문에는 text 하나만 넣는다")
    return pipelines.save(pipeline_id, body["text"])


@router.get("/pipelines/{pipeline_id}/instructions/{revision}")
def get_instruction(pipeline_id: str, revision: int):
    items = pipelines.history(pipeline_id)
    if not 1 <= revision <= len(items):
        raise StateError("없는 내 지침 판")
    return {"revision": revision, "text": items[revision - 1]}
