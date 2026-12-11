"""REST: 에이전트 목록과 관리(부록 F의 M2 표, PRD §4.2). 더하기·복제·끄기·켜기. 지우는 경로는 없다."""
from __future__ import annotations

from fastapi import Body

from .. import agents, hermes_host
from ..connectors import access
from ..roster import Agent, load_roster, packaged_ids
from ..runner import engine
from ..state import projects
from . import BadRequest, as_object, new_router

router = new_router()


def _unfinished_runs() -> dict[str, int]:
    """에이전트 ID → 끝나지 않은 실행 수."""
    found: dict[str, int] = {}
    for meta in projects.list_all():
        for run in engine.list_runs(meta["slug"], active_only=True):
            found[run["agent"]] = found.get(run["agent"], 0) + 1
    return found


def _view(agent: Agent, profiles: hermes_host.ProfileHost, grants: list[dict], unfinished: dict[str, int]) -> dict:
    return {"id": agent.id, "profile": agent.profile, "name": agent.name, "description": agent.description,
            "builtin": agent.id in packaged_ids(), "disabled": agent.disabled,
            "installed": profiles.profile_exists(agent.profile), "model": hermes_host.profile_model(profiles.profile_dir(agent.profile)),
            "active_runs": unfinished.get(agent.id, 0),
            "access": [{"connector_id": grant["connector_id"], "level": grant["level"]} for grant in grants if grant["agent"] == agent.id]}


def _one(agent: Agent) -> dict:
    return _view(agent, hermes_host.ProfileHost(), access.table(), _unfinished_runs())


@router.get("/agents")
def list_agents():
    """로스터의 에이전트와 지금 상태: 프로필이 있는가, 모델, 꺼졌는가, 끝나지 않은 실행 수, 연동 권한."""
    profiles, grants, unfinished = hermes_host.ProfileHost(), access.table(), _unfinished_runs()
    return {"agents": [_view(agent, profiles, grants, unfinished) for agent in load_roster().agents]}


def _new_agent(body: object, clone_from: str | None = None) -> dict:
    """본문은 `{ id, name, description? }` 뿐이다. 도구셋·권한을 정하는 키는 받지 않는다(PRD §3.2)."""
    body = as_object(body)
    unknown = sorted(set(body) - {"id", "name", "description"})
    if unknown:
        raise BadRequest(f"받지 않는 항목: {', '.join(unknown)}. 에이전트는 id·name·description 으로만 만든다")
    return _one(agents.add(hermes_host.ProfileHost(), agent_id=body["id"], name=body["name"],
                           description=body.get("description"), clone_from=clone_from))


@router.post("/agents")
def add_agent(body: dict = Body(...)):
    return _new_agent(body)


@router.post("/agents/{name}/clone")
def clone_agent(name: str, body: dict = Body(...)):
    return _new_agent(body, clone_from=agents.find(name).id)


@router.post("/agents/{name}/disable")
def disable_agent(name: str):
    return _one(agents.set_disabled(agents.find(name).id, True, unfinished_runs=_unfinished_runs().get(name, 0)))


@router.post("/agents/{name}/enable")
def enable_agent(name: str):
    return _one(agents.set_disabled(agents.find(name).id, False))
