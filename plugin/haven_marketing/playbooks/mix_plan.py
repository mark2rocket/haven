"""`mix.plan` (부록 C.5): 승인된 전략 아래에 미디어 플랜(배분표와 예측)을 만든다.

플래너는 비중과, 근거가 없는 가정치의 추정값, 그리고 서술만 낸다. 수는 전부 계산기(`mix.allocate`, `mix.forecast`)가 낸다.
가정치의 출처는 코드가 붙인다: 인자로 온 값은 `user_input`(또는 `benchmark`), 가져온 성과에서 구한 값은 `imported`,
증분 분석에서 온 증분 계수는 `measured`, 플래너가 낸 값은 `llm_guess` 다. 플래너는 출처를 정할 수 없다.
"""
from __future__ import annotations

from .. import imports, media_plan
from ..calc import CalcError, mix, numbers
from ..contracts import artifact_types, recalc
from ..evidence import store as evidence
from ..runner.playbook import StepContext, StepFailed
from ..state import projects, versions
from . import catalog, upstream

SCHEMA_VERSION = 1
GUESSED = recalc.ASSUMPTION_KEYS  # 근거가 없으면 플래너가 추정하는 것. 객단가(aov)만 비워 둘 수 있다
_KINDS = {"cpm": "money", "ctr": "rate", "cvr": "rate", "aov": "money", "incrementality": "rate"}
_RESULT_FIELDS = {"/rationale/summary": "/summary"}


def _playbook_version() -> str:
    return next(entry["version"] for entry in catalog() if entry["id"] == "mix.plan")


def _usable(key: str, value: float | None) -> bool:
    """가져온 관측값을 가정치로 쓸 수 있는가: 계산기가 받는 범위 안이어야 한다(CPM 은 0 보다 크고, 비율은 0~1)."""
    if value is None:
        return False
    return value > 0 if key == "cpm" else 0 <= value <= 1 if key in ("ctr", "cvr") else value >= 0


def _performance(context: StepContext) -> dict | None:
    """가정치의 근거로 쓸 성과 CSV: 인자가 가리킨 것, 없으면 가장 나중에 가져온 것. 없어도 된다."""
    wanted = context.args.get("import_evidence_id")
    found = [item for item in imports.list_all(context.project) if item["kind"] == "performance"]
    if wanted:
        chosen = next((item for item in found if item["evidence_id"] == wanted), None)
        if chosen is None:
            raise StepFailed(f"가져온 성과 CSV 가 아니다: {wanted}")
        return chosen
    return found[-1] if found else None


def _measured(context: StepContext) -> dict[str, dict]:
    """채널 → 가장 나중의 증분 분석(유효 버전)이 낸 증분 계수."""
    found: dict[str, dict] = {}
    for item in upstream.effective(context, "incrementality", approved=False):
        data = versions.read_data(context.workspace, item["artifact_id"], item["version"])
        if data["kind"] != "design":
            found[data["channel"]] = {"artifact_id": item["artifact_id"], "version": item["version"], "kind": data["kind"],
                                      "evidence_id": data["calc_evidence_id"], "value": data[data["kind"]]["incrementality_factor"]}
    return found


def _basis(context: StepContext) -> dict:
    strategy = upstream.pick(context, "strategy", "strategy_id", approved=True)
    brief_id = versions.read_data(context.workspace, strategy["artifact_id"], strategy["version"])["brief_id"]
    performance = _performance(context)
    return {"strategy": upstream.basis(strategy), "brief": upstream.basis(versions.get(context.workspace, brief_id)),
            "performance": performance and performance["evidence_id"], "measured": _measured(context)}


def _load(context: StepContext) -> dict:
    """입력 확인: 전략의 채널, 브리프의 예산·기간, 인자·가져온 성과·증분 분석에서 온 가정치."""
    basis = _basis(context)
    strategy = versions.read_data(context.workspace, basis["strategy"]["artifact_id"], basis["strategy"]["version"])
    brief = versions.read_data(context.workspace, basis["brief"]["artifact_id"], basis["brief"]["version"])
    args = context.args
    budget = brief.get("budget") if isinstance(brief.get("budget"), dict) else {}
    total_budget = args.get("total_budget", budget.get("amount"))
    currency = args.get("currency") or budget.get("currency") or projects.load(context.project)["currency"]
    if not isinstance(total_budget, (int, float)) or isinstance(total_budget, bool) or total_budget <= 0:
        raise StepFailed("총예산이 없다. 브리프의 예산을 채우거나 인자 total_budget 을 준다")
    vocab = context.contracts.codes("channel_vocab", "/channels")
    given = {item["channel"]: item for item in args.get("channels", [])}
    channels = list(dict.fromkeys([*[message["channel"] for message in strategy["messages"]], *given]))
    unknown = [channel for channel in channels if channel not in vocab]
    if unknown:
        raise StepFailed(f"channel_vocab 계약에 없는 채널이다: {', '.join(unknown)}")
    shares = [given.get(channel, {}).get("share") for channel in channels]
    if any(share is not None for share in shares) and any(share is None for share in shares):
        raise StepFailed("비중은 모든 채널에 주거나 전부 생략한다(생략하면 플래너가 제안한다)")

    known: dict[str, dict] = {channel: {} for channel in channels}
    for channel, found in basis["measured"].items():
        if channel in known:
            known[channel]["incrementality"] = media_plan.assumption(found["value"], "measured", found["evidence_id"])
    if basis["performance"]:
        table = imports.table(context.project, basis["performance"], "performance")
        period = {"date_from": args.get("date_from"), "date_to": args.get("date_to")}
        for channel in channels:
            row = recalc.observed(table, channel, currency, context.contracts, **period)
            for key in mix.RATES:
                if row is not None and _usable(key, row[key]):
                    known[channel][key] = media_plan.assumption(row[key], "imported", basis["performance"], **period)
    for index, item in enumerate(args.get("assumptions", [])):
        if item["channel"] not in known:
            raise StepFailed(f"assumptions[{index}]: 이 플랜에 없는 채널이다: {item['channel']}")
        known[item["channel"]][item["key"]] = media_plan.assumption(item["value"], item.get("source", "user_input"))
    return {
        "strategy_id": basis["strategy"]["artifact_id"], "strategy_version": basis["strategy"]["version"],
        "brief_id": basis["brief"]["artifact_id"], "brief_fields": [key for key in ("budget", "period") if key in brief],
        "title": versions.get(context.workspace, basis["strategy"]["artifact_id"])["title"], "currency": currency,
        "total_budget": total_budget, "period": brief.get("period") if isinstance(brief.get("period"), dict) else None,
        "channels": [{"channel": channel, "share": given.get(channel, {}).get("share"),
                      "min_share": given.get(channel, {}).get("min_share"), "max_share": given.get(channel, {}).get("max_share"),
                      "known": known[channel]} for channel in channels],
        "measured_from": {channel: f"{found['artifact_id']}#/{found['kind']}/incrementality_factor"
                          for channel, found in basis["measured"].items() if channel in known},
        "strategy": {"positioning": strategy["positioning"], "kpis": [kpi["name"] for kpi in strategy["kpis"]],
                     "messages": [{key: message[key] for key in ("channel", "placement", "bid_strategy", "message")}
                                  for message in strategy["messages"]]},
    }


# ---- assume: 비중, 추정값, 서술 ----


def _inputs(context: StepContext) -> dict:
    loaded = context.outputs["load"]
    labels = context.contracts.get("channel_vocab")["channels"]
    current = None
    if context.args.get("artifact_id"):
        latest = versions.read_data(context.workspace, context.args["artifact_id"])
        current = {"channels": [{"channel": item["channel"], "share": item["share"]} for item in latest["channels"]],
                   "rationale": latest["rationale"]}
    return {"request": context.args.get("request"), "plan": {key: loaded[key] for key in ("currency", "total_budget", "period")},
            "strategy": loaded["strategy"],
            "channels": [{"channel": item["channel"], "label": labels[item["channel"]]["label"], "share": item["share"],
                          "min_share": item["min_share"], "max_share": item["max_share"],
                          "known": {key: {"value": given["value"], "source": given["source"]} for key, given in item["known"].items()},
                          "estimate": [key for key in GUESSED if key not in item["known"]]} for item in loaded["channels"]],
            "current": current}


def _schema(context: StepContext) -> dict:
    channels = [item["channel"] for item in context.outputs["load"]["channels"]]
    number = {"type": ["number", "null"], "minimum": 0}
    return {"type": "object", "required": ["summary", "channels"], "additionalProperties": False, "properties": {
        "summary": {"type": "string", "minLength": 1, "description": "이렇게 나눈 까닭. 숫자 글자를 쓰지 않는다"},
        "channels": {"type": "array", "minItems": len(channels), "maxItems": len(channels), "items": {
            "type": "object", "required": ["channel", "share", "cpm", "ctr", "cvr", "aov", "incrementality", "reason"],
            "additionalProperties": False,
            "properties": {"channel": {"enum": channels}, "share": {**number, "maximum": 1, "description": "비중(0~1). 합은 1"},
                           "cpm": {**number, "description": "노출 천 회당 비용"}, "ctr": {**number, "maximum": 1},
                           "cvr": {**number, "maximum": 1}, "aov": {**number, "description": "객단가. 모르면 null"},
                           "incrementality": {**number, "maximum": 1, "description": "증분 계수(0~1)"},
                           "reason": {"type": "string", "minLength": 1, "description": "이 채널에 이만큼 두는 까닭. 숫자 글자를 쓰지 않는다"}}}}}}


def _plan(context: StepContext, result: dict) -> tuple[dict, list[dict]]:
    """플래너의 결과와 확인한 입력으로 만든 미디어 플랜의 입력 필드와 서술. 둘째 값은 결과에서 빠진 것들(위반)."""
    loaded = context.outputs["load"]
    answers = {item["channel"]: (index, item) for index, item in enumerate(result["channels"])}
    problems, channels = [], []
    for item in loaded["channels"]:
        if item["channel"] not in answers:
            problems.append({"field": "/channels", "kind": "channels", "message": f"{item['channel']} 채널이 없다. 채널마다 한 줄씩 낸다"})
            continue
        index, answer = answers[item["channel"]]
        share = item["share"] if item["share"] is not None else answer["share"]
        if share is None:
            problems.append({"field": f"/channels/{index}/share", "kind": "required", "message": "비중이 없다"})
            continue
        assumptions = {}
        for key in GUESSED:
            if key in item["known"]:
                assumptions[key] = item["known"][key]
            elif answer[key] is not None:
                # 추정값은 정한 자릿수로 반올림해 싣는다(부록 L). 출처는 코드가 붙인다.
                assumptions[key] = media_plan.assumption(numbers.rounded(answer[key], _KINDS[key]), mix.GUESS)
            elif key == "aov":
                assumptions[key] = None
            else:
                problems.append({"field": f"/channels/{index}/{key}", "kind": "required",
                                 "message": f"{key} 의 근거 있는 값이 없다. 추정값을 낸다"})
        channels.append({"channel": item["channel"], "share": numbers.rounded(share, "share") if item["share"] is None else share,
                         "min_share": item["min_share"], "max_share": item["max_share"], "assumptions": assumptions})
    inputs = {"strategy_id": loaded["strategy_id"], "brief_id": loaded["brief_id"], "currency": loaded["currency"],
              "total_budget": loaded["total_budget"], "period": loaded["period"], "channels": channels,
              "rationale": {"summary": result["summary"], "channels": [
                  {"channel": item["channel"], "reason": answers[item["channel"]][1]["reason"]} for item in channels]}}
    return inputs, problems


def _data(context: StepContext, result: dict) -> dict:
    inputs, problems = _plan(context, result)
    if problems:
        raise StepFailed("플래너의 결과에 빠진 것이 있다", problems)
    try:
        computed = recalc.compute_plan(inputs, context.contracts)
    except CalcError as error:
        raise StepFailed("계산기가 입력을 받지 않는다", [{"field": "/channels", "kind": "calc_input", "message": problem}
                                                 for problem in error.problems]) from error
    return {"schema_version": SCHEMA_VERSION, "playbook_version": f"mix.plan@{_playbook_version()}",
            "contract_versions": context.contracts.versions(), **inputs, **computed}


def _check(context: StepContext, result: dict) -> list[dict]:
    """저장 검사와 같은 검사를 미리 돈다: 합계·상하한, 계산기가 받는 범위, 서술의 숫자, 가져온 값과 측정값의 대조."""
    try:
        data = _data(context, result)
        with context.workspace.read() as db:
            artifact_types.check("media_plan", data, context.contracts,
                                 evidence=lambda evidence_id: evidence.for_check(db, context.project, evidence_id))
    except StepFailed as failed:
        return failed.violations
    except artifact_types.ContractViolation as error:
        # 플랜의 자리(/rationale/…)를 플래너가 낸 결과의 자리로 바꿔 알려 준다.
        return [{**item, "field": _RESULT_FIELDS.get(item["field"], item["field"].replace("/rationale/channels/", "/channels/"))}
                for item in error.violations]
    return []


# ---- compute, save ----


def _compute(context: StepContext) -> dict:
    """계산: 배분과 예측. 수는 전부 여기서(계산기에서) 나온다."""
    data = _data(context, context.outputs["assume"])
    return {"data": data, "warnings": [item["kind"] for item in recalc.plan_warnings(data)]}


def _save(context: StepContext) -> dict:
    loaded, data = context.outputs["load"], context.outputs["compute"]["data"]
    deps = [f"{loaded['strategy_id']}#/messages", *[f"{loaded['brief_id']}#/{key}" for key in loaded["brief_fields"]]]
    deps += [key for channel, key in loaded["measured_from"].items()
             if any(item["channel"] == channel and (item["assumptions"]["incrementality"] or {}).get("source") == mix.MEASURED
                    for item in data["channels"])]
    # 수정 요청으로 다시 도는 저장은 이 실행이 앞서 만든 산출물의 새 버전이다.
    artifact_id = context.args.get("artifact_id") or (context.previous or {}).get("artifact_id")
    try:
        saved = media_plan.save(context.workspace, context.ctx, data, deps=deps, artifact_id=artifact_id,
                                title=context.args.get("title") or f"미디어 플랜 · {loaded['title']}")
    except artifact_types.ContractViolation as error:  # 검사 뒤에 가져온 파일이나 계약이 바뀐 경우
        raise StepFailed("미디어 플랜이 저장 검사를 통과하지 못했다", error.violations) from error
    return {"artifact_id": saved["artifact_id"], "version": saved["version"], "warnings": context.outputs["compute"]["warnings"]}


def _cards(context: StepContext) -> list[tuple[str, int]]:
    saved = context.outputs["save"]
    return [(saved["artifact_id"], saved["version"])]


STEPS = {
    "load": {"run": _load, "reads": _basis},
    "assume": {"inputs": _inputs, "schema": _schema, "check": _check},
    "compute": {"run": _compute},
    "save": {"run": _save, "reads": _basis},
    "approve": {"cards": _cards},
}
