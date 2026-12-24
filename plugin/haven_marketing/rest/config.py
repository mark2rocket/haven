"""REST: 계약, 설정(전역·에이전트별 답변 형식), 계산기(부록 F의 M1 표)."""
from __future__ import annotations

from fastapi import Body

from .. import calc, enums, folders, settings
from ..contracts import changes, naming_infer, store
from ..roster import load_roster
from ..state import projects
from ..state.workspace import StateError
from . import USER, as_object, error, new_router

router = new_router()


# ---- 계약 ----


@router.post("/contracts/naming/infer")
def infer_naming(body: dict = Body(...)):
    """예시 이름에서 네이밍 규칙을 추론한다. 저장하지 않는다: 화면이 보여 주고 사용자가 확인한 뒤 PUT 한다."""
    body = as_object(body)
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
    try:
        effective = contracts.get(name)
    except store.ContractError as failure:
        if name == "brand_kit" and project:
            guidance = ("이전 로고 경로는 열지 않는다. 다시 올린 source_id를 logo.file에 넣거나 file을 생략한다. "
                        "지원하지 않는 글꼴은 default로 바꾼다.")
        elif name == "naming_rules":
            guidance = ("level과 name은 토큰 이름으로 쓸 수 없고 creative_code는 같은 종류의 토큰만 허용한다. "
                        "해당 범위에서 tokens와 levels를 함께 수정한다.")
        else:
            raise
        return error(422, str(failure), problems=failure.problems,
                     migration=guidance + " 기존 version을 expected_version으로 지정해 PUT한다.",
                     **{"global": store.read_layer(name, store.GLOBAL),
                        "project_layer": store.read_layer(name, store.PROJECT, project)})
    return {
        "name": name, "project": project, "scopes": list(store.SCOPES[name]), "effective": effective,
        "global": store.read_layer(name, store.GLOBAL), "project_layer": store.read_layer(name, store.PROJECT, project),
        "default": store.default(name), "versions": contracts.versions()[name], "schema": store.schema(name),
    }


@router.put("/contracts/{name}")
def put_contract(name: str, body: dict = Body(...), project: str | None = None):
    body = as_object(body)
    return changes.put(name, body["content"], USER, project=project, expected_version=body.get("expected_version"))


@router.post("/contracts/{name}/vocab")
def add_vocab(name: str, body: dict = Body(...), project: str | None = None):
    body = as_object(body)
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
    body = as_object(body)
    project = body.get("project")
    if project is not None:
        projects.load(project)
    return {"calculator": calculator_id, "output": calc.run(calculator_id, body["input"], store.load(project))}


# ---- 프로젝트 폴더 ----


@router.get("/folders")
def get_folders():
    return folders.status()


@router.put("/folders")
def put_folders(body: dict = Body(...)):
    if set(body) != {"root"}:
        raise ValueError("위치는 root 하나만 받습니다.")
    return folders.change_root(body["root"])


@router.post("/folders/refill")
def refill_folders(body: dict = Body(default={})):
    if body and set(body) != {"project"}:
        raise ValueError("다시 채울 프로젝트만 지정해 주세요.")
    project = projects.load(body["project"])["slug"] if body else None
    folders.refresh(project)
    return folders.status()
