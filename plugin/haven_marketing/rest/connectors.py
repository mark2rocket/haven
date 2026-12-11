"""REST: 연동 목록·연결·도메인, 권한표, 에이전트 목록(부록 F의 M2 표, PRD §4.4)."""
from __future__ import annotations

from fastapi import Body

from .. import hermes_host
from ..connectors import access, probe, registry
from ..roster import load_roster
from ..runner import engine
from ..state import projects
from . import USER, as_object, new_router

router = new_router()


def _readers() -> dict[str, list[str]]:
    """연동 → 읽을 수 있는 에이전트 ID 들("이 연동에 의존하는 에이전트")."""
    found: dict[str, list[str]] = {}
    for grant in access.table():
        if grant["level"] != "none":
            found.setdefault(grant["connector_id"], []).append(grant["agent"])
    return found


def _with_readers(connector: dict) -> dict:
    return {**connector, "readers": _readers().get(connector["id"], [])}


@router.get("/connectors")
def list_connectors():
    """저장된 상태만 읽는다. 브라우저를 찾거나 띄우지 않는다(시험은 `test`)."""
    readers = _readers()
    return {"connectors": [{**connector, "readers": readers.get(connector["id"], [])} for connector in registry.list_all()]}


@router.post("/connectors/{connector_id}/connect")
def connect(connector_id: str, body: dict = Body(default={})):
    body = as_object(body)
    return _with_readers(probe.connect(connector_id, USER, command=body.get("command"), endpoint=body.get("endpoint")))


@router.post("/connectors/{connector_id}/test")
def test(connector_id: str):
    return _with_readers(probe.test(connector_id, USER))


@router.post("/connectors/{connector_id}/disconnect")
def disconnect(connector_id: str):
    return _with_readers(probe.disconnect(connector_id, USER))


@router.get("/connectors/{connector_id}/domains")
def get_domains(connector_id: str):
    return registry.domains(connector_id)


@router.put("/connectors/{connector_id}/domains")
def put_domains(connector_id: str, body: dict = Body(...)):
    body = as_object(body)
    return registry.set_domains(connector_id, body["allow"], body["block"])


@router.get("/access")
def get_access():
    return {"grants": access.table(), "grantable": list(access.GRANTABLE)}


@router.put("/access")
def put_access(body: dict = Body(...)):
    body = as_object(body)
    return access.set_level(body["agent"], body["connector_id"], body["level"], USER)


@router.get("/agents")
def list_agents():
    """로스터의 에이전트와 지금 상태: 프로필이 있는가, 모델, 돌고 있는 실행 수, 연동 권한."""
    profiles = hermes_host.ProfileHost()
    grants = access.table()
    active: dict[str, int] = {}
    for meta in projects.list_all():
        for run in engine.list_runs(meta["slug"], active_only=True):
            active[run["agent"]] = active.get(run["agent"], 0) + 1
    return {"agents": [
        {"id": agent.id, "profile": agent.profile, "name": agent.name, "description": agent.description,
         "installed": profiles.profile_exists(agent.profile), "model": hermes_host.profile_model(profiles.profile_dir(agent.profile)),
         "active_runs": active.get(agent.id, 0),
         "access": [{"connector_id": grant["connector_id"], "level": grant["level"]} for grant in grants if grant["agent"] == agent.id]}
        for agent in load_roster().agents]}
