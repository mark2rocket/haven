"""계산기 테스트의 독립 계산(부록 L 의 정의를 분수로 그대로 옮긴 것). `haven_marketing.calc` 의 코드를 쓰지 않는다.

유리수로 정해지는 출력은 분수로 정확히 계산해 견주고, 분포 함수는 구현과 다른 방법으로 구한다:
정규 분포는 교대 급수와 이분법(십진 90자리, π 는 마친의 공식), 그 밖의 무리수 출력은 배정밀도 계산(오차 한 단위 안)으로 본다.
"""
from __future__ import annotations

import math
from decimal import Decimal, localcontext
from fractions import Fraction
from functools import cache
from statistics import NormalDist

SCALES = {"money": 2, "count": 2, "share": 4, "multiple": 4, "stat": 4, "rate": 6, "p_value": 6}
HALF = Fraction(1, 2)


def read(value: int | float | None) -> Fraction | None:
    """JSON 수를 그 십진 표기 그대로 분수로."""
    return None if value is None else Fraction(repr(value))


def is_tie(value: Fraction, kind: str) -> bool:
    """그 자릿수에서 버리는 부분이 정확히 절반인가."""
    return (abs(value) * 10 ** SCALES[kind]) % 1 == HALF


def half_up(value: Fraction | None, kind: str) -> Fraction | None:
    """0 에서 먼 쪽으로 올리는 반올림."""
    if value is None:
        return None
    size = abs(value) * 10 ** SCALES[kind]
    whole = size.numerator // size.denominator
    if size - whole >= HALF:
        whole += 1
    return Fraction(-whole if value < 0 else whole, 10 ** SCALES[kind])


def ceiling(value: Fraction) -> int:
    return -((-value.numerator) // value.denominator)


def over(top: Fraction | None, bottom: Fraction | None) -> Fraction | None:
    return None if top is None or bottom is None or bottom == 0 else top / bottom


def same(found: dict, expected: dict[str, tuple[Fraction | None, str]]) -> list[str]:
    """계산기 출력과 독립 계산이 다른 키들. expected 는 키 → (정확한 값, 종류)."""
    return [f"{key}: {found[key]!r} != {half_up(value, kind)}" for key, (value, kind) in expected.items()
            if read(found[key]) != half_up(value, kind)]


def fits(*tables: dict[str, tuple[Fraction | None, str]]) -> bool:
    """모든 출력이 수의 한계 안인가: 반올림한 뒤 |값 × 10^자릿수| < 10^15 (부록 L)."""
    return all(abs(half_up(value, kind)) * 10 ** SCALES[kind] < 10 ** 15
               for table in tables for value, kind in table.values() if value is not None)


# ---- 미디어믹스 ----


def allocate(total_budget, shares: list) -> dict:
    total, parts = read(total_budget), [read(share) for share in shares]
    exact = [total * part for part in parts]
    cents = [amount * 100 // 1 for amount in exact]
    left = int(half_up(total * sum(parts), "money") * 100) - sum(cents)
    order = sorted(range(len(parts)), key=lambda index: (-(exact[index] * 100 - cents[index]), index))
    for index in order[:left]:
        cents[index] += 1
    return {"budgets": [Fraction(value, 100) for value in cents], "allocated": Fraction(sum(cents), 100),
            "unallocated": total - Fraction(sum(cents), 100), "share_total": sum(parts)}


def forecast_row(budget, cpm, ctr, cvr, aov, factor) -> dict[str, tuple[Fraction | None, str]]:
    budget, cpm, ctr, cvr, aov, factor = map(read, (budget, cpm, ctr, cvr, aov, factor))
    impressions = budget / cpm * 1000
    clicks = impressions * ctr
    conversions = clicks * cvr
    revenue = None if aov is None else conversions * aov
    lifted = None if factor is None else conversions * factor
    lifted_revenue = None if revenue is None or factor is None else revenue * factor
    return {"budget": (budget, "money"), "impressions": (impressions, "count"), "clicks": (clicks, "count"),
            "conversions": (conversions, "count"), "cpa": (over(budget, conversions), "money"), "revenue": (revenue, "money"),
            "roas": (over(revenue, budget), "multiple"), "incremental_conversions": (lifted, "count"),
            "icpa": (over(budget, lifted), "money"), "incremental_revenue": (lifted_revenue, "money"),
            "iroas": (over(lifted_revenue, budget), "multiple")}


def forecast_total(rows: list[dict[str, tuple]]) -> dict[str, tuple[Fraction | None, str]]:
    def added(key: str) -> Fraction | None:
        values = [half_up(*row[key]) for row in rows]
        return None if any(value is None for value in values) else sum(values, Fraction(0))

    sums = {key: added(key) for key in ("budget", "impressions", "clicks", "conversions", "revenue", "incremental_conversions",
                                        "incremental_revenue")}
    return {**{key: (value, rows[0][key][1]) for key, value in sums.items()},
            "cpa": (over(sums["budget"], sums["conversions"]), "money"), "roas": (over(sums["revenue"], sums["budget"]), "multiple"),
            "icpa": (over(sums["budget"], sums["incremental_conversions"]), "money"),
            "iroas": (over(sums["incremental_revenue"], sums["budget"]), "multiple")}


def actuals(rows: list[dict]) -> dict[str, tuple[Fraction | None, str]]:
    kinds = {"spend": "money", "impressions": "count", "clicks": "count", "conversions": "count", "revenue": "money"}
    sums = {key: None if any(row.get(key) is None for row in rows) else sum((read(row[key]) for row in rows), Fraction(0))
            for key in kinds}
    scaled = None if sums["spend"] is None else sums["spend"] * 1000
    return {**{key: (sums[key], kind) for key, kind in kinds.items()},
            "cpm": (over(scaled, sums["impressions"]), "money"), "ctr": (over(sums["clicks"], sums["impressions"]), "rate"),
            "cvr": (over(sums["conversions"], sums["clicks"]), "rate"), "aov": (over(sums["revenue"], sums["conversions"]), "money"),
            "cpa": (over(sums["spend"], sums["conversions"]), "money"), "roas": (over(sums["revenue"], sums["spend"]), "multiple")}


# ---- 증분 ----


def factor_of(lifted: Fraction, base: Fraction) -> Fraction | None:
    if lifted <= 0:
        return Fraction(0)
    return None if base <= 0 else min(lifted / base, Fraction(1))


def two_group(test: dict, control: dict) -> dict[str, tuple[Fraction | None, str]]:
    n_t, n_c = test["users"], control["users"]
    p_t, p_c = Fraction(test["conversions"], n_t), Fraction(control["conversions"], n_c)
    lifted = (p_t - p_c) * n_t
    spend = read(test["spend"])
    revenue = None
    if test.get("revenue") is not None and control.get("revenue") is not None:
        revenue = (read(test["revenue"]) / n_t - read(control["revenue"]) / n_c) * n_t
    return {"rate_test": (p_t, "rate"), "rate_control": (p_c, "rate"), "rate_diff": (p_t - p_c, "rate"),
            "lift": (over(p_t - p_c, p_c), "rate"), "incremental_conversions": (lifted, "count"),
            "icpa": (spend / lifted if lifted > 0 else None, "money"), "incremental_revenue": (revenue, "money"),
            "iroas": (over(revenue, spend), "multiple"), "incrementality_factor": (factor_of(lifted, Fraction(test["conversions"])), "rate")}


def two_group_statistics(test: dict, control: dict, alpha: float = 0.05) -> dict[str, tuple[float | None, str]]:
    """검정 통계량과 구간(배정밀도 계산: 마지막 자리의 한 단위 안에서 견준다)."""
    n_t, n_c = test["users"], control["users"]
    p_t, p_c = test["conversions"] / n_t, control["conversions"] / n_c
    pooled = (test["conversions"] + control["conversions"]) / (n_t + n_c)
    error = math.sqrt(pooled * (1 - pooled) * (1 / n_t + 1 / n_c))
    z = None if error == 0 else (p_t - p_c) / error
    margin = NormalDist().inv_cdf(1 - alpha / 2) * math.sqrt(p_t * (1 - p_t) / n_t + p_c * (1 - p_c) / n_c)
    return {"z": (z, "stat"), "p_value": (None if z is None else math.erfc(abs(z) / math.sqrt(2)), "p_value"),
            "rate_diff_low": (p_t - p_c - margin, "rate"), "rate_diff_high": (p_t - p_c + margin, "rate")}


def geo(rows: list[dict]) -> dict:
    """지역별 일평균의 (사후 − 사전), 집단 평균의 차이와 그것으로 정해지는 값들."""
    geos: dict[str, dict] = {}
    for row in rows:
        geos.setdefault(row["geo"], {"group": row["group"], "pre": [], "post": []})[row["period"]].append(row)

    def changes(key: str) -> dict[str, list[Fraction]] | None:
        found: dict[str, list[Fraction]] = {"test": [], "control": []}
        for item in geos.values():
            if any(row.get(key) is None for row in [*item["pre"], *item["post"]]):
                return None
            mean = {period: sum((read(row[key]) for row in item[period]), Fraction(0)) / len(item[period]) for period in ("pre", "post")}
            found[item["group"]].append(mean["post"] - mean["pre"])
        return found

    def estimate(found: dict[str, list[Fraction]] | None) -> Fraction | None:
        return None if found is None else sum(found["test"]) / len(found["test"]) - sum(found["control"]) / len(found["control"])

    conversions = changes("conversions")
    post = [row for item in geos.values() if item["group"] == "test" for row in item["post"]]
    lifted = estimate(conversions) * len(post)
    spend = None if any(row.get("spend") is None for row in post) else sum((read(row["spend"]) for row in post), Fraction(0))
    revenue = estimate(changes("revenue"))
    lifted_revenue = None if revenue is None else revenue * len(post)
    exact = {"estimate": (estimate(conversions), "count"),
             "test_change": (sum(conversions["test"]) / len(conversions["test"]), "count"),
             "control_change": (sum(conversions["control"]) / len(conversions["control"]), "count"),
             "incremental_conversions": (lifted, "count"),
             "icpa": (None if spend is None or lifted <= 0 else spend / lifted, "money"),
             "incremental_revenue": (lifted_revenue, "money"), "iroas": (over(lifted_revenue, spend), "multiple"),
             "incrementality_factor": (factor_of(lifted, sum((read(row["conversions"]) for row in post), Fraction(0))), "rate")}
    return {"exact": exact, "changes": conversions, "estimate": estimate(conversions)}


def design(baseline, effect, daily_users: int, alpha=0.05, power=0.8) -> dict:
    """정방향 설계: d = p₁ × 상대 효과, p₂ = p₁ + d, n = ⌈k [p₁(1−p₁) + p₂(1−p₂)] / d²⌉, 기간 = ⌈2n / 일평균 대상⌉."""
    base, relative = read(baseline), read(effect)
    difference = base * relative
    expected = base + difference
    strength = Fraction(z_quantile(1 - read(alpha) / 2) + z_quantile(read(power))) ** 2
    sample = None if expected >= 1 else ceiling(strength * (base * (1 - base) + expected * (1 - expected)) / difference ** 2)
    return {"expected": expected, "difference": difference, "sample": sample,
            "days": None if sample is None else ceiling(Fraction(2 * sample, daily_users)), "strength": strength}


# ---- 분포 함수: 구현과 다른 방법 ----

DIGITS = 90


@cache
def pi() -> Decimal:
    """마친의 공식 π = 16·arctan(1/5) − 4·arctan(1/239) 를 분수 급수로."""
    def arctan_inverse(n: int) -> Fraction:
        total, power, k = Fraction(0), Fraction(1, n), 0
        while power > Fraction(1, 10 ** (DIGITS + 5)):
            total += power / (2 * k + 1) * (-1) ** k
            power /= n * n
            k += 1
        return total

    value = 16 * arctan_inverse(5) - 4 * arctan_inverse(239)
    with localcontext() as context:
        context.prec = DIGITS
        return Decimal(value.numerator) / Decimal(value.denominator)


def normal_cdf(x: Decimal) -> Decimal:
    """Φ(x) = 1/2 + (1/√(2π)) Σ (−1)ⁿ x^(2n+1) / (n! 2ⁿ (2n+1)) — 교대 급수(구현은 항이 전부 양수인 다른 급수를 쓴다)."""
    with localcontext() as context:
        context.prec = DIGITS
        term, total, n = x, x, 0
        while abs(term) > Decimal(10) ** -(DIGITS - 5):
            n += 1
            term = -term * x * x / (2 * n)
            total += term / (2 * n + 1)
        return Decimal("0.5") + total / (2 * pi()).sqrt()


@cache
def z_quantile(probability: Fraction) -> Decimal:
    """Φ(z) = p 인 z 를 이분법으로(구현은 뉴턴법이다)."""
    if probability < HALF:
        return z_quantile(1 - probability).copy_negate()  # 부호만 바꾼다(주변 자릿수로 다시 반올림하지 않는다)
    with localcontext() as context:
        context.prec = DIGITS
        target, low, high = Decimal(probability.numerator) / Decimal(probability.denominator), Decimal(0), Decimal(8)
        for _ in range(270):
            middle = (low + high) / 2
            low, high = (middle, high) if normal_cdf(middle) < target else (low, middle)
        return (low + high) / 2


# 스튜던트 t 분포(배정밀도): 정칙 불완전 베타 함수의 연분수(구현은 정수 자유도의 닫힌 식을 쓴다)


def _beta_fraction(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    result = d
    for m in range(1, 2000):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)), -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + numerator / c
            c = c if abs(c) > tiny else tiny
            step = d * c
            result *= step
        if abs(step - 1.0) < 1e-15:
            return result
    raise ArithmeticError("불완전 베타 함수가 수렴하지 않았다")


def t_two_sided_p(t: float, df: int) -> float:
    """양측 p 값 = I_{df/(df+t²)}(df/2, 1/2)."""
    a, b, x = df / 2.0, 0.5, df / (df + t * t)
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_fraction(a, b, x) / a
    return 1.0 - front * _beta_fraction(b, a, 1.0 - x) / b


def t_quantile(probability: float, df: int) -> float:
    target, low, high = 2.0 * (1.0 - probability), 0.0, 1.0
    while t_two_sided_p(high, df) > target:
        high *= 2.0
    for _ in range(200):
        middle = (low + high) / 2.0
        low, high = (middle, high) if t_two_sided_p(middle, df) > target else (low, middle)
    return (low + high) / 2.0
