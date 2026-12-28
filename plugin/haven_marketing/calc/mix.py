"""`mix.allocate`, `mix.forecast`, `mix.actuals` (부록 L "미디어믹스 정의"): 예산 배분, 가정치로 성과 예측, 가져온 성과의 관측 지표.

분수 연산이다(전부 유리수라 정확하다. 배정밀도도, 자릿수에서 끊는 나눗셈도 없다). 출력만 반올림한다(`numbers.py`).
합계는 반올림한 줄 값의 합이라 표가 그대로 더해진다.
경고는 위반과 같은 모양으로 `warnings[]` 에 실린다. 어느 경고가 저장을 막는지는 산출물의 저장 검사가 정한다.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from fractions import Fraction

from ..contracts.store import ContractSet
from . import CalcError, Calculator, numbers

MAX_CHANNELS = 50
MAX_ROWS = 50_000
SOURCES = ("imported", "user_input", "benchmark", "measured", "llm_guess")  # 부록 B 의 Assumption.source
GUESS, MEASURED = "llm_guess", "measured"
RATES = ("cpm", "ctr", "cvr", "aov")  # 가정치. 증분 계수(incrementality)는 따로 센다(부록 L 의 신뢰 지표)
_KIND = {"cpm": "money", "ctr": "rate", "cvr": "rate", "aov": "money", "incrementality": "rate"}

_CURRENCY = {"type": "string", "pattern": "^[A-Z]{3}$", "description": "ISO 4217 통화 코드. 계산기는 환산하지 않고 그대로 싣는다"}
_CHANNEL = {"type": "string", "minLength": 1, "maxLength": 64}
_AMOUNT = {"minimum": 0, "maximum": numbers.MAX_AMOUNT}
_UNIT_INTERVAL = {"minimum": 0, "maximum": 1}


# 경고 한 건은 위반과 같은 모양이다. 값은 수 하나(없으면 null)이고 가장 촘촘한 자릿수(비율)로 싣는다: 산출물에 그대로 저장된다.
WARNINGS = {"type": "array", "items": {
    "type": "object", "required": ["field", "value", "kind", "message", "allowed", "contract", "vocab"], "additionalProperties": False,
    "properties": {"field": {"type": "string"}, "value": numbers.schema("rate", nullable=True), "kind": {"type": "string"},
                   "message": {"type": "string"}, "allowed": {"type": "array", "items": {"type": "string"}},
                   "contract": {"type": "null"}, "vocab": {"type": "null"}}}}


# 경고 종류 → 그 경고가 있으면 산출물 버전의 저장을 막는가(부록 L 의 경고 표).
WARNING_KINDS = {
    "share_sum_mismatch": True, "below_min": True, "above_max": True, "llm_guess": False, "unmeasured": False,
    "missing_values": False, "undefined_ratio": False, "small_sample": False, "short_period": False, "period_mismatch": False, "ci_unavailable": False,
    "no_variance": False, "not_significant": False, "no_lift": False, "factor_capped": False,
}


def warning(field: str, kind: str, message: str, value: int | float | Decimal | Fraction | None = None,
            allowed: list[str] | None = None) -> dict:
    """경고 하나. `value` 는 수 하나다: 정수는 그대로, 그 밖의 수(입력의 JSON 수 포함)는 소수 6자리로 싣는다."""
    if kind not in WARNING_KINDS:
        raise KeyError(f"부록 L 의 경고 표에 없는 경고: {kind}")
    if value is not None and not isinstance(value, int):
        value = numbers.rounded(numbers.exact(value), "rate")
    return {"field": field, "value": value, "kind": kind, "message": message, "allowed": allowed or [], "contract": None, "vocab": None}


def _ratio(top: Fraction | None, bottom: Fraction | None, kind: str, field: str, warnings: list[dict]) -> float | None:
    """나눗셈 하나. 분자나 분모가 없으면 null, 분모가 0 이면 null 과 경고."""
    if top is None or bottom is None:
        return None
    if bottom == 0:
        warnings.append(warning(field, "undefined_ratio", "분모가 0 이라 계산할 수 없다"))
        return None
    return numbers.rounded(top / bottom, kind)


def _unique_channels(channels: list[dict]) -> None:
    names = [item["channel"] for item in channels]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise CalcError([f"/channels: 같은 채널이 두 번 있다: {', '.join(repeated)}"])


# ---- mix.allocate ----


def allocate(payload: dict, contracts: ContractSet) -> dict:
    channels = payload["channels"]
    _unique_channels(channels)
    warnings: list[dict] = []
    total = numbers.exact(payload["total_budget"])
    shares = [numbers.exact(item["share"]) for item in channels]
    share_total = sum(shares, Fraction(0))
    exact = [total * share for share in shares]
    budgets = [numbers.floored(amount, "money") for amount in exact]
    # 최대 잔여법: 내림으로 남은 금액을 가장 작은 단위씩, 버린 나머지가 큰 채널부터(같으면 입력 순서) 더한다.
    target = numbers.exact(numbers.rounded(total * share_total, "money"))
    step = numbers.unit("money")
    left = int((target - sum(budgets, Fraction(0))) / step)
    order = sorted(range(len(channels)), key=lambda index: (-(exact[index] - budgets[index]), index))
    for index in order[:left]:
        budgets[index] += step
    allocated = sum(budgets, Fraction(0))

    if share_total != 1:
        warnings.append(warning("/channels", "share_sum_mismatch", "비중의 합이 1 이 아니다", numbers.rounded(share_total, "share"), ["1"]))
    for index, (item, share) in enumerate(zip(channels, shares)):
        low, high = item.get("min_share"), item.get("max_share")
        if low is not None and high is not None and numbers.exact(low) > numbers.exact(high):
            raise CalcError([f"/channels/{index}: min_share 가 max_share 보다 크다"])
        if low is not None and share < numbers.exact(low):
            warnings.append(warning(f"/channels/{index}/share", "below_min", "비중이 하한보다 작다", share, [f">= {low}"]))
        if high is not None and share > numbers.exact(high):
            warnings.append(warning(f"/channels/{index}/share", "above_max", "비중이 상한보다 크다", share, [f"<= {high}"]))
    return {
        "currency": payload["currency"], "total_budget": numbers.rounded(total, "money"),
        "rows": [{"channel": item["channel"], "share": numbers.rounded(share, "share"), "budget": numbers.rounded(budget, "money")}
                 for item, share, budget in zip(channels, shares, budgets)],
        "share_total": numbers.rounded(share_total, "share"), "allocated": numbers.rounded(allocated, "money"),
        "unallocated": numbers.rounded(total - allocated, "money"), "warnings": warnings,
    }


# ---- mix.forecast ----

_FORECAST_KEYS = ("impressions", "clicks", "conversions", "cpa", "revenue", "roas", "incremental_conversions", "icpa",
                  "incremental_revenue", "iroas")
_FORECAST_KINDS = {"budget": "money", "impressions": "count", "clicks": "count", "conversions": "count", "cpa": "money",
                   "revenue": "money", "roas": "multiple", "incremental_conversions": "count", "icpa": "money",
                   "incremental_revenue": "money", "iroas": "multiple"}


def _total(rows: list[dict], key: str) -> Fraction | None:
    """반올림한 줄 값의 합. 하나라도 없으면 합도 없다."""
    values = [row[key] for row in rows]
    return None if any(value is None for value in values) else sum(map(numbers.exact, values), Fraction(0))


def forecast(payload: dict, contracts: ContractSet) -> dict:
    channels = payload["channels"]
    _unique_channels(channels)
    warnings: list[dict] = []
    rows = []
    for index, item in enumerate(channels):
        given = item["assumptions"]
        base = f"/channels/{index}/assumptions"
        for key in _KIND:  # 증분 계수도 모델이 추정했으면 추정 경고가 붙는다(미측정 경고와 따로다)
            if given.get(key) is not None and given[key]["source"] == GUESS:
                warnings.append(warning(f"{base}/{key}", "llm_guess", "모델이 추정한 가정치다. 근거 있는 값으로 바꾸거나 확인한다",
                                        given[key]["value"]))
        factor = given.get("incrementality")
        if factor is None or factor["source"] != MEASURED:
            warnings.append(warning(f"{base}/incrementality", "unmeasured", "증분 계수가 측정값이 아니다(미측정 가정)",
                                    None if factor is None else factor["value"]))
        value = {key: None if given.get(key) is None else numbers.exact(given[key]["value"]) for key in _KIND}
        budget = numbers.exact(item["budget"])
        impressions = budget / value["cpm"] * 1000
        clicks = impressions * value["ctr"]
        conversions = clicks * value["cvr"]
        revenue = None if value["aov"] is None else conversions * value["aov"]
        lifted = None if value["incrementality"] is None else conversions * value["incrementality"]
        lifted_revenue = None if revenue is None or value["incrementality"] is None else revenue * value["incrementality"]
        where = f"/rows/{index}"
        rows.append({
            "channel": item["channel"], "budget": numbers.rounded(budget, "money"),
            "impressions": numbers.rounded(impressions, "count"), "clicks": numbers.rounded(clicks, "count"),
            "conversions": numbers.rounded(conversions, "count"),
            "cpa": _ratio(budget, conversions, "money", f"{where}/cpa", warnings),
            "revenue": None if revenue is None else numbers.rounded(revenue, "money"),
            "roas": _ratio(revenue, budget, "multiple", f"{where}/roas", warnings),
            "incremental_conversions": None if lifted is None else numbers.rounded(lifted, "count"),
            "icpa": _ratio(budget, lifted, "money", f"{where}/icpa", warnings),
            "incremental_revenue": None if lifted_revenue is None else numbers.rounded(lifted_revenue, "money"),
            "iroas": _ratio(lifted_revenue, budget, "multiple", f"{where}/iroas", warnings),
        })
    sums = {key: _total(rows, key) for key in ("budget", "impressions", "clicks", "conversions", "revenue",
                                                 "incremental_conversions", "incremental_revenue")}
    total = {key: None if value is None else numbers.rounded(value, _FORECAST_KINDS[key]) for key, value in sums.items()}
    total["cpa"] = _ratio(sums["budget"], sums["conversions"], "money", "/total/cpa", warnings)
    total["roas"] = _ratio(sums["revenue"], sums["budget"], "multiple", "/total/roas", warnings)
    total["icpa"] = _ratio(sums["budget"], sums["incremental_conversions"], "money", "/total/icpa", warnings)
    total["iroas"] = _ratio(sums["incremental_revenue"], sums["budget"], "multiple", "/total/iroas", warnings)
    return {"currency": payload["currency"], "rows": rows, "total": {key: total[key] for key in ("budget", *_FORECAST_KEYS)},
            "warnings": warnings}


# ---- mix.actuals ----

_ACTUAL_SUMS = {"spend": "money", "impressions": "count", "clicks": "count", "conversions": "count", "revenue": "money"}
_ACTUAL_RATIOS = {  # 지표 → (분자, 분모, 곱하는 수, 종류)
    "cpm": ("spend", "impressions", 1000, "money"), "ctr": ("clicks", "impressions", 1, "rate"),
    "cvr": ("conversions", "clicks", 1, "rate"), "aov": ("revenue", "conversions", 1, "money"),
    "cpa": ("spend", "conversions", 1, "money"), "roas": ("revenue", "spend", 1, "multiple"),
}


class Observations:
    """성과 한 묶음. 원본 수를 더하고 묶음이 끝날 때 한 번만 반올림한다."""

    def __init__(self):
        self.sums = {key: Fraction(0) for key in _ACTUAL_SUMS}
        self.missing = {key: 0 for key in _ACTUAL_SUMS}

    def add(self, row: dict):
        for key in _ACTUAL_SUMS:
            if row.get(key) is None:
                self.missing[key] += 1
            elif not self.missing[key]:
                self.sums[key] += numbers.exact(row[key])

    def metrics(self, where: str, warnings: list[dict], *, report_missing: bool = False) -> dict:
        sums = {key: None if self.missing[key] else value for key, value in self.sums.items()}
        if report_missing:
            for key, count in self.missing.items():
                if count:
                    warnings.append(warning(f"{where}/{key}", "missing_values", "빈 칸이 있어 합계를 내지 않았습니다.", count))
        found = {key: None if sums[key] is None else numbers.rounded(sums[key], kind) for key, kind in _ACTUAL_SUMS.items()}
        for key, (top, bottom, scale, kind) in _ACTUAL_RATIOS.items():
            found[key] = _ratio(None if sums[top] is None else sums[top] * scale, sums[bottom], kind, f"{where}/{key}", warnings)
        return found


def actuals(payload: dict, contracts: ContractSet) -> dict:
    """채널별로 줄을 더해 관측 지표를 낸다. 값이 빈 줄이 하나라도 있는 열은 그 채널의 합이 없다(일부만 더하지 않는다)."""
    grouped = defaultdict(Observations)
    overall = Observations()
    warnings: list[dict] = []
    for row in payload["rows"]:
        grouped[row["channel"]].add(row)
        overall.add(row)
    rows = [{"channel": channel, **group.metrics(f"/rows/{index}", warnings)}
            for index, (channel, group) in enumerate(grouped.items())]
    total = overall.metrics("/total", warnings)
    return {"currency": payload["currency"], "rows": rows, "total": total, "warnings": warnings}


# ---- 스키마 ----


def _assumption(kind: str, **limits) -> dict:
    return {"type": "object", "required": ["value", "source"], "additionalProperties": False,
            "properties": {"value": numbers.schema(kind, **limits), "source": {"enum": list(SOURCES)}}}


def _nullable(schema: dict) -> dict:
    return {**schema, "type": [schema["type"], "null"]}


ASSUMPTIONS_INPUT = {
    "type": "object", "required": ["cpm", "ctr", "cvr"], "additionalProperties": False,
    "properties": {
        "cpm": _assumption("money", exclusiveMinimum=0, maximum=numbers.MAX_AMOUNT),
        "ctr": _assumption("rate", **_UNIT_INTERVAL), "cvr": _assumption("rate", **_UNIT_INTERVAL),
        "aov": _nullable(_assumption("money", **_AMOUNT)), "incrementality": _nullable(_assumption("rate", **_UNIT_INTERVAL)),
    },
}
_SHARE = numbers.schema("share", **_UNIT_INTERVAL)
_OPTIONAL_SHARE = numbers.schema("share", nullable=True, **_UNIT_INTERVAL)

ALLOCATE_OUTPUT = {
    "type": "object", "additionalProperties": False,
    "required": ["currency", "total_budget", "rows", "share_total", "allocated", "unallocated", "warnings"],
    "properties": {
        "currency": _CURRENCY, "total_budget": numbers.schema("money"),
        "rows": {"type": "array", "items": {
            "type": "object", "required": ["channel", "share", "budget"], "additionalProperties": False,
            "properties": {"channel": _CHANNEL, "share": numbers.schema("share"), "budget": numbers.schema("money")}}},
        "share_total": numbers.schema("share"), "allocated": numbers.schema("money"), "unallocated": numbers.schema("money"),
        "warnings": WARNINGS,
    },
}
_MAY_BE_MISSING = ("cpa", "revenue", "roas", "incremental_conversions", "icpa", "incremental_revenue", "iroas")
_FORECAST_ROW = {key: numbers.schema(kind, nullable=key in _MAY_BE_MISSING) for key, kind in _FORECAST_KINDS.items()}
FORECAST_OUTPUT = {
    "type": "object", "required": ["currency", "rows", "total", "warnings"], "additionalProperties": False,
    "properties": {
        "currency": _CURRENCY,
        "rows": {"type": "array", "items": {"type": "object", "required": ["channel", *_FORECAST_ROW], "additionalProperties": False,
                                            "properties": {"channel": _CHANNEL, **_FORECAST_ROW}}},
        "total": {"type": "object", "required": list(_FORECAST_ROW), "additionalProperties": False,
                  "properties": _FORECAST_ROW},
        "warnings": WARNINGS,
    },
}
ACTUAL_ROW = {**{key: numbers.schema(kind, nullable=True) for key, kind in _ACTUAL_SUMS.items()},
               **{key: numbers.schema(spec[3], nullable=True) for key, spec in _ACTUAL_RATIOS.items()}}
ACTUALS_ROW_INPUT = {
    "type": "object", "required": ["channel", "spend", "conversions"], "additionalProperties": False,
    "properties": {"channel": _CHANNEL, "spend": numbers.schema("money", **_AMOUNT),
                   "impressions": numbers.schema("count", nullable=True, **_AMOUNT),
                   "clicks": numbers.schema("count", nullable=True, **_AMOUNT), "conversions": numbers.schema("count", **_AMOUNT),
                   "revenue": numbers.schema("money", nullable=True, **_AMOUNT)},
}

CALCULATORS = (
    Calculator(
        "mix.allocate", "1.0.0", "예산 배분",
        {"type": "object", "required": ["currency", "total_budget", "channels"], "additionalProperties": False, "properties": {
            "currency": _CURRENCY, "total_budget": numbers.schema("money", exclusiveMinimum=0, maximum=numbers.MAX_AMOUNT),
            "channels": {"type": "array", "minItems": 1, "maxItems": MAX_CHANNELS, "items": {
                "type": "object", "required": ["channel", "share"], "additionalProperties": False,
                "properties": {"channel": _CHANNEL, "share": _SHARE, "min_share": _OPTIONAL_SHARE, "max_share": _OPTIONAL_SHARE}}}}},
        ALLOCATE_OUTPUT, allocate,
    ),
    Calculator(
        "mix.forecast", "1.0.0", "성과 예측",
        {"type": "object", "required": ["currency", "channels"], "additionalProperties": False, "properties": {
            "currency": _CURRENCY,
            "channels": {"type": "array", "minItems": 1, "maxItems": MAX_CHANNELS, "items": {
                "type": "object", "required": ["channel", "budget", "assumptions"], "additionalProperties": False,
                "properties": {"channel": _CHANNEL, "budget": numbers.schema("money", **_AMOUNT), "assumptions": ASSUMPTIONS_INPUT}}}}},
        FORECAST_OUTPUT, forecast,
    ),
    Calculator(
        "mix.actuals", "1.0.0", "가져온 성과의 관측 지표",
        {"type": "object", "required": ["currency", "rows"], "additionalProperties": False, "properties": {
            "currency": _CURRENCY, "rows": {"type": "array", "minItems": 1, "maxItems": MAX_ROWS, "items": ACTUALS_ROW_INPUT}}},
        {"type": "object", "required": ["currency", "rows", "total", "warnings"], "additionalProperties": False, "properties": {
            "currency": _CURRENCY,
            "rows": {"type": "array", "items": {"type": "object", "required": ["channel", *ACTUAL_ROW], "additionalProperties": False,
                                                "properties": {"channel": _CHANNEL, **ACTUAL_ROW}}},
            "total": {"type": "object", "required": list(ACTUAL_ROW), "additionalProperties": False, "properties": ACTUAL_ROW},
            "warnings": WARNINGS}},
        actuals,
    ),
)
