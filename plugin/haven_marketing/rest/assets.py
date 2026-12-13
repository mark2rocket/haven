"""프로젝트별 소재 원본 업로드와 버전 조회(부록 F)."""
from fastapi import Body, Response

from .. import playbooks
from ..state import images, layout, projects, versions
from ..state.workspace import Workspace
from . import as_object, new_router

router = new_router()


@router.get("/content/catalog")
def catalog():
    return playbooks.FIXED


@router.post("/projects/{project_id}/assets/sources")
def upload(project_id: str, body: dict = Body(...)):
    projects.load(project_id)
    if set(body) != {"content_base64"}:
        raise ValueError("이미지 바이트만 받는다")
    return images.upload(project_id, as_object(body)["content_base64"])


@router.get("/projects/{project_id}/assets")
def assets(project_id: str):
    projects.load(project_id)
    items = []
    for item in versions.list_versions(Workspace(project_id)):
        if item["type"] == "asset":
            code, version = item["artifact_id"], item["version"]
            url = f"/projects/{project_id}/assets/{code}/versions/{version}/image"
            data = images.metadata(project_id, item)
            items.append({**item, "data": data, "image_url": url})
    return {"assets": items}


@router.get("/projects/{project_id}/assets/{code}/versions/{version}/image")
def download(project_id: str, code: str, version: int):
    projects.load(project_id)
    item = versions.get(Workspace(project_id), layout.check_id(code, "소재 코드"), version)
    _, raw = images.read_version(project_id, item)
    return Response(raw, media_type="image/png", headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
        "Content-Disposition": f'inline; filename="{code}-v{version}.png"',
    })
