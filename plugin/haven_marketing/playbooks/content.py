"""콘텐츠 담당의 비게이트 산출물. 고정 단계에서 읽은 원본과 저장할 때의 원본이 같아야 한다."""
from __future__ import annotations

from ..calc import copy
from ..contracts import artifact_types, content as schema
from ..evidence import store as evidence
from ..runner.playbook import StepFailed
from ..state import versions
from . import FIXED, find, upstream


def _load(context, *parents):
    result = {"basis": {}, "versions": {}, "contract_versions": context.contracts.versions()}
    if target := context.args.get("artifact_id"):
        latest = versions.list_versions(context.workspace, target)[-1]
        if latest["archived"]:
            raise StepFailed("보관한 산출물은 수정할 수 없다")
        result["expected_version"] = latest["version"] + 1
    for kind, arg in parents:
        item = upstream.pick(context, kind, arg, approved=kind in ("strategy", "brief"))
        if item["stale"]:
            raise StepFailed(f"{kind}의 근거가 낡았다. 먼저 확인한다")
        result[arg] = item["artifact_id"]
        result["versions"][arg] = item["version"]
        result[kind], basis = versions.read_fields(context.workspace, item["artifact_id"], item["version"], [""])
        result["basis"].update(basis)
    return result


def _inputs(context):
    kit = context.contracts.get("brand_kit")
    return evidence.untrusted("content", request=context.args.get("request"), **context.outputs,
                              brand={k: kit[k] for k in ("tone_rules", "reference_examples", "banned_words")})


def _metadata(context, name):
    return {"schema_version": 1, "playbook_version": name + "@" + find(name).version,
            "contract_versions": context.outputs["load"].get("contract_versions", {})}


def _save(context, kind, data, load, view):
    loaded = context.outputs["load"]

    def recheck(tx):
        current = load(context.in_tx(tx))
        if current["contract_versions"] != loaded.get("contract_versions"):
            raise StepFailed("작성에 사용한 계약이 바뀌었다. 처음부터 다시 실행한다")
        # 수정 대상의 다음 번호는 초안을 저장하면 바뀐다. 번호 경합은 save_draft 가 검사한다.
        current.pop("expected_version", None)
        if current != {k: v for k, v in loaded.items() if k != "expected_version"}:
            raise StepFailed("작성 중 상위 산출물이 바뀌었다. 처음부터 다시 실행한다")

    basis = loaded["basis"]
    previous = context.previous or {}
    target = context.args.get("artifact_id") or previous.get("artifact_id")
    # 이 실행이 같은 산출물을 이미 저장했으면(검수 다시 요청 뒤 다시 저장) 그 판의 다음 번호다. 대상이 바뀌었거나 처음이면
    # 대상을 읽은 때의 다음 번호다. 어느 쪽이든 그 사이 다른 작성자가 저장했으면 save_draft 가 멈춘다.
    if previous.get("version") and previous.get("artifact_id") == target:
        expected = previous["version"] + 1
    else:
        expected = loaded.get("expected_version", 1)
    saved = versions.save_draft(context.workspace, context.ctx, artifact_type=kind, data=data, deps=list(basis), basis=basis,
                                expected_version=expected,
                                title=find(data["playbook_version"].split("@")[0]).title,
                                artifact_id=target,
                                view_md=view, recheck=recheck)
    versions.mark_checked(context.workspace, context.ctx, saved["artifact_id"], saved["version"], recheck=recheck)
    return {"artifact_id": saved["artifact_id"], "version": saved["version"]}


def _strategy(context):
    loaded = _load(context, ("strategy", "strategy_id"))
    brief_id = loaded["strategy"]["brief_id"]
    item = versions.get(context.workspace, brief_id)
    if item["archived"] or item["stale"] or item["status"] != "approved":
        raise StepFailed("전략의 브리프를 다시 확인한다")
    brief, basis = versions.read_fields(context.workspace, brief_id, item["version"], [""])
    loaded["basis"].update(basis)
    loaded["versions"]["brief_id"] = item["version"]
    return {**loaded, "brief_id": brief_id, "brief": brief}


def _angles(context, answer):
    types = [item["angle_type"] for item in answer["candidates"]]
    wanted = context.args.get("angle_type")
    if len(set(types)) != 5 or (wanted and wanted not in types):
        return [{"field": "/candidates", "kind": "angles", "message": "지정한 유형을 포함해 서로 다른 다섯 앵글을 낸다",
                 "allowed": FIXED["angle_type"]}]
    return []


def _select(context):
    scores = context.outputs["score"]["scores"]
    best = max(range(len(scores)), key=lambda i: scores[i]["fit"] + scores[i]["feasibility"])
    return {"angle_type": context.args.get("angle_type") or context.outputs["angles"]["candidates"][best]["angle_type"]}


def _plan(context, draft):
    loaded = context.outputs["load"]
    message = next((item for item in loaded["strategy"]["messages"] if item["id"] == draft["message_id"]), {})
    return {**_metadata(context, "content.plan"), "strategy_id": loaded["strategy_id"], "brief_id": loaded["brief_id"],
            **context.outputs["angles"], **context.outputs["score"], **context.outputs["select"], **draft,
            **{key: message.get(key) for key in ("channel", "placement", "cta")}}


def _validate(context, kind, data):
    try:
        with context.workspace.read() as db:
            artifact_types.check(kind, data, context.contracts, lambda eid: evidence.for_check(db, context.project, eid))
    except artifact_types.ContractViolation as error:
        return error.violations
    return []


def _save_plan(context):
    data = _plan(context, context.outputs["outline"])
    view = [f"# {data['purpose']}", data["target"], f"{data['channel']} · {data['placement']} · {data['cta']}"]
    for angle, score in zip(data["candidates"], data["scores"]):
        view.append(f"- {angle['angle_type']} · {angle['idea']} ({score['fit']} + {score['feasibility']}) {score['reason']}")
    view += ["## " + data["angle_type"], *data["stages"], data["metric"]]
    return _save(context, "content_plan", data, _strategy, "\n".join(view))


PLAN = {
    "load": {"run": _strategy, "reads": _strategy},
    "angles": {"inputs": lambda c: {**_inputs(c), "angle_type": c.args.get("angle_type")},
               "schema": lambda c: schema.ANGLES, "check": _angles},
    "score": {"inputs": _inputs, "schema": lambda c: schema.SCORES},
    "select": {"run": _select},
    "outline": {"inputs": _inputs, "schema": lambda c: schema.OUTLINE,
                "check": lambda c, draft: _validate(c, "content_plan", _plan(c, draft))},
    "save": {"run": _save_plan, "reads": _strategy},
}


def _load_plan(context):
    return _load(context, ("content_plan", "plan_id"))


def _format(context):
    return {"format": context.outputs["load"]["content_plan"]["format"]}


def _frame(context):
    return {"frame": context.args.get("frame", "PAS")}


def _variant_schema(context):
    count = context.args.get("count", 2)
    spec = copy.LONG if context.outputs["format"]["format"] == "longform" else copy.SHORT
    return schema.record(variants={"type": "array", "minItems": count, "maxItems": count, "items": spec},
                         selected={"type": "integer", "minimum": 0, "maximum": count - 1})


def _copy(context, draft):
    loaded = context.outputs["load"]
    plan = loaded["content_plan"]
    variants, excluded, selected = [], [], 0
    with context.workspace.read() as db:
        def lookup(eid):
            return evidence.for_check(db, context.project, eid)
        for index, variant in enumerate(draft["variants"]):
            fields = copy.missing_sources(variant, context.contracts.get("channel_vocab"), lookup)
            if fields:
                excluded.append(dict(index=index, fields=fields, reason="evidence"))
                continue
            if index == draft["selected"]:
                selected = len(variants)
            variants.append(variant)
    data = {**_metadata(context, "copy.write"), "plan_id": loaded["plan_id"], **context.outputs["frame"],
            "variants": variants, "selected": selected, "excluded": excluded,
            **{k: plan[k] for k in ("channel", "placement", "format", "brief_id", "hypothesis_id")}}
    return {**data, "qa": copy.qa(data, context.contracts)}


def _validate_copy(context, draft):
    data = _copy(context, draft)
    if not data["variants"]:
        return [{"field": f"/variants/{row['index']}/{field}/evidence_ids", "kind": "evidence",
                 "message": "온전한 L2 이상 증거가 필요하다"} for row in data["excluded"] for field in row["fields"]]
    return _validate(context, "copy", data)


def _save_copy(context):
    data = _copy(context, context.outputs["write"])
    lines = ["# " + data["frame"]]
    for i, item in enumerate(data["variants"]):
        lines.append(f"## 변형 {i + 1}" + (" · 선택" if data["selected"] == i else ""))
        for _, line in copy.lines(item):
            marks = " ".join(f"[E:{eid}]" for eid in line["evidence_ids"])
            lines.append(f"{line.get('text') or line['code']} {marks}".rstrip())
    lines.extend(f"증거 부족으로 제외한 변형 {v['index'] + 1} · {', '.join(v['fields'])}" for v in data["excluded"])
    return _save(context, "copy", data, _load_plan, "\n".join(lines))


COPY = {
    "load": {"run": _load_plan, "reads": _load_plan},
    "format": {"run": _format},
    "frame": {"run": _frame},
    "write": {"inputs": lambda c: {**_inputs(c), "limits": c.contracts.get("channel_vocab")["text_limits"]},
              "schema": _variant_schema, "check": _validate_copy},
    "save": {"run": _save_copy, "reads": _load_plan},
}


def _load_copy(context):
    loaded = _load(context, ("content_plan", "plan_id"), ("copy", "copy_id"))
    if loaded["copy"]["plan_id"] != loaded["plan_id"]:
        raise StepFailed("선택한 기획의 카피를 지정한다")
    return loaded


def _creative(context, templates):
    loaded = context.outputs["load"]
    return {**_metadata(context, "creative.brief"), "copy_id": loaded["copy_id"],
            **{k: loaded["copy"][k] for k in ("plan_id", "brief_id", "hypothesis_id", "selected")},
            **context.outputs["direction"], **templates}


def _save_brief(context):
    data = _creative(context, context.outputs["templates"])
    lines = ["# " + data["visual_direction"], data["source_requirements"], *data["forbidden"], *data["template_ids"]]
    return _save(context, "creative_brief", data, _load_copy, "\n".join(lines))


BRIEF = {
    "load": {"run": _load_copy, "reads": _load_copy},
    "direction": {"inputs": _inputs, "schema": lambda c: schema.DIRECTION},
    "templates": {"inputs": _inputs, "schema": lambda c: schema.TEMPLATES,
                  "check": lambda c, d: _validate(c, "creative_brief", _creative(c, d))},
    "save": {"run": _save_brief, "reads": _load_copy},
}
