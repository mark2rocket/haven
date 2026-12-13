"""`lift.design`, `lift.two_group`, `lift.geo_did` (부록 L "통계 정의"): 홀드아웃 설계, 2집단 분석, 지역 전후 비교.

배정밀도를 쓰지 않는다(`numbers.py`). 유리수로 정해지는 값(전환율, 차이, Lift, 증분 전환·매출, iCPA, iROAS, 증분 계수, 설계의
효과와 기대율, 표본 식의 유리수 부분)은 분수로 정확히 계산해 반올림의 경계가 흔들리지 않는다. 무리수인 것(분위수, p 값, 제곱근이 든
검정 통계량과 신뢰구간의 폭)만 십진 60자리로 계산한다(`stats.py`). 출력만 반올림한다. 표본 수와 기간은 올림이다.
증분 계수(`incrementality_factor`)는 이 계산기들의 출력이다: 미디어 플랜의 `measured` 가정치는 이 값만 쓴다.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from fractions import Fraction

from ..contracts.store import ContractSet
from . import CalcError, Calculator, numbers, stats
from .mix import MAX_ROWS, WARNINGS, warning

ALPHA, POWER = Fraction(5, 100), Fraction(8, 10)  # 유의수준(양측)과 검정력의 기본값
MIN_CONVERSIONS = 100  # 집단당 전환이 이보다 적으면 표본 부족 경고
MIN_GEOS = 4  # 집단당 지역이 이보다 적으면 신뢰구간을 내지 않는다
MIN_SAMPLE = 2  # 집단당 표본이 이보다 적은 설계는 내지 않는다
_PROBABILITY = {"exclusiveMinimum": 0, "exclusiveMaximum": 1}
_COUNT_LIMIT = {"minimum": 0, "maximum": numbers.MAX_AMOUNT}


def _round(value: Decimal | Fraction | None, kind: str) -> float | None:
    return None if value is None else numbers.rounded(value, kind)


def _significance(p_value: Decimal | None, alpha: Fraction, warnings: list[dict]) -> bool | None:
    if p_value is None:
        return None
    if p_value < alpha:
        return True
    warnings.append(warning("/p_value", "not_significant", "차이가 유의하지 않다(p 값이 유의수준 이상이다)", p_value))
    return False


def _small_sample(test: int | Decimal | Fraction, control: int | Decimal | Fraction, warnings: list[dict]) -> None:
    if min(test, control) < MIN_CONVERSIONS:
        warnings.append(warning("/conversions", "small_sample", f"표본 부족: 집단당 전환이 {MIN_CONVERSIONS}건 미만이다",
                                numbers.rounded(min(test, control), "rate"), [f">= {MIN_CONVERSIONS}"]))


def _factor(lifted: Fraction, base: Fraction, warnings: list[dict]) -> Fraction | None:
    """증분 계수 = 증분 전환 / 실험 집단의 전환. 증분이 없으면 0, 1 을 넘으면 1 이다."""
    if lifted <= 0:
        warnings.append(warning("/incrementality_factor", "no_lift", "증분이 관측되지 않았다. 증분 계수는 0 이다", 0))
        return Fraction(0)
    if base <= 0:
        warnings.append(warning("/incrementality_factor", "undefined_ratio", "실험 집단의 전환이 0 이라 증분 계수를 계산할 수 없다"))
        return None
    if lifted > base:
        warnings.append(warning("/incrementality_factor", "factor_capped", "증분 전환이 실험 집단의 전환보다 많다. 증분 계수는 1 로 둔다", 1))
        return Fraction(1)
    return lifted / base


def _icpa(spend: Fraction | None, lifted: Fraction) -> float | None:
    """iCPA = 지출 / 증분 전환. 증분이 없으면 값이 없다(`no_lift` 경고가 증분 계수와 함께 나간다)."""
    return None if spend is None or lifted <= 0 else numbers.rounded(spend / lifted, "money")


def _iroas(revenue: Fraction | None, spend: Fraction | None, warnings: list[dict]) -> float | None:
    """iROAS = 증분 매출 / 지출."""
    if revenue is None or spend is None:
        return None
    if spend == 0:
        warnings.append(warning("/iroas", "undefined_ratio", "지출이 0 이라 iROAS 를 계산할 수 없다"))
        return None
    return numbers.rounded(revenue / spend, "multiple")


# ---- lift.design ----


@stats.precise
def design(payload: dict, contracts: ContractSet) -> dict:
    alpha, power = numbers.exact(payload.get("alpha", ALPHA)), numbers.exact(payload.get("power", POWER))
    effect, sample = payload.get("mde_relative"), payload.get("sample_per_group")
    if (effect is None) == (sample is None):
        raise CalcError(["mde_relative 와 sample_per_group 가운데 하나만 준다"])
    base = numbers.exact(payload["baseline_rate"])
    critical = stats.z_quantile(1 - alpha / 2) + stats.z_quantile(power)
    if critical <= 0:  # 검정력이 낮고 유의수준이 높으면 표본 식이 0 이하가 된다: 설계가 아니다
        raise CalcError(["/power: 이 alpha 와 power 로는 설계할 수 없다(z(1−α/2) + z(power) 가 0 이하다). 검정력을 높이거나 유의수준을 낮춘다"])
    strength = Fraction(critical) ** 2  # k = (z 합)². 십진 60자리로 구한 z 를 그대로 분수로 옮겨 나머지 식은 정확히 계산한다
    if effect is not None:
        # 효과와 기대율은 유리수다: d = p₁ × 상대 효과, p₂ = p₁ + d. 표본 식의 분모도 그 d 다.
        difference = base * numbers.exact(effect)
        expected = base + difference
        if expected >= 1:
            raise CalcError(["/mde_relative: 기대 전환율이 1 이상이 된다"])
        sample = numbers.ceiling(strength * (base * (1 - base) + expected * (1 - expected)) / difference ** 2)
        if sample < MIN_SAMPLE:
            raise CalcError([f"/mde_relative: 집단당 표본이 {MIN_SAMPLE} 미만인 설계가 된다. 더 작은 효과나 더 엄격한 alpha·power 로 설계한다"])
        if sample > numbers.MAX_AMOUNT:  # 역산이 받는 표본의 상한과 같다
            raise CalcError(["/mde_relative: 집단당 표본이 10^12 을 넘는 설계가 된다. 더 큰 효과나 더 높은 기준 전환율로 설계한다"])
        relative = difference / base
    else:
        # 같은 식을 차이 d 에 대해 푼다: (n + k) d² − k(1 − 2p₁) d − 2k p₁(1 − p₁) = 0 의 양의 근(제곱근이 들어 무리수다)
        a, b, c = sample + strength, -strength * (1 - 2 * base), -2 * strength * base * (1 - base)
        difference = (stats.decimal(-b) + stats.root(b * b - 4 * a * c)) / stats.decimal(2 * a)
        expected = stats.decimal(base) + difference
        if expected >= 1:
            raise CalcError(["/sample_per_group: 기대 전환율이 1 이상이 된다. 이 표본으로 검출할 수 있는 효과가 전환율의 범위를 넘는다. 표본을 늘린다"])
        relative = difference / stats.decimal(base)
    warnings: list[dict] = []
    _small_sample(sample * base, sample * expected, warnings)
    return {
        "baseline_rate": numbers.rounded(base, "rate"), "expected_rate": numbers.rounded(expected, "rate"),
        "mde_absolute": numbers.rounded(difference, "rate"), "mde_relative": numbers.rounded(relative, "rate"),
        "sample_per_group": sample, "total_sample": 2 * sample, "days": numbers.ceiling(Fraction(2 * sample, payload["daily_users"])),
        "alpha": numbers.rounded(alpha, "rate"), "power": numbers.rounded(power, "rate"), "warnings": warnings,
    }


# ---- lift.two_group ----


@stats.precise
def two_group(payload: dict, contracts: ContractSet) -> dict:
    test, control, alpha = payload["test"], payload["control"], numbers.exact(payload.get("alpha", ALPHA))
    for name, group in (("test", test), ("control", control)):
        if group["conversions"] > group["users"]:
            raise CalcError([f"/{name}/conversions: 전환이 대상 수보다 많다"])
    warnings: list[dict] = []
    n_t, n_c = test["users"], control["users"]
    # 전환율과 분산은 분수다(정확하다). 제곱근과 분위수가 드는 검정 통계량과 구간의 폭만 십진수다.
    p_t, p_c = Fraction(test["conversions"], n_t), Fraction(control["conversions"], n_c)
    exact_difference = p_t - p_c
    difference = stats.decimal(exact_difference)
    critical = stats.z_quantile(1 - alpha / 2)

    pooled = Fraction(test["conversions"] + control["conversions"], n_t + n_c)
    pooled_variance = pooled * (1 - pooled) * (Fraction(1, n_t) + Fraction(1, n_c))
    if pooled_variance == 0:
        warnings.append(warning("/z", "no_variance", "두 집단의 전환이 전부 0 이거나 전부 전환이라 검정할 수 없다"))
        z = p_value = None
    else:
        z = difference / stats.root(pooled_variance)
        p_value = stats.normal_two_sided_p(z)
    margin = critical * stats.root(p_t * (1 - p_t) / n_t + p_c * (1 - p_c) / n_c)

    if p_c == 0:
        warnings.append(warning("/lift", "undefined_ratio", "대조 집단의 전환율이 0 이라 Lift 를 계산할 수 없다"))
        exact_lift = lift = lift_margin = None
    else:
        exact_lift = exact_difference / p_c
        lift = stats.decimal(exact_lift)
        # 비율 p_t/p_c 에 대한 델타 방법(선형 척도): Var = Var(p_t)/p_c² + p_t²·Var(p_c)/p_c⁴
        lift_margin = critical * stats.root(p_t * (1 - p_t) / n_t / p_c ** 2 + p_t ** 2 * (p_c * (1 - p_c) / n_c) / p_c ** 4)

    lifted = exact_difference * n_t
    revenue = None
    if test.get("revenue") is not None and control.get("revenue") is not None:
        revenue = (numbers.exact(test["revenue"]) / n_t - numbers.exact(control["revenue"]) / n_c) * n_t
    significant = _significance(p_value, alpha, warnings)
    _small_sample(test["conversions"], control["conversions"], warnings)
    designed, observed = payload.get("design_days"), payload.get("observed_days")
    if designed is not None and observed is not None and observed < designed:
        warnings.append(warning("/observed_days", "short_period", "관측 기간이 설계 기간보다 짧다", observed, [f">= {designed}"]))
    factor = _factor(lifted, Fraction(test["conversions"]), warnings)
    spend = numbers.exact(test["spend"])
    return {
        "rate_test": numbers.rounded(p_t, "rate"), "rate_control": numbers.rounded(p_c, "rate"),
        "rate_diff": numbers.rounded(exact_difference, "rate"), "rate_diff_low": numbers.rounded(difference - margin, "rate"),
        "rate_diff_high": numbers.rounded(difference + margin, "rate"), "z": _round(z, "stat"), "p_value": _round(p_value, "p_value"),
        "significant": significant, "lift": _round(exact_lift, "rate"),
        "lift_low": None if lift is None else numbers.rounded(lift - lift_margin, "rate"),
        "lift_high": None if lift is None else numbers.rounded(lift + lift_margin, "rate"),
        "incremental_conversions": numbers.rounded(lifted, "count"),
        "incremental_conversions_low": numbers.rounded((difference - margin) * n_t, "count"),
        "incremental_conversions_high": numbers.rounded((difference + margin) * n_t, "count"),
        "icpa": _icpa(spend, lifted),
        "incremental_revenue": _round(revenue, "money"), "iroas": _iroas(revenue, spend, warnings),
        "incrementality_factor": _round(factor, "rate"), "alpha": numbers.rounded(alpha, "rate"), "warnings": warnings,
    }


# ---- lift.geo_did ----


def _geo_table(rows: list[dict]) -> dict[str, dict]:
    """지역 → {group, pre{날짜: 줄}, post{날짜: 줄}}. 구조가 맞지 않으면 계산하지 않는다."""
    geos: dict[str, dict] = {}
    problems = []
    for index, row in enumerate(rows):
        try:
            day = date.fromisoformat(row["date"])
        except ValueError:
            problems.append(f"/rows/{index}/date: YYYY-MM-DD 형식의 날짜가 아니다")
            continue
        geo = geos.setdefault(row["geo"], {"group": row["group"], "pre": {}, "post": {}})
        if geo["group"] != row["group"]:
            problems.append(f"/rows/{index}/group: 지역 {row['geo']} 가 두 집단에 속한다")
        elif day in geo["pre"] or day in geo["post"]:
            problems.append(f"/rows/{index}/date: 지역 {row['geo']} 의 {row['date']} 줄이 두 번 있다")
        else:
            geo[row["period"]][day] = row
    for name, geo in geos.items():
        if not geo["pre"] or not geo["post"]:
            problems.append(f"/rows: 지역 {name} 에 사전 또는 사후 기간의 줄이 없다")
        elif max(geo["pre"]) >= min(geo["post"]):
            problems.append(f"/rows: 지역 {name} 의 사전 기간이 사후 기간보다 뒤에 있다")
    for group in ("test", "control"):
        if not any(geo["group"] == group for geo in geos.values()):
            problems.append(f"/rows: {group} 집단의 지역이 없다")
    if problems:
        raise CalcError(problems[:20])
    return geos


def _daily_mean(days: dict, key: str) -> Fraction | None:
    values = [row.get(key) for row in days.values()]
    return None if any(value is None for value in values) else sum(map(numbers.exact, values), Fraction(0)) / len(values)


def _did(geos: dict[str, dict], key: str) -> dict | None:
    """지역별 일평균의 (사후 − 사전)을 집단별로 평균해 뺀다. 그 열이 빈 줄이 있으면 계산하지 않는다. 값은 분수다."""
    changes: dict[str, list[Fraction]] = {"test": [], "control": []}
    for geo in geos.values():
        before, after = _daily_mean(geo["pre"], key), _daily_mean(geo["post"], key)
        if before is None or after is None:
            return None
        changes[geo["group"]].append(after - before)
    means = {group: sum(values) / len(values) for group, values in changes.items()}
    return {"changes": changes, "means": means, "estimate": means["test"] - means["control"]}


@stats.precise
def geo_did(payload: dict, contracts: ContractSet) -> dict:
    alpha = numbers.exact(payload.get("alpha", ALPHA))
    geos = _geo_table(payload["rows"])
    warnings: list[dict] = []
    found = _did(geos, "conversions")
    estimate, changes = found["estimate"], found["changes"]
    n_t, n_c = len(changes["test"]), len(changes["control"])

    low = high = t = p_value = df = None
    if min(n_t, n_c) < MIN_GEOS:
        warnings.append(warning("/ci_low", "ci_unavailable", f"신뢰구간 산출 불가: 집단당 지역이 {MIN_GEOS}개 미만이다",
                                min(n_t, n_c), [f">= {MIN_GEOS}"]))
    else:
        df = n_t + n_c - 2
        squares = sum((value - found["means"][group]) ** 2 for group, values in changes.items() for value in values)
        if squares == 0:
            warnings.append(warning("/t", "no_variance", "지역별 변화량에 차이가 없어 검정할 수 없다"))
        else:
            error = stats.root(squares / df * (Fraction(1, n_t) + Fraction(1, n_c)))  # 합동 분산
            t = stats.decimal(estimate) / error
            p_value = stats.t_two_sided_p(t, df)
            margin = stats.t_quantile(1 - alpha / 2, df) * error
            low, high = stats.decimal(estimate) - margin, stats.decimal(estimate) + margin

    test_geos = [geo for geo in geos.values() if geo["group"] == "test"]
    geo_days = sum(len(geo["post"]) for geo in test_geos)  # 실험 지역의 사후 기간 (지역 × 일)
    lifted = estimate * geo_days
    post = {group: sum((numbers.exact(row["conversions"]) for geo in geos.values() if geo["group"] == group
                        for row in geo["post"].values()), Fraction(0)) for group in ("test", "control")}
    spends = [row.get("spend") for geo in test_geos for row in geo["post"].values()]
    spend = None if any(value is None for value in spends) else sum(map(numbers.exact, spends), Fraction(0))
    revenue = _did(geos, "revenue")
    lifted_revenue = None if revenue is None else revenue["estimate"] * geo_days
    pre_days, post_days = ({day for geo in geos.values() for day in geo[period]} for period in ("pre", "post"))
    uneven = any(len(geo["pre"]) != len(geo["post"]) for geo in geos.values())
    if uneven or len(pre_days) != len(post_days):
        warnings.append(warning("/days", "period_mismatch", "사전 기간과 사후 기간의 길이가 다르다", len(post_days), [str(len(pre_days))]))
    significant = _significance(p_value, alpha, warnings)
    _small_sample(post["test"], post["control"], warnings)
    factor = _factor(lifted, post["test"], warnings)
    return {
        "estimate": numbers.rounded(estimate, "count"), "ci_low": _round(low, "count"), "ci_high": _round(high, "count"),
        "t": _round(t, "stat"), "df": df, "p_value": _round(p_value, "p_value"), "significant": significant,
        "test_change": numbers.rounded(found["means"]["test"], "count"),
        "control_change": numbers.rounded(found["means"]["control"], "count"),
        "geos": {"test": n_t, "control": n_c}, "days": {"pre": len(pre_days), "post": len(post_days)},
        "incremental_conversions": numbers.rounded(lifted, "count"),
        "incremental_conversions_low": None if low is None else numbers.rounded(low * geo_days, "count"),
        "incremental_conversions_high": None if high is None else numbers.rounded(high * geo_days, "count"),
        "icpa": _icpa(spend, lifted),
        "incremental_revenue": _round(lifted_revenue, "money"), "iroas": _iroas(lifted_revenue, spend, warnings),
        "incrementality_factor": _round(factor, "rate"), "alpha": numbers.rounded(alpha, "rate"), "warnings": warnings,
    }


# ---- 스키마 ----

_ALPHA = numbers.schema("rate", **_PROBABILITY)
_USERS = {"type": "integer", "minimum": 1, "maximum": numbers.MAX_AMOUNT}
_EVENTS = {"type": "integer", **_COUNT_LIMIT}
_MONEY = numbers.schema("money", **_COUNT_LIMIT)
_MONEY_OR_NONE = numbers.schema("money", nullable=True, **_COUNT_LIMIT)
_DAYS = {"type": ["integer", "null"], "minimum": 1, "maximum": numbers.MAX_AMOUNT}


def _out(kind: str, nullable: bool = False) -> dict:
    return numbers.schema(kind, nullable=nullable)


_SHARED_OUTPUT = {
    "p_value": _out("p_value", True), "significant": {"type": ["boolean", "null"]},
    "incremental_conversions": _out("count"), "incremental_conversions_low": _out("count", True),
    "incremental_conversions_high": _out("count", True), "icpa": _out("money", True), "incremental_revenue": _out("money", True),
    "iroas": _out("multiple", True), "incrementality_factor": _out("rate", True), "alpha": _out("rate"), "warnings": WARNINGS,
}


def _object(properties: dict) -> dict:
    return {"type": "object", "required": list(properties), "additionalProperties": False, "properties": properties}


DESIGN_INPUT = {
    "type": "object", "required": ["baseline_rate", "daily_users"], "additionalProperties": False, "properties": {
        "baseline_rate": numbers.schema("rate", **_PROBABILITY),
        "mde_relative": numbers.schema("rate", nullable=True, exclusiveMinimum=0, maximum=100),
        "sample_per_group": {"type": ["integer", "null"], "minimum": MIN_SAMPLE, "maximum": numbers.MAX_AMOUNT},
        "daily_users": {"type": "integer", "minimum": 1, "maximum": numbers.MAX_AMOUNT}, "alpha": _ALPHA, "power": _ALPHA}}
DESIGN_OUTPUT = _object({
    "baseline_rate": _out("rate"), "expected_rate": _out("rate"), "mde_absolute": _out("rate"), "mde_relative": _out("rate"),
    "sample_per_group": {"type": "integer"}, "total_sample": {"type": "integer"}, "days": {"type": "integer"},
    "alpha": _out("rate"), "power": _out("rate"), "warnings": WARNINGS})
TWO_GROUP_INPUT = {
    "type": "object", "required": ["test", "control"], "additionalProperties": False, "properties": {
        "test": {"type": "object", "required": ["users", "conversions", "spend"], "additionalProperties": False,
                 "properties": {"users": _USERS, "conversions": _EVENTS, "revenue": _MONEY_OR_NONE, "spend": _MONEY}},
        "control": {"type": "object", "required": ["users", "conversions"], "additionalProperties": False,
                    "properties": {"users": _USERS, "conversions": _EVENTS, "revenue": _MONEY_OR_NONE}},
        "alpha": _ALPHA, "design_days": _DAYS, "observed_days": _DAYS}}
TWO_GROUP_OUTPUT = _object({
    "rate_test": _out("rate"), "rate_control": _out("rate"), "rate_diff": _out("rate"), "rate_diff_low": _out("rate"),
    "rate_diff_high": _out("rate"), "z": _out("stat", True), "lift": _out("rate", True), "lift_low": _out("rate", True),
    "lift_high": _out("rate", True), **_SHARED_OUTPUT})
GEO_ROW = {
    "type": "object", "required": ["date", "geo", "group", "period", "conversions"], "additionalProperties": False, "properties": {
        "date": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"}, "geo": {"type": "string", "minLength": 1, "maxLength": 200},
        "group": {"enum": ["test", "control"]}, "period": {"enum": ["pre", "post"]}, "conversions": _EVENTS,
        "spend": _MONEY_OR_NONE, "revenue": _MONEY_OR_NONE}}
GEO_DID_INPUT = {
    "type": "object", "required": ["rows"], "additionalProperties": False, "properties": {
        "rows": {"type": "array", "minItems": 1, "maxItems": MAX_ROWS, "items": GEO_ROW}, "alpha": _ALPHA}}
_PAIR = {"type": "integer", "minimum": 0}
GEO_DID_OUTPUT = _object({
    "estimate": _out("count"), "ci_low": _out("count", True), "ci_high": _out("count", True), "t": _out("stat", True),
    "df": {"type": ["integer", "null"]}, "test_change": _out("count"), "control_change": _out("count"),
    "geos": _object({"test": _PAIR, "control": _PAIR}), "days": _object({"pre": _PAIR, "post": _PAIR}), **_SHARED_OUTPUT})

CALCULATORS = (
    Calculator("lift.design", "1.0.0", "홀드아웃 설계", DESIGN_INPUT, DESIGN_OUTPUT, design),
    Calculator("lift.two_group", "1.0.0", "2집단 홀드아웃 분석", TWO_GROUP_INPUT, TWO_GROUP_OUTPUT, two_group),
    Calculator("lift.geo_did", "1.0.0", "지역 전후 비교", GEO_DID_INPUT, GEO_DID_OUTPUT, geo_did),
)
