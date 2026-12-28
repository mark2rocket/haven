"""`mix.plan` (부록 C.5): 승인된 전략 아래에 미디어 플랜(배분표와 예측)을 만든다.

담당자는 비중과, 근거가 없는 가정치의 추정값, 그리고 서술만 낸다. 수는 전부 계산기(`mix.allocate`, `mix.forecast`)가 낸다.
가정치의 출처는 코드가 붙인다: 인자로 온 값은 `user_input`(또는 `benchmark`), 가져온 성과에서 구한 값은 `imported`,
증분 분석에서 온 증분 계수는 `measured`, 담당자가 낸 값은 `llm_guess` 다. 담당자는 출처를 정할 수 없다.
"""
from __future__ import annotations

from datetime import date

from .. import imports, media_plan
from ..calc import CalcError, mix, numbers
from ..contracts import artifact_types, recalc
from ..evidence import store as evidence
from ..runner.playbook import StepContext, StepFailed
from ..state import projects, versions
from ..state.workspace import Workspace
from . import catalog, upstream

SCHEMA_VERSION = 1
GUESSED = recalc.ASSUMPTION_KEYS  # 근거가 없으면 담당자가 추정하는 것. 객단가(aov)만 비워 둘 수 있다
_KINDS = {"cpm": "money", "ctr": "rate", "cvr": "rate", "aov": "money", "incrementality": "rate"}
_RESULT_FIELDS = {"/rationale/summary": "/summary"}


def _playbook_version() -> str:
    return next(entry["version"] for entry in catalog() if entry["id"] == "mix.plan")


def _usable(key: str, value: float | None) -> bool:
    """가져온 관측값을 가정치로 쓸 수 있는가: 계산기가 받는 범위 안이어야 한다(CPM 은 0 보다 크고, 비율은 0~1)."""
    if value is None:
        return False
    return value > 0 if key == "cpm" else 0 <= value <= 1 if key in ("ctr", "cvr") else value >= 0


def _performance(context: StepContext, currency: str) -> dict | None:
    """가정치의 근거로 쓸 성과 CSV: 인자가 가리킨 것, 없으면 빼지 않은 같은 통화의 가장 나중 파일. 없어도 된다.
    가져온 금액은 가져올 때의 프로젝트 통화다(부록 I). 가리킨 파일의 통화가 다르면 멈춘다(환산하지도, 추정으로 바꾸지도 않는다)."""
    wanted = context.args.get("import_evidence_id")
    found = [item for item in imports.list_all(context.project) if item["kind"] == "performance"]
    if wanted:
        chosen = next((item for item in found if item["evidence_id"] == wanted), None)
        if chosen is None:
            raise StepFailed(f"가져온 성과 CSV 가 아니다: {wanted}")
        if chosen["currency"] != currency:
            raise StepFailed(f"가져온 파일 {wanted} 의 통화({chosen['currency']})가 이 플랜의 통화({currency})와 다르다. 같은 통화의 파일을 쓴다")
        return chosen
    same = [item for item in found if not item["excluded"] and item["currency"] == currency]
    return same[-1] if same else None


def _currency(context: StepContext, brief: dict) -> str:
    """플랜의 통화: 브리프 예산의 통화(없으면 프로젝트의 것). 인자 currency 는 그것과 같을 때만 받는다(환산하지 않는다)."""
    budget = brief.get("budget") if isinstance(brief.get("budget"), dict) else {}
    currency = budget.get("currency") or projects.load(context.project)["currency"]
    wanted = context.args.get("currency")
    if wanted and wanted != currency:
        raise StepFailed(f"인자 currency({wanted})가 브리프 예산의 통화({currency})와 다르다. 통화를 바꾸려면 브리프를 고친다(금액을 환산하지 않는다)")
    return currency


def precheck(project: str, args: dict) -> list[str]:
    """실행을 만들기 전에 보는 인자: 같은 채널·같은 가정치를 두 번 주거나 달력에 없는 날짜, 뒤집힌 기간은 시작하지 않는다."""
    problems = []
    names = [item["channel"] for item in args.get("channels", [])]
    cells = [(item["channel"], item["key"]) for item in args.get("assumptions", [])]
    for label, found in (("channels", names), ("assumptions", cells)):
        repeated = sorted({item for item in found if found.count(item) > 1}, key=str)
        if repeated:
            problems.append(f"{label}: 같은 항목이 두 번 있다: {', '.join(map(str, repeated))}")
    days = {}
    for key in ("date_from", "date_to"):
        if args.get(key) is not None:
            try:
                days[key] = date.fromisoformat(args[key])
            except ValueError:
                problems.append(f"{key}: 달력에 없는 날짜다: {args[key]}")
    if len(days) == 2 and days["date_from"] > days["date_to"]:
        problems.append("date_from 이 date_to 보다 뒤다")
    return problems


def _measured(context: StepContext) -> dict[str, dict]:
    """채널 → 가장 나중의 증분 분석(유효 버전)이 낸 증분 계수와, 그것을 읽은 근거(키와 해시).
    `held` 는 자동으로 반영하지 않는 까닭이다: 결과에 경고가 있거나(사용자가 확인하고 반영한다), 분석한 뒤에 원본 파일이 바뀌었다."""
    found: dict[str, dict] = {}
    for item in upstream.effective(context, "incrementality", approved=False):
        data = versions.read_data(context.workspace, item["artifact_id"], item["version"])
        if data["kind"] == "design":
            continue
        data, read = versions.read_fields(context.workspace, item["artifact_id"], item["version"],
                                          [f"/{data['kind']}/incrementality_factor"])
        held = sorted({warning["kind"] for warning in recalc.lift_warnings(data)})
        with Workspace(context.project).read() as db:
            record = evidence.for_check(db, context.project, data["calc_evidence_id"])
            if record is None or record["calc"] is None or recalc.measurement_problem(
                    record["calc"], lambda evidence_id: evidence.for_check(db, context.project, evidence_id)):
                held.append("snapshot_changed")
        found[data["channel"]] = {"artifact_id": item["artifact_id"], "version": item["version"], "kind": data["kind"],
                                  "evidence_id": data["calc_evidence_id"], "value": data[data["kind"]]["incrementality_factor"],
                                  "basis": read, "held": held}
    return found


def _basis(context: StepContext) -> dict:
    strategy = upstream.pick(context, "strategy", "strategy_id", approved=True)
    brief_id = versions.read_data(context.workspace, strategy["artifact_id"], strategy["version"])["brief_id"]
    brief = versions.get(context.workspace, brief_id)
    currency = _currency(context, versions.read_data(context.workspace, brief_id, brief["version"]))
    performance = _performance(context, currency)
    return {"strategy": upstream.basis(strategy), "brief": upstream.basis(brief), "currency": currency,
            "performance": performance and performance["evidence_id"], "measured": _measured(context)}


def _load(context: StepContext) -> dict:
    """입력 확인: 전략의 채널, 브리프의 예산·기간, 인자·가져온 성과·증분 분석에서 온 가정치."""
    basis = _basis(context)
    # 내용과 함께 읽은 필드의 해시를 남긴다: 저장할 때 이 해시가 근거로 기록된다(그 사이 상위가 바뀌면 카드가 drifted 가 된다).
    strategy, read = versions.read_fields(context.workspace, basis["strategy"]["artifact_id"], basis["strategy"]["version"], ["/messages"])
    brief = versions.read_data(context.workspace, basis["brief"]["artifact_id"], basis["brief"]["version"])
    brief_fields = [key for key in ("budget", "period") if key in brief]
    read.update(versions.read_fields(context.workspace, basis["brief"]["artifact_id"], basis["brief"]["version"],
                                     [f"/{key}" for key in brief_fields])[1])
    args = context.args
    budget = brief.get("budget") if isinstance(brief.get("budget"), dict) else {}
    total_budget = args.get("total_budget", budget.get("amount"))
    currency = basis["currency"]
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
        raise StepFailed("비중은 모든 채널에 주거나 전부 생략한다(생략하면 담당자가 제안한다)")

    known: dict[str, dict] = {channel: {} for channel in channels}
    held = {}
    for channel, found in basis["measured"].items():
        if channel not in known:
            continue
        if found["held"]:  # 경고가 있는 측정은 사용자가 확인하고 반영한다(apply_lift). 여기서는 쓰지 않는다
            held[channel] = found["held"]
            continue
        known[channel]["incrementality"] = media_plan.assumption(found["value"], "measured", found["evidence_id"])
        read.update(found["basis"])
    if basis["performance"]:
        table = imports.table(context.project, basis["performance"], "performance")
        period = {"date_from": args.get("date_from"), "date_to": args.get("date_to")}
        for channel in channels:
            try:
                row = recalc.observed(table, channel, currency, context.contracts, **period)
            except CalcError as error:  # 줄을 더한 값이 수의 한계를 넘는 파일: 추정으로 바꾸지 않고 멈춘다
                raise StepFailed(f"가져온 성과 {basis['performance']} 의 {channel} 줄로 계산할 수 없다. 기간(date_from, date_to)을 좁히거나"
                                 " 다른 파일을 가리킨다", [{"field": "/import_evidence_id", "kind": "calc_input", "message": problem}
                                                  for problem in error.problems]) from error
            for key in mix.RATES:
                if row is not None and _usable(key, row[key]):
                    known[channel][key] = media_plan.assumption(row[key], "imported", basis["performance"], **period)
    for index, item in enumerate(args.get("assumptions", [])):
        if item["channel"] not in known:
            raise StepFailed(f"assumptions[{index}]: 이 플랜에 없는 채널이다: {item['channel']}")
        known[item["channel"]][item["key"]] = media_plan.assumption(item["value"], item.get("source", "user_input"))
    return {
        "strategy_id": basis["strategy"]["artifact_id"], "strategy_version": basis["strategy"]["version"],
        "brief_id": basis["brief"]["artifact_id"], "basis": read, "measured_not_applied": held,
        "currency": currency,
        "total_budget": total_budget, "period": brief.get("period") if isinstance(brief.get("period"), dict) else None,
        "channels": [{"channel": channel, "share": given.get(channel, {}).get("share"),
                      "min_share": given.get(channel, {}).get("min_share"), "max_share": given.get(channel, {}).get("max_share"),
                      "known": known[channel]} for channel in channels],
        "measured_from": {channel: next(iter(found["basis"])) for channel, found in basis["measured"].items()
                          if channel in known and not found["held"]},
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
                          "estimate": [key for key in GUESSED if key not in item["known"]],
                          # 측정이 있지만 경고가 있어 반영하지 않은 채널: 까닭에 그 사실을 적게 한다(수는 적지 않는다)
                          "measured_not_applied": loaded["measured_not_applied"].get(item["channel"], [])}
                         for item in loaded["channels"]],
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
                           "cpm": {**number, "maximum": numbers.MAX_AMOUNT, "description": "노출 천 회당 비용"},
                           "ctr": {**number, "maximum": 1}, "cvr": {**number, "maximum": 1},
                           "aov": {**number, "maximum": numbers.MAX_AMOUNT, "description": "객단가. 모르면 null"},
                           "incrementality": {**number, "maximum": 1, "description": "증분 계수(0~1)"},
                           "reason": {"type": "string", "minLength": 1, "description": "이 채널에 이만큼 두는 까닭. 숫자 글자를 쓰지 않는다"}}}}}}


def _plan(context: StepContext, result: dict) -> tuple[dict, list[dict]]:
    """담당자의 결과와 확인한 입력으로 만든 미디어 플랜의 입력 필드와 서술. 둘째 값은 결과에서 빠진 것들(위반)."""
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
                assumptions[key] = media_plan.assumption(numbers.rounded(numbers.dec(answer[key]), _KINDS[key]), mix.GUESS)
            elif key == "aov":
                assumptions[key] = None
            else:
                problems.append({"field": f"/channels/{index}/{key}", "kind": "required",
                                 "message": f"{key} 의 근거 있는 값이 없다. 추정값을 낸다"})
        channels.append({"channel": item["channel"], "share": numbers.rounded(numbers.dec(share), "share") if item["share"] is None else share,
                         "min_share": item["min_share"], "max_share": item["max_share"], "assumptions": assumptions})
    inputs = {"strategy_id": loaded["strategy_id"], "brief_id": loaded["brief_id"], "currency": loaded["currency"],
              "total_budget": loaded["total_budget"], "period": loaded["period"], "channels": channels,
              "rationale": {"summary": result["summary"], "channels": [
                  {"channel": item["channel"], "reason": answers[item["channel"]][1]["reason"]} for item in channels]}}
    return inputs, problems


def _data(context: StepContext, result: dict) -> dict:
    inputs, problems = _plan(context, result)
    if problems:
        raise StepFailed("담당자의 결과에 빠진 것이 있다", problems)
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
        # 플랜의 자리(/rationale/…)를 담당자가 낸 결과의 자리로 바꿔 알려 준다.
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
    # 근거는 load 단계가 읽은 때의 해시다(지금의 것이 아니다): 기다리는 동안 브리프나 전략이 바뀌었으면 이 버전의 카드가 drifted 가 된다.
    unused = [key for channel, key in loaded["measured_from"].items()
              if not any(item["channel"] == channel and (item["assumptions"]["incrementality"] or {}).get("source") == mix.MEASURED
                         for item in data["channels"])]
    basis = {key: found for key, found in loaded["basis"].items() if key not in unused}
    # 수정 요청으로 다시 도는 저장은 이 실행이 앞서 만든 산출물의 새 버전이다.
    artifact_id = context.args.get("artifact_id") or (context.previous or {}).get("artifact_id")
    try:
        saved = media_plan.save(context.workspace, context.ctx, data, basis=basis, artifact_id=artifact_id,
                                title=context.args.get("title") or _title(loaded))
    except artifact_types.ContractViolation as error:  # 검사 뒤에 가져온 파일이나 계약이 바뀐 경우
        raise StepFailed("미디어 플랜이 저장 검사를 통과하지 못했다", error.violations) from error
    return {"artifact_id": saved["artifact_id"], "version": saved["version"], "warnings": context.outputs["compute"]["warnings"]}


def _title(loaded: dict) -> str:
    """제목은 코드가 만든다: 브리프의 기간 필드를 틀에 끼운다. 다른 산출물의 제목(모델이 쓴 글일 수 있다)을 옮기지 않는다."""
    period = loaded["period"] or {}
    return f"미디어 플랜 · {period['start']}~{period['end']}" if period.get("start") and period.get("end") else "미디어 플랜"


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
