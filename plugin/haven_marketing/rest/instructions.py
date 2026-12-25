"""REST: 에이전트별 내 지침의 판, 저장, 되돌리기, 전달(부록 F의 M2 표). 전달하지 못해도 저장은 200 이고 `delivery` 가 까닭을 말한다."""
from __future__ import annotations

from pathlib import Path

from fastapi import Body

from .. import agent_instructions, agents, hermes_host
from ..roster import Agent
from . import BadRequest, as_object, error, new_router

router = new_router()


def _locate(agent: Agent) -> Path:
    return agents.own_folder(hermes_host.ProfileHost(), agent)


def _body(body: object, *keys: str) -> dict:
    body = as_object(body)
    if set(body) != set(keys):
        raise BadRequest(f"본문은 {', '.join(keys)} 를 모두 담고 다른 항목은 넣지 않는다")
    for key in set(keys) - set(agent_instructions.FIELDS):
        if type(body[key]) is not int or body[key] < 0:
            raise BadRequest(f"{key} 은 0 이상의 정수다")
    return body


@router.get("/agents/{name}/instructions")
def get_instructions(name: str):
    return agent_instructions.view(agents.find(name), _locate)


@router.get("/agents/{name}/instructions/{revision}")
def get_revision(name: str, revision: int):
    return agent_instructions.revision(agent_instructions.history(agents.find(name).id), revision)


def _changed(change):
    try:
        return change()
    except agent_instructions.Conflict as conflict:
        return error(409, str(conflict), current_revision=conflict.revision)


@router.put("/agents/{name}/instructions")
def put_instructions(name: str, body: dict = Body(...)):
    body = _body(body, *agent_instructions.FIELDS, "base_revision")
    return _changed(lambda: agent_instructions.save(agents.find(name), _locate, body, body["base_revision"]))


@router.post("/agents/{name}/instructions/restore")
def restore_revision(name: str, body: dict = Body(...)):
    body = _body(body, "revision", "base_revision")
    return _changed(lambda: agent_instructions.restore(agents.find(name), _locate, body["revision"], body["base_revision"]))


@router.post("/agents/{name}/instructions/deliver")
def deliver_again(name: str):
    return agent_instructions.redeliver(agents.find(name), _locate)
