"""`lift.design`, `lift.analyze` (부록 C.5): 홀드아웃 설계와 증분 분석. 게이트가 없다(검사를 통과하면 "완료·안 읽음"에 나타난다).

수는 전부 계산기(`lift.design`, `lift.two_group`, `lift.geo_did`)가 낸다. 담당자는 분석의 해석(숫자 글자 없는 글)만 쓴다.
분석은 계산기를 돌린 기록을 증거(`calc`)로 남긴다: 미디어 플랜의 `measured` 증분 계수가 그 기록을 가리킨다.
"""
from __future__ import annotations

from .. import calc, imports
from ..calc import numbers
from ..contracts import artifact_types, recalc
from ..evidence import store as evidence
from ..runner.playbook import StepContext, StepFailed
from ..state import versions
from ..state.workspace import StateError, Workspace
from . import catalog, upstream

SCHEMA_VERSION = 1
PARAMS = ("baseline_rate", "mde_relative", "sample_per_group", "daily_users", "alpha", "power", "design_days", "observed_days")
KIND_OF_IMPORT = {found: kind for kind, found in recalc.IMPORT_KIND_OF.items()}  # 가져오기 종류 → 분석 종류


def _version(playbook_id: str) -> str:
    return next(entry["version"] for entry in catalog() if entry["id"] == playbook_id)


def _channel(context: StepContext) -> str:
    channel = context.args["channel"]
    if channel not in context.contracts.codes("channel_vocab", "/channels"):
        raise StepFailed(f"channel_vocab 계약에 없는 채널이다: {channel}")
    return channel


def _calculated(calculator_id: str, data: dict, table: dict | None, context: StepContext) -> dict:
    try:
        return calc.run(calculator_id, recalc.lift_input(data, table), context.contracts)
    except calc.CalcError as error:
        raise StepFailed("계산기가 입력을 받지 않는다", [{"field": "/params", "kind": "calc_input", "message": problem}
                                                 for problem in error.problems]) from error


def _data(context: StepContext, playbook_id: str, kind: str, **fields) -> dict:
    """증분 산출물의 내용. 종류에 맞는 결과 하나만 값이 있고 키 집합은 언제나 같다."""
    data = {"schema_version": SCHEMA_VERSION, "playbook_version": f"{playbook_id}@{_version(playbook_id)}",
            "contract_versions": context.contracts.versions(), "kind": kind, "channel": context.args["channel"],
            "media_plan_id": None, "import_evidence_id": None, "calc_evidence_id": None,
            "params": {key: context.args.get(key) for key in PARAMS}, "design": None, "two_group": None, "geo_did": None,
            "calculator": recalc.used(recalc.CALCULATOR_OF[kind]), "interpretation": None}
    return {**data, **fields}


def _shown(value: object) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "예" if value else "아니오"
    return numbers.shown(value)


def view(data: dict) -> str:
    """사람이 읽는 증분 분석(view.md). 수는 전부 계산기가 낸 필드 값을 틀에 끼운 것이다."""
    result = data[data["kind"]]
    titles = {"design": "홀드아웃 설계", "two_group": "2집단 홀드아웃 분석", "geo_did": "지역 전후 비교"}
    lines = [f"# {titles[data['kind']]} · {data['channel']}", "", "| 항목 | 값 |", "|---|---|"]
    lines += [f"| {key} | {_shown(value)} |" for key, value in result.items() if not isinstance(value, (dict, list))]
    if data["interpretation"]:
        lines += ["", "# 해석", data["interpretation"]["summary"], *[f"- {caution}" for caution in data["interpretation"]["cautions"]]]
    if result["warnings"]:
        lines += ["", "# 경고", *[f"- {item['message']}" for item in result["warnings"]]]
    return "\n".join(lines) + "\n"


def _stored(context: StepContext, data: dict, title: str) -> dict:
    artifact_id = context.args.get("artifact_id") or (context.previous or {}).get("artifact_id")
    try:
        saved = versions.save_draft(context.workspace, context.ctx, artifact_type="incrementality", artifact_id=artifact_id,
                                    title=context.args.get("title") or title, data=data, view_md=view(data),
                                    fixed=("channel",))  # 한 산출물은 한 채널의 실험이다(`pinned`)
    except artifact_types.ContractViolation as error:
        raise StepFailed("증분 분석이 저장 검사를 통과하지 못했다", error.violations) from error
    versions.mark_checked(context.workspace, context.ctx, saved["artifact_id"], saved["version"])
    return {"artifact_id": saved["artifact_id"], "version": saved["version"],
            "warnings": [item["kind"] for item in recalc.lift_warnings(data)]}


def pinned(project: str, args: dict) -> list[str]:
    """실행을 만들기 전에 본다: 고칠 증분 산출물(`artifact_id`)은 처음 만든 채널의 실험이다. 다른 채널의 실험은 새 산출물로 만든다.
    미디어 플랜의 근거 키(`<증분 분석>#/<종류>/incrementality_factor`)가 한 채널의 계수만 가리키게 하려는 것이다."""
    listed = versions.list_versions(Workspace(project), args["artifact_id"]) if args.get("artifact_id") else []
    if not listed:
        return []
    if listed[-1]["type"] != "incrementality":
        return [f"{args['artifact_id']} 는 증분 분석이 아니다({listed[-1]['type']})"]
    channel = versions.read_data(Workspace(project), args["artifact_id"], listed[-1]["version"])["channel"]
    if channel != args["channel"]:
        return [f"{args['artifact_id']} 는 {channel} 채널의 실험이다. {args['channel']} 채널의 실험은 새 산출물로 만든다(artifact_id 를 빼고 시작한다)"]
    return []


# ---- lift.design: 전부 코드 ----


def _plan(context: StepContext) -> dict:
    return upstream.basis(upstream.pick(context, "media_plan", "media_plan_id", approved=False))


def _design_load(context: StepContext) -> dict:
    plan, channel = _plan(context), _channel(context)
    channels = [item["channel"] for item in versions.read_data(context.workspace, plan["artifact_id"], plan["version"])["channels"]]
    if channel not in channels:
        raise StepFailed(f"미디어 플랜에 {channel} 채널이 없다. 플랜의 채널: {', '.join(channels)}")
    if (context.args.get("mde_relative") is None) == (context.args.get("sample_per_group") is None):
        raise StepFailed("mde_relative(검출하려는 상대 효과)와 sample_per_group(집단당 표본) 가운데 하나만 준다")
    return {"media_plan_id": plan["artifact_id"], "channel": channel}


def _design_compute(context: StepContext) -> dict:
    data = _data(context, "lift.design", "design")
    return {"design": _calculated("lift.design", data, None, context)}


def _design_save(context: StepContext) -> dict:
    loaded = context.outputs["load"]
    data = _data(context, "lift.design", "design", media_plan_id=loaded["media_plan_id"], design=context.outputs["compute"]["design"])
    return _stored(context, data, f"홀드아웃 설계 · {loaded['channel']}")


DESIGN_STEPS = {
    "load": {"run": _design_load, "reads": _plan},
    "compute": {"run": _design_compute},
    "save": {"run": _design_save},
}


# ---- lift.analyze ----


def precheck(project: str, args: dict) -> list[str]:
    """실행을 만들기 전에 본다(부록 C.5 의 선행 조건): 가져온 증분 CSV 가 있어야 시작한다."""
    try:
        table = imports.table(project, args["import_evidence_id"])
    except (StateError, ValueError) as error:
        return [str(error), *pinned(project, args)]
    if table["kind"] not in KIND_OF_IMPORT:
        return [f"{args['import_evidence_id']} 는 증분 CSV 가 아니다({table['kind']}). 2집단 홀드아웃이나 지역 전후 비교 CSV 를 가져온다"]
    return pinned(project, args)


def _source(context: StepContext) -> dict:
    """분석할 증분 CSV 의 증거: 종류와 내용 해시. 저장한 뒤 바뀐 파일은 쓰지 않는다."""
    evidence_id = context.args["import_evidence_id"]
    try:
        table = imports.table(context.project, evidence_id)
    except ValueError as error:  # 모양이 틀린 증거 ID
        raise StepFailed(str(error)) from error
    if table["kind"] not in KIND_OF_IMPORT:
        raise StepFailed(f"{evidence_id} 는 증분 CSV 가 아니다({table['kind']}). 2집단 홀드아웃이나 지역 전후 비교 CSV 를 가져온다")
    with Workspace(context.project).read() as db:
        found = evidence.for_check(db, context.project, evidence_id)
    return {"evidence_id": evidence_id, "kind": KIND_OF_IMPORT[table["kind"]], "content_hash": found["content_hash"]}


def _analysis(context: StepContext, kind: str, **fields) -> dict:
    return _data(context, "lift.analyze", kind, import_evidence_id=context.args["import_evidence_id"],
                 media_plan_id=context.args.get("media_plan_id"), **fields)


def _analyze_load(context: StepContext) -> dict:
    source = _source(context)
    plan_id = context.args.get("media_plan_id")
    if plan_id and versions.get(context.workspace, plan_id)["type"] != "media_plan":
        raise StepFailed(f"{plan_id} 는 미디어 플랜이 아니다")
    return {**source, "channel": _channel(context)}


def _analyze_compute(context: StepContext) -> dict:
    loaded = context.outputs["load"]
    data = _analysis(context, loaded["kind"])
    table = imports.table(context.project, loaded["evidence_id"], recalc.IMPORT_KIND_OF[loaded["kind"]])
    return {"kind": loaded["kind"], "result": _calculated(recalc.CALCULATOR_OF[loaded["kind"]], data, table, context)}


def _interpret_inputs(context: StepContext) -> dict:
    computed = context.outputs["compute"]
    return {"channel": context.args["channel"], "kind": computed["kind"], "result": computed["result"],
            "params": {key: context.args[key] for key in recalc.PARAMS_OF[computed["kind"]] if key in context.args}}


def _interpret_schema(context: StepContext) -> dict:
    text = {"type": "string", "minLength": 1}
    return {"type": "object", "required": ["summary", "cautions"], "additionalProperties": False, "properties": {
        "summary": {**text, "description": "결과를 어떻게 읽을지. 숫자 글자를 쓰지 않는다"},
        "cautions": {"type": "array", "items": text, "description": "결과를 쓸 때 조심할 것. 경고마다 하나씩. 숫자 글자를 쓰지 않는다"}}}


def _interpret_check(context: StepContext, result: dict) -> list[dict]:
    texts = [("/summary", result["summary"]), *[(f"/cautions/{index}", text) for index, text in enumerate(result["cautions"])]]
    return [{"field": field, "kind": "number_in_text", "message": recalc.NUMBER_IN_TEXT} for field, text in texts if recalc.has_number(text)]


def _analyze_save(context: StepContext) -> dict:
    loaded, computed = context.outputs["load"], context.outputs["compute"]
    kind, calculator_id = computed["kind"], recalc.CALCULATOR_OF[computed["kind"]]
    data = _analysis(context, kind, interpretation=context.outputs["interpret"], **{kind: computed["result"]})
    record = {"calculator_id": calculator_id, "calculator_version": data["calculator"]["version"], "channel": loaded["channel"],
              "input_evidence_id": loaded["evidence_id"], "input_content_hash": loaded["content_hash"],
              "params": recalc.lift_params(data), "output": computed["result"]}
    saved_record = evidence.save_calc(context.project, context.ctx, record=record, title=f"{calculator_id} · {loaded['channel']}")
    stored = _stored(context, {**data, "calc_evidence_id": saved_record["evidence_id"]}, f"증분 분석 · {loaded['channel']}")
    # 결과의 수가 가져온 파일에서 다시 계산한 값과 같았다(저장 검사): 그 파일의 증거를 대조 통과 등급으로 올린다.
    evidence.mark_matched(context.project, context.ctx, loaded["evidence_id"])
    return {**stored, "calc_evidence_id": saved_record["evidence_id"],
            "incrementality_factor": computed["result"]["incrementality_factor"]}


ANALYZE_STEPS = {
    "load": {"run": _analyze_load, "reads": _source},
    "compute": {"run": _analyze_compute, "reads": _source},
    "interpret": {"inputs": _interpret_inputs, "schema": _interpret_schema, "check": _interpret_check},
    "save": {"run": _analyze_save, "reads": _source},
}
