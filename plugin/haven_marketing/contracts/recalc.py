"""미디어 플랜·증분 분석의 저장 검사(PRD §5.2, AC6): 산출물의 모든 수는 계산기를 다시 돌린 값과 같아야 저장된다.

- 계산기의 입력은 산출물의 입력 필드와 가져온 표에서만 만든다(아래 `*_input`, `*_rows`). 플레이북, 표 편집, 저장 검사가 같은 함수를 쓴다.
- 가정치의 출처가 `imported` 면 가져온 파일에서, `measured` 면 증분 분석의 계산 기록에서 값을 다시 구해 대조한다.
- 판정할 수 없으면 통과시키지 않는다: 증거가 없거나 바뀌었거나 다른 종류면 거부한다.
- 모델이 쓰는 서술 필드에는 숫자 글자를 둘 수 없다. 수는 구조화된 필드에만 있다(부록 L).
"""
from __future__ import annotations

import json
from decimal import Decimal

from .. import calc
from ..calc import mix, numbers

RATE_SOURCES = ("imported", "user_input", "benchmark", "llm_guess")  # cpm, ctr, cvr, aov
FACTOR_SOURCES = ("measured", "user_input", "benchmark", "llm_guess")  # 증분 계수
ASSUMPTION_KEYS = (*mix.RATES, "incrementality")
CALCULATOR_OF = {"design": "lift.design", "two_group": "lift.two_group", "geo_did": "lift.geo_did"}
IMPORT_KIND_OF = {"two_group": "lift_two_group", "geo_did": "lift_geo"}  # 분석 종류 → 가져오기 종류(부록 F)
PARAMS_OF = {"design": ("baseline_rate", "mde_relative", "sample_per_group", "daily_users", "alpha", "power"),
             "two_group": ("alpha", "design_days", "observed_days"), "geo_did": ("alpha",)}
RESULTS = tuple(CALCULATOR_OF)


def used(calculator_id: str) -> dict:
    """산출물에 적는 "이 수를 낸 계산기"."""
    return {"id": calculator_id, "version": calc.get(calculator_id).version}


# ---- 가져온 표(table.json) → 계산기 입력 ----


def performance_rows(table: dict, selector: dict | None = None) -> list[dict]:
    """`mix.actuals` 에 넣을 줄. 선택자 `{ channel?, date_from?, date_to? }` 로 고른다."""
    selector = selector or {}
    rows = []
    for row in table["rows"]:
        if selector.get("channel") not in (None, row["channel"]):
            continue
        if (selector.get("date_from") or row["date"]) > row["date"] or (selector.get("date_to") or row["date"]) < row["date"]:
            continue
        rows.append({key: row[key] for key in ("channel", "spend", "impressions", "clicks", "conversions", "revenue")})
    return rows


def two_group_groups(table: dict) -> dict:
    """`lift.two_group` 의 두 집단: 집단별로 줄을 더한다. 매출·지출이 빈 줄이 있는 집단은 그 값이 없다."""
    groups: dict[str, dict] = {}
    for row in table["rows"]:
        total = groups.setdefault(row["group"], {"users": 0, "conversions": 0, "revenue": Decimal(0), "spend": Decimal(0)})
        total["users"] += row["users"]
        total["conversions"] += row["conversions"]
        for key in ("revenue", "spend"):
            total[key] = None if row[key] is None or total[key] is None else total[key] + numbers.dec(row[key])
    try:
        money = {name: {key: None if total[key] is None else numbers.rounded(total[key], "money") for key in ("revenue", "spend")}
                 for name, total in groups.items()}
    except numbers.OutOfRange:  # 칸마다는 상한 안이어도 줄을 더하면 넘을 수 있다
        raise calc.CalcError(["/: 집단의 매출이나 지출을 더한 값이 너무 커서 정확히 담을 수 없다"]) from None
    return {"test": {"users": groups["test"]["users"], "conversions": groups["test"]["conversions"], **money["test"]},
            "control": {"users": groups["control"]["users"], "conversions": groups["control"]["conversions"],
                        "revenue": money["control"]["revenue"]}}


def geo_rows(table: dict) -> list[dict]:
    """`lift.geo_did` 에 넣을 줄."""
    return [{key: row[key] for key in ("date", "geo", "group", "period", "conversions", "spend", "revenue")} for row in table["rows"]]


def observed(table: dict, channel: str, currency: str, contracts, *, date_from: str | None = None, date_to: str | None = None) -> dict | None:
    """가져온 성과에서 그 채널·기간의 관측 지표(`mix.actuals` 의 한 줄). 줄이 없으면 None."""
    rows = performance_rows(table, {"channel": channel, "date_from": date_from, "date_to": date_to})
    if not rows:
        return None
    return calc.run("mix.actuals", {"currency": currency, "rows": rows}, contracts)["rows"][0]


# ---- 미디어 플랜 ----


def allocate_input(data: dict) -> dict:
    return {"currency": data["currency"], "total_budget": data["total_budget"], "channels": [
        {"channel": item["channel"], "share": item["share"], "min_share": item["min_share"], "max_share": item["max_share"]}
        for item in data["channels"]]}


def forecast_input(data: dict, allocation: dict) -> dict:
    """예산은 `mix.allocate` 가 낸(반올림된) 값이다. 가정치는 값과 출처만 계산기에 들어간다."""
    budgets = {row["channel"]: row["budget"] for row in allocation["rows"]}
    return {"currency": data["currency"], "channels": [
        {"channel": item["channel"], "budget": budgets[item["channel"]], "assumptions": {
            key: None if given is None else {"value": given["value"], "source": given["source"]}
            for key, given in item["assumptions"].items()}}
        for item in data["channels"]]}


def compute_plan(data: dict, contracts) -> dict:
    """미디어 플랜의 입력 필드로 계산기를 돌린다: `allocation`, `forecast`, `calculators`. 입력이 틀리면 CalcError."""
    allocation = calc.run("mix.allocate", allocate_input(data), contracts)
    forecast = calc.run("mix.forecast", forecast_input(data, allocation), contracts)
    return {"allocation": allocation, "forecast": forecast,
            "calculators": {"allocation": used("mix.allocate"), "forecast": used("mix.forecast")}}


def plan_warnings(data: dict) -> list[dict]:
    return [*data["allocation"]["warnings"], *data["forecast"]["warnings"]]


def blocking(warnings: list[dict]) -> list[dict]:
    """저장을 막는 경고(부록 L 의 경고 표)."""
    return [item for item in warnings if mix.WARNING_KINDS[item["kind"]]]


# ---- 증분 분석 ----


def lift_params(data: dict) -> dict:
    """그 종류의 계산기에 준 파라미터(null 이 아닌 것)."""
    return {key: data["params"][key] for key in PARAMS_OF[data["kind"]] if data["params"][key] is not None}


def lift_input(data: dict, table: dict | None) -> dict:
    """증분 산출물의 파라미터와 가져온 표로 만든 계산기 입력. 쓰지 않은 파라미터(null)는 넣지 않는다(계산기의 기본값)."""
    given = lift_params(data)
    if data["kind"] == "design":
        return given
    if data["kind"] == "two_group":
        return {**two_group_groups(table), **given}
    return {"rows": geo_rows(table), **given}


def lift_warnings(data: dict) -> list[dict]:
    return list(data[data["kind"]]["warnings"]) if data.get(data["kind"]) else []


def measurement_problem(record: dict, evidence) -> str | None:
    """계산 기록이 가리키는 원본 파일을 지금도 믿을 수 있는가: 분석한 뒤에 바뀌었거나 없어졌으면 그 사유.
    `evidence` 는 증거 ID 로 증거를 읽는 손잡이다(저장 검사의 것과 같다)."""
    source = evidence(record.get("input_evidence_id")) if record.get("input_evidence_id") else None
    if source is None:
        return "이 측정의 원본 파일(가져온 증분 CSV)이 없다"
    if not source["intact"] or source["content_hash"] != record.get("input_content_hash"):
        return "이 측정의 원본 파일이 분석한 뒤에 바뀌었다. 다시 가져와 분석한다"
    return None


# ---- 저장 검사 ----


def _shown(value: object) -> list[str]:
    return [] if value is ... else [json.dumps(value, ensure_ascii=False)]


def _mismatches(check, base: str, stored: object, computed: object, calculator_id: str) -> None:
    for pointer, had, expected in numbers.differences(stored, computed):
        check.fail(f"{base}{pointer}", None if had is ... or isinstance(had, (dict, list)) else had, "calc_mismatch",
                   f"계산기 {calculator_id} 를 다시 돌린 값과 다르다", _shown(expected))


def has_number(text: str) -> bool:
    """서술에 숫자 글자가 있는가(유니코드의 수 글자 전부)."""
    return any(char.isnumeric() for char in text)


NUMBER_IN_TEXT = "서술에는 숫자 글자를 쓸 수 없다. 수는 계산기가 낸 필드에 있고 화면이 그 값을 보여 준다"


def _narrative(check, field: str, text: str) -> None:
    if has_number(text):
        check.fail(field, text, "number_in_text", NUMBER_IN_TEXT, [])


def _evidence(check, field: str, evidence_id: str | None, source_type: str) -> dict | None:
    """그 종류의, 저장한 뒤 바뀌지 않은 증거. 아니면 위반을 남기고 None."""
    if check.evidence is None:
        raise RuntimeError("이 유형의 검사에는 증거를 읽는 손잡이가 필요하다")
    found = check.evidence(evidence_id) if evidence_id else None
    if found is None:
        check.fail(field, evidence_id, "evidence_missing", "없는 증거다", [], "evidence_rules")
    elif found["source_type"] != source_type:
        check.fail(field, evidence_id, "evidence_type", f"{found['source_type']} 증거다. {source_type} 증거여야 한다", [source_type], "evidence_rules")
    elif not found["intact"]:
        check.fail(field, evidence_id, "snapshot_changed", "이 증거의 파일이 저장한 뒤에 바뀌었다", [], "evidence_rules")
    else:
        return found
    return None


def _check_assumption(data: dict, check, channel: str, key: str, given: dict, base: str) -> None:
    allowed = FACTOR_SOURCES if key == "incrementality" else RATE_SOURCES
    if given["source"] not in allowed:
        check.fail(f"{base}/source", given["source"], "source", f"{key} 의 출처가 될 수 없다", list(allowed))
        return
    if given["source"] != "imported" and (given["date_from"] is not None or given["date_to"] is not None):
        check.fail(f"{base}/date_from", given["date_from"], "source", "기간은 가져온 값(imported)에만 붙는다", [])
    if given["source"] == "imported":
        found = _evidence(check, f"{base}/evidence_id", given["evidence_id"], "local_file")
        if found is None:
            return
        if found["table"]["kind"] != "performance":
            check.fail(f"{base}/evidence_id", given["evidence_id"], "evidence_type", "성과 CSV 가 아니다", ["performance"])
            return
        if found["table"].get("currency") != data["currency"]:  # 가져온 금액은 가져올 때의 프로젝트 통화다(부록 I). 환산하지 않는다
            check.fail(f"{base}/evidence_id", given["evidence_id"], "currency_mismatch",
                       f"가져온 파일의 통화({found['table'].get('currency')})가 이 플랜의 통화({data['currency']})와 다르다", [data["currency"]])
            return
        try:
            row = observed(found["table"], channel, data["currency"], check.contracts, date_from=given["date_from"], date_to=given["date_to"])
        except calc.CalcError as error:
            check.fail(f"{base}/evidence_id", given["evidence_id"], "calc_input", f"가져온 줄로 계산할 수 없다: {error}", [])
            return
        value = None if row is None else row[key]
        if value is None or not numbers.same(value, given["value"]):
            check.fail(f"{base}/value", given["value"], "import_mismatch",
                       "가져온 파일의 그 채널·기간 줄에서 mix.actuals 로 다시 구한 값과 다르다", [] if value is None else _shown(value))
    elif given["source"] == "measured":
        found = _evidence(check, f"{base}/evidence_id", given["evidence_id"], "calc")
        if found is None:
            return
        record = found["calc"]
        factor = record["output"].get("incrementality_factor") if record.get("channel") == channel else None
        if factor is None or not numbers.same(factor, given["value"]):
            check.fail(f"{base}/value", given["value"], "measured_mismatch",
                       "그 채널의 증분 분석 계산 기록에 있는 증분 계수와 다르다", [] if factor is None else _shown(factor))
            return
        problem = measurement_problem(record, check.evidence)
        if problem:
            check.fail(f"{base}/evidence_id", given["evidence_id"], "snapshot_changed", problem, [], "evidence_rules")
    elif given["evidence_id"] is not None:
        found = check.evidence(given["evidence_id"]) if given["source"] == "benchmark" else None
        if found is None:
            check.fail(f"{base}/evidence_id", given["evidence_id"], "evidence_missing",
                       "사용자 입력과 추정에는 증거가 붙지 않는다. 벤치마크의 증거는 있는 증거여야 한다", [])
        elif (found.get("calc") or {}).get("calculator_id") == "perf.overview":
            check.fail(f"{base}/evidence_id", given["evidence_id"], "evidence_type",
                       "성과 요약의 계산 기록은 미디어 플랜의 근거로 쓸 수 없습니다.", [])


def check_media_plan(data: dict, check) -> None:
    """채널 어휘, 가정치의 출처와 근거, 서술의 숫자, 그리고 배분·예측의 모든 수가 계산기 재실행과 같은가."""
    channels = [item["channel"] for item in data["channels"]]
    for index, item in enumerate(data["channels"]):
        check.vocab(f"/channels/{index}/channel", item["channel"], "channel_vocab", "channels")
        for key, given in item["assumptions"].items():
            if given is not None:
                _check_assumption(data, check, item["channel"], key, given, f"/channels/{index}/assumptions/{key}")
    _narrative(check, "/rationale/summary", data["rationale"]["summary"])
    for index, item in enumerate(data["rationale"]["channels"]):
        _narrative(check, f"/rationale/channels/{index}/reason", item["reason"])
    if sorted(item["channel"] for item in data["rationale"]["channels"]) != sorted(channels):
        check.fail("/rationale/channels", None, "channels", "채널마다 까닭이 하나씩 있어야 한다", sorted(channels))
    try:
        computed = compute_plan(data, check.contracts)
    except calc.CalcError as error:
        for problem in error.problems:
            check.fail("/channels", None, "calc_input", f"계산기가 입력을 받지 않는다: {problem}", [])
        return
    for item in blocking([*computed["allocation"]["warnings"], *computed["forecast"]["warnings"]]):
        check.fail(item["field"], item["value"], item["kind"], item["message"], item["allowed"])
    _mismatches(check, "/allocation", data["allocation"], computed["allocation"], "mix.allocate")
    _mismatches(check, "/forecast", data["forecast"], computed["forecast"], "mix.forecast")
    _mismatches(check, "/calculators", data["calculators"], computed["calculators"], "calc")


def check_incrementality(data: dict, check) -> None:
    """종류에 맞는 결과 하나만 있고, 그 결과의 모든 수가 가져온 파일과 파라미터로 계산기를 다시 돌린 값과 같은가."""
    kind = data["kind"]
    calculator_id = CALCULATOR_OF[kind]
    check.vocab("/channel", data["channel"], "channel_vocab", "channels")
    for name in RESULTS:
        if (data[name] is not None) != (name == kind):
            check.fail(f"/{name}", None, "kind", f"{kind} 산출물에는 {kind} 결과만 있어야 한다", [kind])
    for key, value in data["params"].items():
        if value is not None and key not in PARAMS_OF[kind]:
            check.fail(f"/params/{key}", value, "params", f"{calculator_id} 가 쓰지 않는 파라미터다", list(PARAMS_OF[kind]))
    table = record = None
    if kind == "design":
        for key in ("import_evidence_id", "calc_evidence_id", "interpretation"):
            if data[key] is not None:
                check.fail(f"/{key}", None, "kind", "설계에는 가져온 파일, 계산 기록, 해석이 없다", [])
    else:
        if data["interpretation"] is None:
            check.fail("/interpretation", None, "required", "분석에는 해석이 있어야 한다", [])
        else:
            _narrative(check, "/interpretation/summary", data["interpretation"]["summary"])
            for index, caution in enumerate(data["interpretation"]["cautions"]):
                _narrative(check, f"/interpretation/cautions/{index}", caution)
        source = _evidence(check, "/import_evidence_id", data["import_evidence_id"], "local_file")
        if source is not None and source["table"]["kind"] != IMPORT_KIND_OF[kind]:
            check.fail("/import_evidence_id", data["import_evidence_id"], "evidence_type", f"{IMPORT_KIND_OF[kind]} 파일이 아니다",
                       [IMPORT_KIND_OF[kind]])
            source = None
        saved = _evidence(check, "/calc_evidence_id", data["calc_evidence_id"], "calc")
        if source is None or saved is None:
            return
        table, record = source["table"], saved["calc"]
    if check.violations:
        return
    try:
        computed = calc.run(calculator_id, lift_input(data, table), check.contracts)
    except calc.CalcError as error:
        for problem in error.problems:
            check.fail("/params", None, "calc_input", f"계산기가 입력을 받지 않는다: {problem}", [])
        return
    _mismatches(check, f"/{kind}", data[kind], computed, calculator_id)
    _mismatches(check, "/calculator", data["calculator"], used(calculator_id), "calc")
    if record is not None:
        expected = {"calculator_id": calculator_id, "calculator_version": used(calculator_id)["version"], "channel": data["channel"],
                    "input_evidence_id": data["import_evidence_id"], "params": lift_params(data), "output": computed}
        if not numbers.same({key: record.get(key) for key in expected}, expected):
            check.fail("/calc_evidence_id", data["calc_evidence_id"], "calc_record_mismatch",
                       "계산 기록이 이 산출물의 계산기·채널·가져온 파일·파라미터·출력과 다르다", [])
