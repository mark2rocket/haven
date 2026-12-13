"""계산기는 입력에서 마지막 반올림까지 배정밀도를 거치지 않는다(부록 L "수의 규칙"·"통계 정의", 완료선 c1).

유리수로 정해지는 값(배분, 예측, 점추정, 설계의 효과와 표본 식)은 분수로 정확히 계산하고, 무리수인 값(분위수, p 값, 제곱근)만
십진 60자리로 계산한다. 기준값은 손으로 계산한 것이고 과정을 주석에 적는다.
"""
from __future__ import annotations

import ast
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

import calc_oracle as oracle
import pytest

from haven_marketing import calc
from haven_marketing.calc import numbers, stats
from haven_marketing.contracts import store

CALC = Path(calc.__file__).resolve().parent


@pytest.fixture
def contracts(home):
    return store.load(None)


# ---- 검토에서 나온 사례: 절반 경계와 큰 표본 ----


@pytest.mark.parametrize("baseline, effect, absolute, expected", [
    # 0.01075 × 0.05 = 0.0005375 → 0.000538 (절반은 올린다). 기대율 = 0.01075 + 0.0005375 = 0.0112875 → 0.011288
    (0.01075, 0.05, 0.000538, 0.011288),
    # 0.01005 × 0.15 = 0.0015075 → 0.001508. 기대율 = 0.0115575 → 0.011558
    (0.01005, 0.15, 0.001508, 0.011558),
])
def test_design_rounds_the_effect_from_its_exact_decimal_value(contracts, baseline, effect, absolute, expected):
    found = calc.run("lift.design", {"baseline_rate": baseline, "mde_relative": effect, "daily_users": 10}, contracts)
    assert (found["mde_absolute"], found["expected_rate"], found["mde_relative"]) == (absolute, expected, effect)


@pytest.mark.parametrize("baseline, effect, sample, days", [
    # p₂ = 0.2500025, d = 0.0000025, k = (1.959963984540054… + 0.841621233572914…)² = 7.848879734…
    # n = k × [0.25 × 0.75 + 0.2500025 × 0.7499975] ÷ d² = 470,934,353,829.04… → 올림 470,934,353,830. 기간 = 2n ÷ 10 = 94,186,870,766
    (0.25, 0.00001, 470934353830, 94186870766),
    # p₁ = 0.5, d = 0.0000025: n = k × [0.25 + 0.5000025 × 0.4999975] ÷ d² → 627,910,378,741
    (0.5, 0.000005, 627910378741, 125582075749),
])
def test_design_computes_a_large_sample_without_losing_people(contracts, baseline, effect, sample, days):
    found = calc.run("lift.design", {"baseline_rate": baseline, "mde_relative": effect, "daily_users": 10}, contracts)
    assert (found["sample_per_group"], found["total_sample"], found["days"]) == (sample, 2 * sample, days)


def test_a_forecast_keeps_an_exact_half_through_a_division(contracts):
    """예산 1, CPM 9, CTR 0.000855: 노출 = 1 ÷ 9 × 1000 = 111.111…, 클릭 = 1000 × 0.000855 ÷ 9 = 0.095 (정확히 절반) → 0.10.
    나눗셈을 자릿수에서 끊은 뒤 곱하면 0.0949999… 가 되어 0.09 로 내려간다."""
    given = {key: {"value": value, "source": "user_input"} for key, value in (("cpm", 9), ("ctr", 0.000855), ("cvr", 1))}
    row = calc.run("mix.forecast", {"currency": "KRW", "channels": [{"channel": "meta", "budget": 1, "assumptions": {
        **given, "aov": None, "incrementality": None}}]}, contracts)["rows"][0]
    assert (row["impressions"], row["clicks"], row["conversions"]) == (111.11, 0.1, 0.1)


# ---- 분포 함수: 구현과 다른 방법으로 구한 값 ----


def test_the_distribution_functions_agree_with_an_independent_computation():
    """정규 분위수는 교대 급수·이분법으로 따로 구한 값과 소수 45자리까지, π 는 마친의 공식과, t 분포는 연분수로 구한 배정밀도 값과 같다."""
    with localcontext() as context:  # 견주는 쪽의 십진 연산도 기본 28자리가 아니라 넉넉한 자릿수로 한다
        context.prec = oracle.DIGITS
        assert abs(stats.PI - oracle.pi()) < Decimal(10) ** -78
        for probability in (Fraction(975, 1000), Fraction(8, 10), Fraction(995, 1000), Fraction(1, 2) + Fraction(1, 10**6), Fraction(9, 10),
                            1 - Fraction(5, 10**7), Fraction(2, 10), Fraction(1, 40)):
            assert abs(stats.z_quantile(probability) - oracle.z_quantile(probability)) < Decimal(10) ** -45, probability
        assert stats.z_quantile(Fraction(1, 2)) == 0 and stats.z_quantile(Fraction(1, 40)) == stats.z_quantile(Fraction(39, 40)).copy_negate()
        for z in ("0.5", "1.959964", "3.3", "7.25", "14.9"):
            tail = 2 * (1 - oracle.normal_cdf(Decimal(z)))
            assert abs(stats.normal_two_sided_p(Decimal(z)) - tail) < Decimal(10) ** -40, z
        assert stats.normal_two_sided_p(Decimal("15.1")) == 0 and stats.normal_two_sided_p(0) == 1
        for df in (1, 2, 3, 4, 5, 6, 7, 9, 10, 17, 30, 61, 120, 999, 5000):
            for t in (0.25, 1.0, 2.0, 2.5, 6.5, 30.0):
                assert abs(float(stats.t_two_sided_p(t, df)) - oracle.t_two_sided_p(t, df)) < 1e-11, (t, df)
            for probability in (0.9, 0.975, 0.995, 0.9995):
                found = stats.t_quantile(probability, df)
                assert abs(float(found) / oracle.t_quantile(probability, df) - 1) < 1e-10, (probability, df)
                # 분위수에서의 양측 꼬리는 그 확률이다(구현 안의 두 함수가 서로 맞는다).
                assert abs(stats.t_two_sided_p(found, df) - 2 * (1 - Decimal(repr(probability)))) < Decimal(10) ** -45
        assert abs(stats.root(Fraction(2)) ** 2 - 2) < Decimal(10) ** -55


# ---- 잠금: 계산에 배정밀도가 끼지 않는다 ----


class NoArithmetic(float):
    """계산기에 넣는 JSON 소수의 대역: 십진 표기로 읽는 것(repr)과 견주는 것만 된다. 연산과 이진 값의 변환은 전부 멈춘다."""

    def _stop(self, *args):
        raise AssertionError(f"계산기가 배정밀도 수 {float.__repr__(self)} 로 직접 계산했다")

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _stop
    __floordiv__ = __rfloordiv__ = __mod__ = __rmod__ = __pow__ = __rpow__ = __neg__ = __abs__ = __round__ = _stop
    __float__ = __int__ = __trunc__ = as_integer_ratio = _stop


class NoDivision(int):
    """계산기에 넣는 JSON 정수의 대역: 정수끼리의 `/` 는 배정밀도를 만든다."""

    def _stop(self, *args):
        raise AssertionError(f"계산기가 정수 {int(self)} 를 `/` 로 나눠 배정밀도 수를 만들었다")

    __truediv__ = __rtruediv__ = __float__ = _stop


def guarded(value):
    if isinstance(value, dict):
        return {key: guarded(item) for key, item in value.items()}
    if isinstance(value, list):
        return [guarded(item) for item in value]
    if isinstance(value, float):
        return NoArithmetic(value)
    return NoDivision(value) if isinstance(value, int) and not isinstance(value, bool) else value


GEO_ROWS = [{"date": f"2026-{month}-{day:02d}", "geo": f"{group}{index}", "group": group, "period": period,
             "conversions": 50 + index + (day if period == "post" and group == "test" else 0), "spend": 1000.25, "revenue": 90000.5}
            for group in ("test", "control") for index in range(4) for month, period in (("10", "pre"), ("11", "post")) for day in (1, 2, 3)]
ASSUMED = {"cpm": {"value": 8000.5, "source": "llm_guess"}, "ctr": {"value": 0.0125, "source": "user_input"},
           "cvr": {"value": 0.02, "source": "user_input"}, "aov": {"value": 50000.25, "source": "user_input"},
           "incrementality": {"value": 0.166667, "source": "measured"}}
PAYLOADS = [
    ("mix.allocate", {"currency": "KRW", "total_budget": 30000000.55, "channels": [
        {"channel": "meta", "share": 0.3333, "min_share": 0.5, "max_share": 0.9}, {"channel": "google", "share": 0.3333, "max_share": 0.2},
        {"channel": "naver", "share": 0.3334}]}),
    ("mix.forecast", {"currency": "KRW", "channels": [{"channel": "meta", "budget": 18000000.5, "assumptions": ASSUMED},
                                                      {"channel": "google", "budget": 0, "assumptions": {**ASSUMED, "aov": None}}]}),
    ("mix.actuals", {"currency": "KRW", "rows": [
        {"channel": "meta", "spend": 2000000.5, "impressions": 400000, "clicks": 8000, "conversions": 160.5, "revenue": 8000000.25},
        {"channel": "meta", "spend": 1.5, "impressions": 3, "clicks": 1, "conversions": 0, "revenue": None},
        {"channel": "google", "spend": 0, "impressions": None, "clicks": None, "conversions": 0, "revenue": None}]}),
    ("lift.design", {"baseline_rate": 0.02, "mde_relative": 0.2, "daily_users": 2000, "alpha": 0.05, "power": 0.8}),
    ("lift.design", {"baseline_rate": 0.02, "sample_per_group": 21000, "daily_users": 2000}),
    ("lift.two_group", {"test": {"users": 10000, "conversions": 1200, "revenue": 12000000.5, "spend": 600000.5},
                        "control": {"users": 10000, "conversions": 1000, "revenue": 10000000}, "alpha": 0.01,
                        "design_days": 14, "observed_days": 7}),
    ("lift.two_group", {"test": {"users": 14, "conversions": 0, "spend": 1}, "control": {"users": 14, "conversions": 0}}),
    ("lift.geo_did", {"rows": GEO_ROWS, "alpha": 0.1}),
    ("lift.geo_did", {"rows": [row for row in GEO_ROWS if row["geo"][-1] in "01"]}),
]


@pytest.mark.parametrize("calculator_id, payload", PAYLOADS, ids=[f"{index}-{item[0]}" for index, item in enumerate(PAYLOADS)])
def test_no_calculator_does_arithmetic_on_a_json_float(contracts, calculator_id, payload):
    """입력의 JSON 수를 연산이 막힌 대역으로 바꿔 넣어도 결과가 같다: 입력은 `numbers.dec` 로만 읽히고 계산은 분수·십진수로 간다."""
    expected = calc.run(calculator_id, payload, contracts)
    assert calc.get(calculator_id).fn(guarded(payload), contracts) == expected


def test_rounding_refuses_a_float_that_slipped_into_a_calculation():
    """계산 중간에 배정밀도가 섞이면 마지막 반올림에서 멈춘다(조용히 근사값이 나가지 않는다)."""
    for wrong in (0.125, 1 / 3, True):
        with pytest.raises(TypeError):
            numbers.rounded(wrong, "money")
    with pytest.raises(TypeError):
        numbers.ceiling(2.5)
    assert numbers.rounded(Fraction(1, 8), "money") == 0.13 and numbers.rounded(Decimal("0.125"), "money") == 0.13
    assert numbers.ceiling(Fraction(5, 2)) == 3 and numbers.ceiling(Decimal("-2.5")) == -2 and numbers.ceiling(4) == 4


def test_the_calculator_sources_have_one_way_in_and_one_way_out_for_floats():
    """`calc/` 의 소스에 float 리터럴, `math`·`statistics`, `float(` 호출이 없다. 예외는 `numbers.py` 의 출구 하나(`rounded`)다.
    JSON 수를 십진 표기로 읽는 `repr` 도 입구 하나(`dec`)뿐이다. (정수끼리의 `/` 는 소스만으로는 보이지 않는다: 위의 대역 테스트가 본다.)"""
    found = []
    for path in sorted(CALC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

        def function_of(node: ast.AST) -> str:
            while node in owner:
                node = owner[node]
                if isinstance(node, ast.FunctionDef):
                    return node.name
            return "<module>"

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, (float, complex)):
                found.append((path.name, node.lineno, "float 리터럴"))
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                found += [(path.name, node.lineno, f"import {name}") for name in names if name.split(".")[0] in ("math", "cmath", "statistics")]
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("float", "repr", "round"):
                found.append((path.name, function_of(node), f"{node.func.id}("))
    assert sorted(found) == [("numbers.py", "dec", "repr("), ("numbers.py", "rounded", "float(")]
