"""REST: 증거와 스냅샷 읽기, 확인함, 신뢰 지표(부록 F의 M2 표, PRD §7.1)."""
from __future__ import annotations

from fastapi.responses import Response

from ..evidence import claims, store
from ..state import layout, projects
from ..state.workspace import StateError
from . import USER, new_router

router = new_router()


@router.get("/projects/{project_id}/evidence")
def list_evidence(project_id: str):
    projects.load(project_id)
    return {"evidence": store.list_all(project_id)}


@router.get("/projects/{project_id}/trust")
def get_trust(project_id: str):
    projects.load(project_id)
    return claims.trust(project_id)


@router.get("/evidence/{evidence_id}")
def get_evidence(evidence_id: str):
    project = projects.owner_of("evidence", evidence_id)
    return {**store.get(project, evidence_id), "cited_by": claims.cited_by(project, evidence_id)}


@router.post("/evidence/{evidence_id}/confirm")
def confirm_evidence(evidence_id: str):
    """사용자의 "확인함"(L3)."""
    return store.confirm(projects.owner_of("evidence", evidence_id), USER, evidence_id)


def _file(evidence_id: str, name: str, media: str) -> Response:
    project = projects.owner_of("evidence", evidence_id)
    path = layout.evidence_dir(project, evidence_id) / name
    if not path.is_file():
        raise StateError(f"없는 파일: 증거 {evidence_id} 의 {name}")
    # 남의 페이지에서 온 내용이다: 브라우저가 이 출처의 문서로 열거나 형식을 짐작하지 못하게 한다.
    return Response(path.read_bytes(), media_type=media, headers={
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox; default-src 'none'",
        "Content-Disposition": f'attachment; filename="{evidence_id}-{name}"'})


@router.get("/evidence/{evidence_id}/snapshot")
def get_snapshot(evidence_id: str):
    """저장한 원문 HTML. 글(`text/plain`)로 내려 준다: 화면이 문서로 그리지 않는다."""
    return _file(evidence_id, "snapshot.html", "text/plain; charset=utf-8")


@router.get("/evidence/{evidence_id}/screenshot")
def get_screenshot(evidence_id: str):
    return _file(evidence_id, "screenshot.png", "image/png")
