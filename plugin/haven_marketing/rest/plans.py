"""REST: M3 가 더한 경로(부록 F의 M3 표) — CSV 가져오기, 미디어 플랜의 표 편집과 증분 반영."""
from __future__ import annotations

from fastapi import Body

from .. import imports, media_plan, performance
from ..state import projects
from . import USER, as_object, new_router

router = new_router()


@router.get("/projects/{project_id}/performance")
def get_performance(project_id: str, date_from: str | None = None, date_to: str | None = None):
    return performance.read(project_id, date_from, date_to)


@router.get("/projects/{project_id}/imports")
def list_imports(project_id: str):
    projects.load(project_id)
    return {"imports": imports.list_all(project_id), **imports.describe()}


@router.post("/projects/{project_id}/imports")
def import_file(project_id: str, body: dict = Body(...)):
    """CSV 하나를 검증하고(`dry_run` 이 아니면) 증거로 저장한다. 오류는 줄 번호·열·사유와 함께 422 로 돌아간다."""
    return imports.run(project_id, as_object(body), USER)


@router.post("/projects/{project_id}/imports/{evidence_id}/exclude")
def exclude_import(project_id: str, evidence_id: str):
    return imports.set_excluded(project_id, evidence_id, True, USER)


@router.post("/projects/{project_id}/imports/{evidence_id}/restore")
def restore_import(project_id: str, evidence_id: str):
    return imports.set_excluded(project_id, evidence_id, False, USER)


@router.post("/artifacts/{artifact_id}/revisions")
def revise(artifact_id: str, body: dict = Body(...)):
    """미디어 플랜의 표를 고치거나 증분 결과를 반영한 새 버전을 만들고 승인 카드를 올린다. 모델을 부르지 않는다."""
    return media_plan.revise(projects.owner_of("artifact", artifact_id), artifact_id, as_object(body), USER)
