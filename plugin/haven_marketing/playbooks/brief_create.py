"""`brief.create` (부록 C.5): CMO가 초안을 쓰고, 코드가 계약 검사를 통과한 것만 저장하고, 사람이 승인한다."""
from __future__ import annotations

from ..calc.brief import differences
from ..contracts import artifact_types
from ..runner.playbook import StepContext
from ..state import projects, versions
from . import catalog

# 실행기가 붙이는 공통 필드. 에이전트는 내용만 쓴다.
_COMMON = ("schema_version", "playbook_version", "contract_versions")
SCHEMA_VERSION = 1


def _playbook_version() -> str:
    return next(entry["version"] for entry in catalog() if entry["id"] == "brief.create")


def _content_schema(context: StepContext) -> dict:
    """브리프 계약에서 공통 필드를 뺀 것: 에이전트가 채울 부분."""
    schema = context.contracts.get("brief")
    return {
        key: value for key, value in {
            **schema,
            "required": [name for name in schema.get("required", []) if name not in _COMMON],
            "properties": {name: spec for name, spec in schema.get("properties", {}).items() if name not in _COMMON},
        }.items() if key not in ("$id", "version", "title")
    }


def _data(context: StepContext, draft: dict) -> dict:
    return {"schema_version": SCHEMA_VERSION, "playbook_version": f"brief.create@{_playbook_version()}",
            "contract_versions": context.contracts.versions(), **draft}


def _inputs(context: StepContext) -> dict:
    meta = projects.load(context.project)
    current = None
    if context.args.get("artifact_id"):
        latest = versions.read_data(context.workspace, context.args["artifact_id"])
        current = {key: value for key, value in latest.items() if key not in _COMMON}
    return {"request": context.args["request"], "project": {key: meta[key] for key in ("name", "market", "currency", "timezone")},
            "current": current}


def _check(context: StepContext, draft: dict) -> list[dict]:
    try:
        artifact_types.check("brief", _data(context, draft), context.contracts)
    except artifact_types.ContractViolation as error:
        return error.violations
    return []


def _save(context: StepContext) -> dict:
    draft = context.outputs["draft"]
    title = context.args.get("title") or draft["goal"]["statement"][:80]
    # 수정 요청으로 다시 도는 저장은 이 실행이 앞서 만든 산출물의 새 버전이다.
    artifact_id = context.args.get("artifact_id") or (context.previous or {}).get("artifact_id")
    saved = versions.save_draft(context.workspace, context.ctx, artifact_type="brief", title=title,
                                artifact_id=artifact_id, data=_data(context, draft),
                                differences=differences(context.request_origin, draft))
    versions.mark_checked(context.workspace, context.ctx, saved["artifact_id"], saved["version"])
    return {"artifact_id": saved["artifact_id"], "version": saved["version"]}


def _cards(context: StepContext) -> list[tuple[str, int]]:
    saved = context.outputs["save"]
    return [(saved["artifact_id"], saved["version"])]


STEPS = {
    "draft": {"inputs": _inputs, "schema": _content_schema, "check": _check},
    "save": {"run": _save},
    "approve": {"cards": _cards},
}
