"""REST: M3 가 더한 경로(부록 F의 M3 표) — CSV 가져오기."""
from __future__ import annotations

from fastapi import Body

from .. import imports
from ..state import projects
from . import USER, as_object, new_router

router = new_router()


@router.get("/projects/{project_id}/imports")
def list_imports(project_id: str):
    projects.load(project_id)
    return {"imports": imports.list_all(project_id), **imports.describe()}


@router.post("/projects/{project_id}/imports")
def import_file(project_id: str, body: dict = Body(...)):
    """CSV 하나를 검증하고(`dry_run` 이 아니면) 증거로 저장한다. 오류는 줄 번호·열·사유와 함께 422 로 돌아간다."""
    return imports.run(project_id, as_object(body), USER)
