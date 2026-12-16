"""`strategy.build` (부록 C.5): CMO가 승인된 브리프(와 있으면 리서치)로 전략을 쓰고, 코드가 검사를 통과한 것만 저장하고, 사람이 승인한다.

섹션은 스키마(`contracts/artifact_schemas/strategy.schema.json`)가 고정한다. 타기팅·게재위치·입찰·CTA는 어휘 계약 값만 들어간다.
예산과 성과 수치는 전략에 두지 않는다(미디어 플랜의 일). 서술에 든 수는 계산기가 검증하지 않는다(부록 L).
"""
from __future__ import annotations

import json
from pathlib import Path

from ..contracts import artifact_types
from ..evidence import store as evidence
from ..runner.playbook import StepContext, StepFailed
from ..state import versions
from . import catalog, upstream
from .tracking_build import approved_brief

SCHEMA_VERSION = 1
# 코드가 채우는 키. CMO는 나머지 섹션만 쓴다.
CODE_KEYS = ("schema_version", "playbook_version", "contract_versions", "brief_id", "research_id", "warnings")
# 전략이 브리프에서 읽는 필드. 이 필드가 바뀌면 대기 카드가 drifted 가 된다(부록 C.3).
BRIEF_FIELDS = ("/goal", "/period", "/market", "/constraints")
VOCAB_TABLES = ("channels", "targeting_keys", "placements", "bid_strategies", "cta")
_SCHEMA = Path(__file__).resolve().parent.parent / "contracts" / "artifact_schemas" / "strategy.schema.json"


def _playbook_version() -> str:
    return next(entry["version"] for entry in catalog() if entry["id"] == "strategy.build")


def _research(context: StepContext, brief_id: str) -> dict | None:
    """참고할 리서치의 유효 버전: 인자 research_id 가 가리킨 것, 없으면 이 브리프 아래에서 가장 나중에 만든 것. 없어도 된다."""
    if context.args.get("research_id"):
        return upstream.pick(context, "research", "research_id", approved=False)
    under = [item for item in upstream.effective(context, "research", approved=False)
             if versions.read_data(context.workspace, item["artifact_id"], item["version"]).get("brief_id") == brief_id]
    return under[-1] if under else None


def _basis(context: StepContext) -> dict:
    brief = approved_brief(context)
    research = _research(context, brief["id"])
    return {"brief": brief, "research": upstream.basis(research) if research else None}


def _load(context: StepContext) -> dict:
    basis = _basis(context)
    brief, research = basis["brief"], basis["research"]
    # 내용과 함께 읽은 필드의 해시를 남긴다: 저장할 때 이 해시가 근거로 기록된다(그 사이 상위가 바뀌면 카드가 drifted 가 된다).
    data, read = versions.read_fields(context.workspace, brief["id"], brief["effective_version"], BRIEF_FIELDS)
    if research:
        read.update(versions.read_fields(context.workspace, research["artifact_id"], research["version"], ["/facts"])[1])
    return {"brief_id": brief["id"], "brief_version": brief["effective_version"], "title": brief["title"], "basis": read,
            "brief": {field[1:]: data.get(field[1:]) for field in BRIEF_FIELDS},
            "research_id": research["artifact_id"] if research else None, "research_version": research["version"] if research else None}


def _content_schema(context: StepContext) -> dict:
    """전략 스키마에서 코드가 채우는 키를 뺀 것: CMO가 채울 섹션."""
    schema = json.loads(_SCHEMA.read_text(encoding="utf-8"))
    return {"type": "object", "additionalProperties": False,
            "required": [name for name in schema["required"] if name not in CODE_KEYS],
            "properties": {name: spec for name, spec in schema["properties"].items() if name not in CODE_KEYS}}


def _inputs(context: StepContext) -> dict:
    loaded = context.outputs["load"]
    vocab = context.contracts.get("channel_vocab")
    research = None
    if loaded["research_id"]:
        found = versions.read_data(context.workspace, loaded["research_id"], loaded["research_version"])
        # 리서치의 글은 웹에서 온 것을 옮긴 것이다. 근거로만 읽게 표시한다(부록 K).
        research = evidence.untrusted(
            f"artifact:{loaded['research_id']}", facts=[{"id": fact["id"], "text": fact["text"]} for fact in found["facts"]],
            inferences=[{"id": item["id"], "text": item["text"]} for item in found["inferences"]],
            open_questions=[item["text"] for item in found["open_questions"]])
    current = None
    if context.args.get("artifact_id"):
        latest = versions.read_data(context.workspace, context.args["artifact_id"])
        current = {key: value for key, value in latest.items() if key not in CODE_KEYS}
    return {"request": context.args.get("request"), "brief": {"title": loaded["title"], **loaded["brief"]}, "research": research,
            "vocab": {table: vocab[table] for table in VOCAB_TABLES}, "current": current}


def _data(context: StepContext, draft: dict) -> dict:
    loaded = context.outputs["load"]
    data = {"schema_version": SCHEMA_VERSION, "playbook_version": f"strategy.build@{_playbook_version()}",
            "contract_versions": context.contracts.versions(), "brief_id": loaded["brief_id"], "research_id": loaded["research_id"],
            **draft}
    return {**data, "warnings": artifact_types.strategy_warnings(data)}


def _check(context: StepContext, draft: dict) -> list[dict]:
    try:
        artifact_types.check("strategy", _data(context, draft), context.contracts)
    except artifact_types.ContractViolation as error:
        return error.violations
    return []


def view(data: dict) -> str:
    """사람이 읽는 전략(view.md). 필드 값을 틀에 끼운 것이다."""
    position = data["positioning"]
    segments = {segment["id"]: segment["name"] for segment in data["segments"]}
    lines = ["# 포지셔닝", f"- 대상: {position['target']}", f"- 범주: {position['category']}", f"- 이점: {position['benefit']}",
             f"- 믿을 이유: {position['reason_to_believe']}", "", "# KPI와 기준선"]
    lines += [f"- {kpi['name']}: 기준선 {kpi['baseline'] or '없음'}, 목표 {kpi['target'] or '없음'}" for kpi in data["kpis"]]
    lines += ["", "# 세그먼트"]
    lines += [f"- {segment['name']}: {segment['description']}"
              + "".join(f" · {target['key']}={target['value']}" for target in segment["targeting"]) for segment in data["segments"]]
    lines += ["", "# 메시지 매트릭스", "| 세그먼트 | 메시지 | 근거 | 채널 | 게재위치 | 입찰 | CTA |", "|---|---|---|---|---|---|---|"]
    lines += ["| " + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ") for cell in (
        segments.get(row["segment_id"], row["segment_id"]), row["message"], row["proof"], row["channel"], row["placement"],
        row["bid_strategy"], row["cta"])) + " |" for row in data["messages"]]
    lines += ["", "# 가설"]
    lines += [f"- If {item['if']} → Then {item['then']} → Measured by {item['measured_by']}" for item in data["hypotheses"]]
    lines += ["", "# 포기 항목", *[f"- {item['item']}: {item['reason']}" for item in data["not_doing"]]]
    if data["warnings"]:
        lines += ["", "# 경고", *[f"- {item['message']}" for item in data["warnings"]]]
    return "\n".join(lines) + "\n"


def _save(context: StepContext) -> dict:
    loaded, draft = context.outputs["load"], context.outputs["draft"]
    data = _data(context, draft)
    # 수정 요청으로 다시 도는 저장은 이 실행이 앞서 만든 산출물의 새 버전이다.
    artifact_id = context.args.get("artifact_id") or (context.previous or {}).get("artifact_id")
    try:
        saved = versions.save_draft(context.workspace, context.ctx, artifact_type="strategy", artifact_id=artifact_id, data=data,
                                    title=context.args.get("title") or f"전략 · {loaded['title']}", deps=list(loaded["basis"]),
                                    basis=loaded["basis"], view_md=view(data))
    except artifact_types.ContractViolation as error:  # 초안 검사 뒤에 계약이 바뀐 경우
        raise StepFailed("전략이 계약 검사를 통과하지 못했다", error.violations) from error
    versions.mark_checked(context.workspace, context.ctx, saved["artifact_id"], saved["version"])
    return {"artifact_id": saved["artifact_id"], "version": saved["version"], "warnings": len(data["warnings"])}


def _cards(context: StepContext) -> list[tuple[str, int]]:
    saved = context.outputs["save"]
    return [(saved["artifact_id"], saved["version"])]


STEPS = {
    "load": {"run": _load, "reads": _basis},
    "draft": {"inputs": _inputs, "schema": _content_schema, "check": _check},
    "save": {"run": _save, "reads": _basis},
    "approve": {"cards": _cards},
}
