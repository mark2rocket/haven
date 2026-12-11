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
from pathlib import Path

from fastapi import APIRouter, Body, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute

_PLUGIN_DIR = str(Path(__file__).resolve().parent.parent)
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

from haven_marketing import (  # noqa: E402
    PLUGIN_NAME, calc, compat, enums, event_stream, exports, hermes_host, manifest, playbooks, settings,
)
from haven_marketing.approvals import cards, drift  # noqa: E402
from haven_marketing.contracts import artifact_types, changes, naming_infer, store  # noqa: E402
from haven_marketing.roster import load_roster  # noqa: E402
from haven_marketing.runner import engine, inbox, threads  # noqa: E402
from haven_marketing.runner.reconcile import reconcile  # noqa: E402
from haven_marketing.state import layout, log, projects, versions  # noqa: E402
from haven_marketing.state.workspace import Ctx, StateError, Workspace  # noqa: E402

logger = logging.getLogger("haven_marketing")

EVENT_POLL_SECONDS = 1.0
WS_POLICY_VIOLATION = 1008
USER = Ctx(actor="user")


def _board() -> hermes_host.KanbanBoard:
    """작업자 밖에서 쓰는 칸반(카드 풀기·닫기·상태 읽기)."""
    return hermes_host.KanbanBoard()


def _error(status: int, message: str, **more) -> JSONResponse:
    return JSONResponse({"error": message, **more}, status_code=status)


class BadRequest(ValueError):
    """형식이 틀린 요청(400)."""


def _refusal(error: Exception) -> JSONResponse:
    """코어의 거부와 틀린 요청을 HTTP 응답으로 바꾼다. 본문은 언제나 `{ "error": 사유, … }` 다(부록 F)."""
    if isinstance(error, RequestValidationError):  # 깨진 JSON, 객체가 아닌 본문, 숫자가 아닌 버전 번호
        where = "; ".join(f"{'/'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors())
        return _error(400, f"요청의 형식이 맞지 않는다 ({where})")
    if isinstance(error, artifact_types.ContractViolation):
        return _error(422, str(error), violations=error.violations)
    if isinstance(error, (store.ContractError, calc.CalcError)):
        return _error(422, str(error), problems=error.problems)
    if isinstance(error, StateError):  # RunError 포함
        return _error(404 if str(error).startswith("없는 ") else 409, str(error))
    if isinstance(error, ValueError):  # 형식이 맞지 않는 ID·본문
        return _error(400, str(error))
    if isinstance(error, hermes_host.KanbanError):
        return _error(409, str(error))
    if isinstance(error, log.LogCorrupt):
        return _error(500, str(error))
    # 그 밖은 Haven 쪽의 오류다. 틀린 요청(400)으로 바꾸지 않는다.
    logger.exception("Haven REST 처리 중 오류", exc_info=error)
    return _error(500, f"Haven 내부 오류: {type(error).__name__}")


class HavenRoute(APIRoute):
    """모든 경로의 실패를 한 곳에서 `{ "error" }` 로 바꾼다. 요청 검증은 처리 함수보다 먼저 일어나므로 경로에서 잡는다."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def handler(request: Request):
            try:
                return await handle(request)
            except Exception as error:
                return _refusal(error)

        return handler


router = APIRouter(route_class=HavenRoute)


class _Object(dict):
    def __missing__(self, key: str):
        raise BadRequest(f"본문에 빠진 항목: {key}")


def _object(body: object) -> dict:
    """본문 객체. 없는 항목을 읽으면 틀린 요청(400)이다."""
    if not isinstance(body, dict):
        raise BadRequest("본문은 JSON 객체여야 한다")
    return _Object(body)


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
    return {"playbooks": playbooks.catalog()}


# ---- 프로젝트 ----


@router.get("/projects")
def list_projects():
    return {"projects": projects.list_all()}


@router.post("/projects")
def create_project(body: dict = Body(...)):
    body = _object(body)
    options = {key: body[key] for key in ("market", "currency", "timezone") if key in body}
    return projects.create(body["slug"], body["name"], USER, **options)


@router.get("/projects/{project_id}")
def get_project(project_id: str):
    return projects.load(project_id)


@router.patch("/projects/{project_id}")
def update_project(project_id: str, body: dict = Body(...)):
    body = _object(body)
    if "settings" in body:
        settings.check_response_format(_object(body["settings"]).get("response_format", {}), partial=True)
    return projects.update(project_id, body, USER)


@router.get("/projects/{project_id}/threads")
def list_threads(project_id: str):
    projects.load(project_id)
    return {"threads": threads.list_links(project_id)}


@router.post("/projects/{project_id}/threads")
def link_thread(project_id: str, body: dict = Body(...)):
    """화면이 프로젝트 안에서 만든 채팅 세션을 그 프로젝트(와 보고 있던 산출물 버전)에 잇는다."""
    body = _object(body)
    projects.load(project_id)
    session_id, artifact_id, version = body["session_id"], body.get("artifact_id"), body.get("version")
    if not isinstance(session_id, str) or not session_id:
        raise BadRequest("session_id 가 비었다")
    agent = body.get("agent")
    if agent is not None:
        roster = load_roster()
        known = {entry.id: entry.profile for entry in roster.agents} | {entry.profile: entry.profile for entry in roster.agents}
        if not isinstance(agent, str) or agent not in known:
            raise BadRequest(f"로스터에 없는 에이전트: {agent!r}")
        agent = known[agent]
    if artifact_id is None and version is not None:
        raise BadRequest("version 은 artifact_id 와 함께 준다")
    if artifact_id is not None:
        if version is not None and (type(version) is not int or version < 1):
            raise BadRequest("version 은 1 이상의 정수여야 한다")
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
        artifact["versions"].append({key: item[key] for key in (
            "version", "status", "effective", "stale", "stale_reason", "run_id", "read_at", "created_at")})
    return {"artifacts": list(found.values())}


@router.get("/artifacts/{artifact_id}/versions/{version}")
def get_version(artifact_id: str, version: int):
    project = projects.owner_of("artifact", artifact_id)
    workspace = Workspace(project)
    found = versions.get(workspace, artifact_id, version)
    view = layout.version_dir(project, found["type"], artifact_id, version) / "view.md"
    waiting = [card for card in cards.open_cards(workspace) if (card["artifact_id"], card["version"]) == (artifact_id, version)]
    return {**found, "project_id": project, "data": versions.read_data(workspace, artifact_id, version),
            "view_md": view.read_text(encoding="utf-8") if view.is_file() else None,
            "approval_id": waiting[0]["id"] if waiting else None}


@router.post("/artifacts/{artifact_id}/versions/{version}/read")
def mark_read(artifact_id: str, version: int):
    workspace = Workspace(projects.owner_of("artifact", artifact_id))
    marked = versions.mark_read(workspace, USER, artifact_id, version)
    return {**marked, "read_at": versions.get(workspace, artifact_id, version)["read_at"]}


@router.post("/artifacts/{artifact_id}/archive")
def archive(artifact_id: str, body: dict = Body(default={})):
    archived = _object(body).get("archived", True)
    if not isinstance(archived, bool):
        raise ValueError("archived 는 true 또는 false 여야 한다")
    return versions.set_archived(Workspace(projects.owner_of("artifact", artifact_id)), USER, artifact_id, archived)


# ---- 실행 ----


@router.post("/runs")
def start_run(body: dict = Body(...)):
    """화면에서 시작한 실행(인자만으로). 담당 에이전트의 칸반 카드에 실린다."""
    body = _object(body)
    playbook = playbooks.find(body["playbook"])
    assignee = load_roster().by_id(playbook.agent).profile if playbook else None
    return engine.start(body["playbook"], body["project"], body.get("args") or {}, engine.USER,
                        origin=enums.require("origin", body.get("origin", "user")), board=_board(), assignee=assignee)


@router.get("/projects/{project_id}/runs")
def list_runs(project_id: str):
    projects.load(project_id)
    return {"runs": engine.list_runs(project_id)}


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    project = engine.locate(run_id)
    reconcile(_board())
    return engine.get(project, run_id)


@router.post("/runs/{run_id}/resume")
def resume_run(run_id: str, body: dict = Body(default={})):
    args = _object(body).get("args")
    return engine.resume(engine.locate(run_id), run_id, _board(), args=None if args is None else _object(args))


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    return engine.cancel(engine.locate(run_id), run_id, _board())


@router.post("/runs/{run_id}/retry-step")
def retry_step(run_id: str):
    return engine.retry_step(engine.locate(run_id), run_id, _board())


@router.post("/runs/{run_id}/skip-step")
def skip_step(run_id: str):
    return engine.skip_step(engine.locate(run_id), run_id, _board())


# ---- 인박스와 승인 ----


@router.get("/inbox")
def get_inbox(project: str | None = None):
    if project is not None:
        projects.load(project)
    reconcile(_board())
    return {"items": inbox.items(project)}


def _decided(project: str, approval_id: str, result: dict) -> dict:
    """결정 뒤에 그 카드를 기다리던 실행을 잇는다. 응답의 `run` 이 그 실행의 지금 상태다(없으면 null)."""
    return {**result, "run": engine.after_decision(project, approval_id, _board())}


@router.get("/approvals/{approval_id}")
def get_approval(approval_id: str):
    """카드, 그 버전, 근거가 바뀐 필드의 차이(drifted 카드가 보여 줄 것)."""
    project = projects.owner_of("approval", approval_id)
    workspace = Workspace(project)
    card = cards.get(workspace, approval_id)
    return {**card, "project_id": project, "artifact": versions.get(workspace, card["artifact_id"], card["version"]),
            "changes": drift.diff(workspace, approval_id)}


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: str):
    project = projects.owner_of("approval", approval_id)
    return _decided(project, approval_id, cards.approve(Workspace(project), USER, approval_id))


@router.post("/approvals/{approval_id}/request-changes")
def request_changes(approval_id: str, body: dict = Body(...)):
    project = projects.owner_of("approval", approval_id)
    return _decided(project, approval_id, cards.request_changes(Workspace(project), USER, approval_id, _object(body)["comment"]))


@router.post("/approvals/{approval_id}/approve-drifted")
def approve_drifted(approval_id: str):
    project = projects.owner_of("approval", approval_id)
    return _decided(project, approval_id, cards.approve_as_is(Workspace(project), USER, approval_id))


@router.post("/approvals/batch/{batch_id}/approve")
def approve_batch(batch_id: str, body: dict = Body(...)):
    approval_ids = _object(body)["approval_ids"]
    if not isinstance(approval_ids, list) or not approval_ids:
        raise ValueError("approval_ids 는 승인할 카드 ID 의 목록이어야 한다")
    project = projects.owner_of("approval", approval_ids[0])
    result = cards.approve_batch(Workspace(project), USER, batch_id, approval_ids)
    runs = [engine.after_decision(project, approval_id, _board()) for approval_id in approval_ids]
    return {**result, "runs": [run for run in runs if run is not None]}


# ---- 내보내기 ----


@router.post("/projects/{project_id}/exports")
def export_version(project_id: str, body: dict = Body(...)):
    body = _object(body)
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


# ---- 계약 ----


@router.post("/contracts/naming/infer")
def infer_naming(body: dict = Body(...)):
    """예시 이름에서 네이밍 규칙을 추론한다. 저장하지 않는다: 화면이 보여 주고 사용자가 확인한 뒤 PUT 한다."""
    body = _object(body)
    examples = body.get("examples")
    if examples is None:
        examples = naming_infer.parse_examples(body["text"])
    if not isinstance(examples, list) or not all(isinstance(item, str) for item in examples):
        raise ValueError("examples 는 이름의 목록이어야 한다")
    return naming_infer.infer(examples, level=body.get("level", "campaign"), project=body.get("project"))


@router.get("/contracts/{name}")
def get_contract(name: str, project: str | None = None):
    enums.require("contract_name", name)
    if project is not None:
        projects.load(project)
    contracts = store.load(project)
    return {
        "name": name, "project": project, "scopes": list(store.SCOPES[name]), "effective": contracts.get(name),
        "global": store.read_layer(name, store.GLOBAL), "project_layer": store.read_layer(name, store.PROJECT, project),
        "default": store.default(name), "versions": contracts.versions()[name], "schema": store.schema(name),
    }


@router.put("/contracts/{name}")
def put_contract(name: str, body: dict = Body(...), project: str | None = None):
    body = _object(body)
    return changes.put(name, body["content"], USER, project=project, expected_version=body.get("expected_version"))


@router.post("/contracts/{name}/vocab")
def add_vocab(name: str, body: dict = Body(...), project: str | None = None):
    body = _object(body)
    return changes.add_vocab(name, body["table"], body["code"], USER, project=project, label=body.get("label"))


# ---- 설정 ----


@router.get("/settings")
def get_settings():
    return settings.load_global()


@router.put("/settings")
def put_settings(body: dict = Body(...)):
    return settings.save_global(body)


def _agent(name: str) -> str:
    try:
        return load_roster().by_id(name).id
    except KeyError:
        raise StateError(f"없는 에이전트: {name}") from None


@router.get("/agents/{name}/settings")
def get_agent_settings(name: str):
    agent = _agent(name)
    return {**settings.load_agent(agent), "effective": settings.response_format(agent)}


@router.put("/agents/{name}/settings")
def put_agent_settings(name: str, body: dict = Body(...)):
    agent = _agent(name)
    return {**settings.save_agent(agent, body), "effective": settings.response_format(agent)}


# ---- 계산기 ----


@router.get("/calc")
def list_calculators() -> dict:
    return {"calculators": calc.catalog()}


@router.post("/calc/{calculator_id}")
def run_calculator(calculator_id: str, body: dict = Body(...)):
    body = _object(body)
    project = body.get("project")
    if project is not None:
        projects.load(project)
    return {"calculator": calculator_id, "output": calc.run(calculator_id, body["input"], store.load(project))}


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
    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=EVENT_POLL_SECONDS)
                if message["type"] == "websocket.disconnect":
                    return
            except asyncio.TimeoutError:
                pass
            for event in await asyncio.to_thread(tail.poll):
                await websocket.send_json(event)
    except WebSocketDisconnect:
        return


def _finish_pending_contract_changes() -> None:
    """게이트웨이가 뜰 때: 끊긴 전역 계약 변경을 이어서 끝낸다(부록 G)."""
    try:
        changes.finish_pending()
    except Exception:  # 대시보드가 뜨는 것을 막지 않는다. doctor 가 다시 알린다
        logger.exception("끊긴 전역 계약 변경을 끝내지 못했다")


_finish_pending_contract_changes()
