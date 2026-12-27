"""Haven REST·이벤트 API. Hermes가 `/api/plugins/haven-marketing/` 아래에 올린다(부록 F).

HTTP 인증은 Hermes가 한다(대시보드 세션 토큰 또는 게이트웨이 1회용 티켓). 이 파일에는 인증 코드가 없다.
WebSocket 은 Hermes의 HTTP 미들웨어를 거치지 않으므로 연결할 때 직접 확인한다.

여기서 하는 쓰기는 전부 사람이 화면에서 한 일이다(`actor=user`). 승인·수정 요청은 이 길로만 들어온다.
라우트와 페이로드는 부록 F의 표가 원본이고 plugin/tests/test_rest_api.py 가 대조한다.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

from fastapi import Body, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

_PLUGIN_DIR = str(Path(__file__).resolve().parent.parent)
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

from haven_marketing import (  # noqa: E402
    PLUGIN_NAME, compat, enums, event_stream, exports, folders, hermes_host, manifest, playbooks, rest, settings,
)
from haven_marketing.approvals import cards, drift  # noqa: E402
from haven_marketing.contracts import artifact_types, changes  # noqa: E402
from haven_marketing.evidence import claims  # noqa: E402
from haven_marketing.roster import load_roster  # noqa: E402
from haven_marketing.rest import agents as rest_agents  # noqa: E402
from haven_marketing.rest import assets as rest_assets  # noqa: E402
from haven_marketing.rest import config as rest_config  # noqa: E402
from haven_marketing.rest import connectors as rest_connectors  # noqa: E402
from haven_marketing.rest import custom_tasks as rest_tasks  # noqa: E402
from haven_marketing.rest import evidence as rest_evidence  # noqa: E402
from haven_marketing.rest import instructions as rest_instructions  # noqa: E402
from haven_marketing.rest import pipelines as rest_pipelines  # noqa: E402
from haven_marketing.rest import plans as rest_plans  # noqa: E402
from haven_marketing.rest import workboard as rest_workboard  # noqa: E402
from haven_marketing.runner import controls, engine, inbox, threads  # noqa: E402
from haven_marketing.runner.reconcile import reconcile, review_clock  # noqa: E402
from haven_marketing.state import artifacts, layout, projects, versions  # noqa: E402
from haven_marketing.state.workspace import Ctx, Workspace, guard_path  # noqa: E402

USER = rest.USER

logger = logging.getLogger("haven_marketing")

EVENT_POLL_SECONDS = 1.0
REVIEW_CLOCK_SECONDS = 5.0
WS_POLICY_VIOLATION = 1008
folder_startup = folders.startup(watch=True)
router = rest.new_router()
for _part in (rest_agents, rest_assets, rest_config, rest_connectors, rest_evidence, rest_instructions, rest_pipelines, rest_plans, rest_tasks, rest_workboard):  # 묶음별 모듈의 경로
    router.include_router(_part.router)


# ---- 상태, Enum, 플레이북 ----


@router.get("/health")
def health() -> dict:
    version = hermes_host.hermes_version()
    problems = compat.problems(version=version)
    return {
        "ok": not problems,
        "plugin": PLUGIN_NAME,
        "version": str(manifest()["version"]),
        "hermes": {"version": version.version, "commit": version.commit, "minimum": compat.minimum_version()},
        "haven_home": str(layout.haven_home()),
        "problems": problems,
    }


@router.get("/enums")
def get_enums() -> dict:
    """Enum 과 화면 표기의 원본(enums.json) 그대로."""
    return {"enums": {name: list(enums.values(name)) for name in enums.ENUMS}, "labels": enums.LABELS}


@router.get("/playbooks")
def get_playbooks() -> dict:
    return {"playbooks": [book for book in playbooks.catalog() if book["id"] != "custom.run"]}


# ---- 프로젝트 ----


@router.get("/projects")
def list_projects():
    return {"projects": projects.list_all()}


@router.post("/projects")
def create_project(body: dict = Body(...)):
    body = rest.as_object(body)
    options = {key: body[key] for key in ("market", "currency", "timezone") if key in body}
    return projects.create(body["slug"], body["name"], USER, **options)


@router.get("/projects/{project_id}")
def get_project(project_id: str):
    return projects.load(project_id)


@router.patch("/projects/{project_id}")
def update_project(project_id: str, body: dict = Body(...)):
    body = rest.as_object(body)
    if "settings" in body:
        overrides = rest.as_object(body["settings"])
        if "team_mode" in overrides:
            raise ValueError("team_mode는 전역 설정에서만 바꿀 수 있다")
        settings.check_response_format(overrides.get("response_format", {}), partial=True)
    return projects.update(project_id, body, USER)


@router.get("/projects/{project_id}/threads")
def list_threads(project_id: str):
    projects.load(project_id)
    return {"threads": threads.list_links(project_id)}


@router.post("/projects/{project_id}/threads")
def link_thread(project_id: str, body: dict = Body(...)):
    """화면이 프로젝트 안에서 만든 채팅 세션을 그 프로젝트(와 보고 있던 산출물 버전)에 잇는다."""
    body = rest.as_object(body)
    projects.load(project_id)
    session_id, artifact_id, version = body["session_id"], body.get("artifact_id"), body.get("version")
    if not isinstance(session_id, str) or not session_id:
        raise rest.BadRequest("session_id 가 비었다")
    agent = body.get("agent")
    if agent is not None:
        roster = load_roster()
        known = {entry.id: entry.profile for entry in roster.agents} | {entry.profile: entry.profile for entry in roster.agents}
        if not isinstance(agent, str) or agent not in known:
            raise rest.BadRequest(f"로스터에 없는 에이전트: {agent!r}")
        agent = known[agent]
    if artifact_id is None and version is not None:
        raise rest.BadRequest("version 은 artifact_id 와 함께 준다")
    if artifact_id is not None:
        if version is not None and (type(version) is not int or version < 1):
            raise rest.BadRequest("version 은 1 이상의 정수여야 한다")
        found = versions.get(Workspace(project_id), layout.check_id(artifact_id, "산출물 ID"), version)
        version = found["version"]  # 버전을 주지 않으면 지금 유효 버전에 잇는다
    events = threads.link(project_id, session_id, Ctx(actor="user", agent=agent), artifact_id=artifact_id, version=version)
    return {"session_id": body["session_id"], "project_id": project_id, "events": events}


# ---- 산출물 ----


@router.get("/projects/{project_id}/artifacts")
def list_artifacts(project_id: str):
    """산출물마다 버전 목록(오래된 것부터)과 유효 버전."""
    workspace = Workspace(project_id)
    projects.load(project_id)
    found: dict[str, dict] = {}
    for item in versions.list_versions(workspace):
        artifact = found.setdefault(item["artifact_id"], {
            "artifact_id": item["artifact_id"], "type": item["type"], "title": item["title"], "archived": item["archived"],
            "origin_kind": item["origin_kind"], "effective_version": None, "versions": [],
        })
        if item["effective"]:
            artifact["effective_version"] = item["version"]
        if item.get("basic_checks_only"):
            artifact.update(title=item["title"], **artifacts.task_fields(item))
        artifact["versions"].append(artifacts.task_fields(item) | {key: item[key] for key in (
            "version", "status", "effective", "stale", "stale_reason", "run_id", "pipeline_id", "instruction_revision", "approved_by", "read_at", "created_at")})
    return {"artifacts": list(found.values())}


@router.get("/artifacts/{artifact_id}/versions/{version}")
def get_version(artifact_id: str, version: int, project: str | None = None):
    project = projects.owner_of("artifact", artifact_id, project)
    workspace = Workspace(project)
    found = versions.get(workspace, artifact_id, version)
    view = layout.version_dir(project, found["type"], artifact_id, version) / "view.md"
    if found["type"] == "asset":
        guard_path(view)
    waiting = [card for card in cards.open_cards(workspace) if (card["artifact_id"], card["version"]) == (artifact_id, version)]
    return {**found, "project_id": project, "data": versions.read_data(workspace, artifact_id, version),
            "view_md": view.read_text(encoding="utf-8") if view.is_file() else None,
            "approval_id": waiting[0]["id"] if waiting else None}


@router.post("/artifacts/{artifact_id}/versions/{version}/read")
def mark_read(artifact_id: str, version: int, project: str | None = None):
    workspace = Workspace(projects.owner_of("artifact", artifact_id, project))
    marked = versions.mark_read(workspace, USER, artifact_id, version)
    return {**marked, "read_at": versions.get(workspace, artifact_id, version)["read_at"]}


@router.post("/artifacts/{artifact_id}/archive")
def archive(artifact_id: str, body: dict = Body(default={}), project: str | None = None):
    archived = rest.as_object(body).get("archived", True)
    if not isinstance(archived, bool):
        raise ValueError("archived 는 true 또는 false 여야 한다")
    return versions.set_archived(Workspace(projects.owner_of("artifact", artifact_id, project)), USER, artifact_id, archived)


# ---- 실행 ----


@router.post("/runs")
def start_run(body: dict = Body(...)):
    """화면에서 시작한 실행(인자만으로). 담당 에이전트의 칸반 카드에 실린다."""
    body = rest.as_object(body)
    origin = enums.require("origin", body.get("origin", "user"))
    if origin == "sample":
        raise ValueError("origin=sample 은 설치 절차만 쓴다")
    return engine.start(body["playbook"], body["project"], body.get("args") or {}, engine.USER,
                        origin=origin, board=rest.board())


@router.get("/projects/{project_id}/runs")
def list_runs(project_id: str):
    projects.load(project_id)
    return {"runs": engine.list_runs(project_id)}


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    project = engine.locate(run_id)
    reconcile(rest.board())
    return engine.get(project, run_id)


@router.post("/runs/{run_id}/resume")
def resume_run(run_id: str, body: dict = Body(default={})):
    args = rest.as_object(body).get("args")
    return controls.resume(engine.locate(run_id), run_id, rest.board(), args=None if args is None else rest.as_object(args))


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    return controls.cancel(engine.locate(run_id), run_id, rest.board())


@router.post("/runs/{run_id}/retry-step")
def retry_step(run_id: str):
    return controls.retry_step(engine.locate(run_id), run_id, rest.board())


@router.post("/runs/{run_id}/skip-step")
def skip_step(run_id: str):
    return controls.skip_step(engine.locate(run_id), run_id, rest.board())


# ---- 인박스와 승인 ----


@router.get("/inbox")
def get_inbox(project: str | None = None):
    if project is not None:
        projects.load(project)
    reconcile(rest.board())
    return {"items": inbox.items(project), "unread": inbox.unread(project)}


def _decided(project: str, approval_id: str, result: dict) -> dict:
    """결정 뒤에 그 카드를 기다리던 실행을 잇는다. 응답의 `run` 이 그 실행의 지금 상태다(없으면 null)."""
    return {**result, "run": controls.after_decision(project, approval_id, rest.board())}


@router.get("/approvals/{approval_id}")
def get_approval(approval_id: str):
    """카드, 그 버전, 근거가 바뀐 필드의 차이(drifted 카드가 보여 줄 것)."""
    project = projects.owner_of("approval", approval_id)
    workspace = Workspace(project)
    card = cards.get(workspace, approval_id)
    artifact = versions.get(workspace, card["artifact_id"], card["version"])
    return {**card, **artifacts.task_fields(artifact), "project_id": project, "artifact": artifact, "changes": drift.diff(workspace, approval_id),
            "evidence_counts": claims.counts(project, card["artifact_id"], card["version"]),
            "checks": claims.checks(project, artifact["run_id"]),
            "warnings": artifact_types.warnings(artifact["type"], versions.read_data(workspace, card["artifact_id"], card["version"])),
            "review": engine.review_of_version(project, artifact["run_id"], card["artifact_id"], card["version"])}


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: str):
    project = projects.owner_of("approval", approval_id)
    return _decided(project, approval_id, cards.approve(Workspace(project), USER, approval_id))


@router.post("/approvals/{approval_id}/request-changes")
def request_changes(approval_id: str, body: dict = Body(...)):
    project = projects.owner_of("approval", approval_id)
    return _decided(project, approval_id, cards.request_changes(Workspace(project), USER, approval_id, rest.as_object(body)["comment"]))


@router.post("/approvals/{approval_id}/approve-drifted")
def approve_drifted(approval_id: str):
    project = projects.owner_of("approval", approval_id)
    return _decided(project, approval_id, cards.approve_as_is(Workspace(project), USER, approval_id))


@router.post("/approvals/batch/{batch_id}/approve")
def approve_batch(batch_id: str, body: dict = Body(...)):
    approval_ids = rest.as_object(body)["approval_ids"]
    if not isinstance(approval_ids, list) or not approval_ids:
        raise ValueError("approval_ids 는 승인할 카드 ID 의 목록이어야 한다")
    project = projects.owner_of("approval", approval_ids[0])
    result = cards.approve_batch(Workspace(project), USER, batch_id, approval_ids)
    runs = [controls.after_decision(project, approval_id, rest.board()) for approval_id in approval_ids]
    return {**result, "runs": [run for run in runs if run is not None]}


# ---- 내보내기 ----


@router.post("/projects/{project_id}/exports")
def export_version(project_id: str, body: dict = Body(...)):
    body = rest.as_object(body)
    return exports.export(project_id, body["artifact_id"], USER, version=body.get("version"), format=body.get("format", "csv"))


@router.get("/projects/{project_id}/exports")
def list_exports(project_id: str):
    projects.load(project_id)
    return {"files": exports.list_files(project_id)}


@router.get("/projects/{project_id}/exports/{file}")
def download_export(project_id: str, file: str):
    media = "text/csv; charset=utf-8" if file.endswith(".csv") else "text/html; charset=utf-8"
    return Response(exports.read_file(project_id, file), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{file}"'})


# ---- 이벤트 ----


@router.websocket("/events")
async def events(websocket: WebSocket) -> None:
    """이벤트 스트림. 로그의 줄을 그대로 낸다(`type` 은 그 줄의 action, `payload` 는 그 줄)."""
    if not hermes_host.ws_authorized(websocket):
        await websocket.close(code=WS_POLICY_VIOLATION)
        return
    # Hermes가 인증하며 고른 하위 프로토콜이 있으면 그대로 돌려준다(티켓을 하위 프로토콜로 낸 브라우저는 응답에 그것이 없으면 끊는다).
    await websocket.accept(subprotocol=getattr(websocket, "_hermes_ws_subprotocol", None))
    tail = event_stream.LogTail()
    clocked = 0.0
    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=EVENT_POLL_SECONDS)
                if message["type"] == "websocket.disconnect":
                    return
            except asyncio.TimeoutError:
                pass
            if time.monotonic() - clocked >= REVIEW_CLOCK_SECONDS:
                # 앱이 열려 있는 동안 CMO 검수의 한도를 잰다(부록 C.6). 넘긴 검수는 의견 없음으로 닫히고 그 줄이 아래에서 나간다.
                clocked = time.monotonic()
                await asyncio.to_thread(_review_clock)
            for event in await asyncio.to_thread(tail.poll):
                await websocket.send_json(event)
    except WebSocketDisconnect:
        return


def _review_clock() -> None:
    try:
        review_clock(rest.board())
    except Exception:  # 이벤트 연결을 끊지 않는다. 다음 읽기·다음 틱이 다시 잰다
        logger.exception("검수 한도를 재지 못했다")


def _finish_pending_contract_changes() -> None:
    """게이트웨이가 뜰 때: 끊긴 전역 계약 변경을 이어서 끝낸다(부록 G)."""
    try:
        changes.finish_pending()
    except Exception:  # 대시보드가 뜨는 것을 막지 않는다. doctor 가 다시 알린다
        logger.exception("끊긴 전역 계약 변경을 끝내지 못했다")


_finish_pending_contract_changes()
