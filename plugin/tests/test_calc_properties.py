"""성질 테스트(부록 L, 완료선 c1): 무작위 입력 수백 건에서 계산기의 출력이 구현과 독립인 분수 계산(`calc_oracle.py`)과 완전히 같다.

입력은 시드를 고정한 작은 격자에서 뽑는다. 고른 무작위 수는 반올림의 경계(정확한 절반)에 거의 닿지 않으므로,
격자를 경계가 자주 나오게 잡고 계산기마다 경계에 걸린 출력이 충분히 있었는지 함께 센다.
"""
from __future__ import annotations

import random
from fractions import Fraction

import calc_oracle as oracle
import pytest

from haven_marketing import calc
from haven_marketing.contracts import store

SEED = 20261213
CASES = 300


@pytest.fixture
def contracts(home):
    return store.load(None)


def ties(expected: dict) -> int:
    return sum(1 for value, kind in expected.values() if value is not None and oracle.is_tie(value, kind))


def given(cpm, ctr, cvr, aov, factor) -> dict:
    values = {"cpm": cpm, "ctr": ctr, "cvr": cvr, "aov": aov, "incrementality": factor}
    return {key: None if value is None else {"value": value, "source": "user_input"} for key, value in values.items()}


def test_allocate_equals_the_largest_remainder_method_done_in_fractions(contracts):
    draw = random.Random(SEED)
    carried = 0
    for _ in range(CASES):
        count = draw.randint(1, 6)
        weights = [draw.choice((1, 1, 1, 2, 3, 7)) for _ in range(count)]
        shares = [float(oracle.half_up(Fraction(weight, sum(weights)), "share")) for weight in weights]
        shares[-1] = float(oracle.half_up(1 - sum(map(oracle.read, shares[:-1])), "share"))
        total = draw.choice((100, 1000, 999.99, 1234567.89, 10, 0.05, 30000000, 1, 0.01, 77777.77, 999999999999.99))
        found = calc.run("mix.allocate", {"currency": "KRW", "total_budget": total, "channels": [
            {"channel": f"c{index}", "share": share} for index, share in enumerate(shares)]}, contracts)
        expected = oracle.allocate(total, shares)
        assert [oracle.read(row["budget"]) for row in found["rows"]] == expected["budgets"], (total, shares)
        assert [oracle.read(found[key]) for key in ("allocated", "unallocated", "share_total")] == [
            expected["allocated"], expected["unallocated"], expected["share_total"]]
        carried += sum(1 for budget, share in zip(expected["budgets"], shares) if budget != oracle.read(total) * oracle.read(share))
    assert carried >= 200  # 내림 뒤에 나머지를 나눠 받은(또는 잘린) 줄이 충분히 있었다


def test_forecast_equals_the_formulas_done_in_fractions(contracts):
    draw = random.Random(SEED)
    on_the_edge = 0
    for _ in range(CASES):
        rows = [(draw.choice((1, 2, 5, 10, 100, 1000, 0.5, 12.5, 0, 18000000, 0.01)),
                 draw.choice((1, 2, 3, 4, 5, 8, 9, 16, 25, 0.5, 1.25, 7, 11, 8000, 0.01)),
                 draw.choice((0.000855, 0.5, 0.25, 0.125, 0.001, 0.045, 0.0125, 1, 0.3, 0.006, 0)),
                 draw.choice((0.5, 0.25, 0.125, 0.02, 1, 0.375, 0.000001, 0.3)),
                 draw.choice((None, 1, 3, 0.25, 10, 9999.99, 50000, 0)),
                 draw.choice((None, 0.5, 0.125, 0.166667, 1, 0, 0.25))) for _ in range(draw.randint(1, 4))]
        payload = {"currency": "KRW", "channels": [
            {"channel": f"c{index}", "budget": row[0], "assumptions": given(*row[1:])} for index, row in enumerate(rows)]}
        expected = [oracle.forecast_row(*row) for row in rows]
        total = oracle.forecast_total(expected)
        if not oracle.fits(*expected, total):  # 수의 한계를 넘는 결과는 내지 않는다
            with pytest.raises(calc.CalcError, match="정확히 담을 수 없다"):
                calc.run("mix.forecast", payload, contracts)
            continue
        found = calc.run("mix.forecast", payload, contracts)
        for index, row in enumerate(expected):
            assert oracle.same(found["rows"][index], row) == [], rows[index]
            on_the_edge += ties(row)
        assert oracle.same(found["total"], total) == [], rows
        on_the_edge += ties({key: total[key] for key in ("cpa", "roas", "icpa", "iroas")})
    assert on_the_edge >= 100


def test_actuals_equal_the_sums_and_ratios_done_in_fractions(contracts):
    draw = random.Random(SEED)
    on_the_edge = 0
    for _ in range(CASES):
        rows = [{"channel": draw.choice(("meta", "google", "naver")), "spend": draw.choice((1, 0.5, 900, 0.01, 1234.56, 0, 3)),
                 "impressions": draw.choice((None, 8, 16, 1000, 3, 0, 400000, 64)), "clicks": draw.choice((None, 1, 8, 10, 0, 3, 16)),
                 "conversions": draw.choice((0, 1, 2, 8, 3, 0.5, 160)), "revenue": draw.choice((None, 1, 0.5, 5000, 0, 99.99))}
                for _ in range(draw.randint(1, 8))]
        found = calc.run("mix.actuals", {"currency": "KRW", "rows": rows}, contracts)
        names = list(dict.fromkeys(row["channel"] for row in rows))
        assert [row["channel"] for row in found["rows"]] == names
        for index, name in enumerate(names):
            expected = oracle.actuals([row for row in rows if row["channel"] == name])
            assert oracle.same(found["rows"][index], expected) == [], (name, rows)
            on_the_edge += ties(expected)
        assert oracle.same(found["total"], oracle.actuals(rows)) == [], rows
    assert on_the_edge >= 60


def test_two_group_point_estimates_equal_the_formulas_done_in_fractions(contracts):
    draw = random.Random(SEED)
    on_the_edge = 0
    for _ in range(CASES):
        n_t, n_c = (draw.choice((8, 14, 16, 64, 128, 640, 1000, 3200, 10000, 12345, 2000000)) for _ in range(2))
        test = {"users": n_t, "conversions": draw.randint(0, min(n_t, 40)), "spend": draw.choice((1, 3, 0.5, 600000, 0, 99.99)),
                "revenue": draw.choice((None, 100, 0.5, 12000000, 7))}
        control = {"users": n_c, "conversions": draw.randint(0, min(n_c, 40)), "revenue": draw.choice((None, 100, 0.25, 10000000))}
        expected = oracle.two_group(test, control)
        if not oracle.fits(expected):
            with pytest.raises(calc.CalcError, match="정확히 담을 수 없다"):
                calc.run("lift.two_group", {"test": test, "control": control}, contracts)
            continue
        found = calc.run("lift.two_group", {"test": test, "control": control}, contracts)
        assert oracle.same(found, expected) == [], (test, control)
        on_the_edge += ties(expected)
        # 검정 통계량과 구간은 무리수다: 배정밀도로 따로 계산한 값과 마지막 자리의 한 단위 안에서 같다.
        for key, (value, kind) in oracle.two_group_statistics(test, control).items():
            assert (found[key] is None) == (value is None), (key, test, control)
            if value is not None and abs(value) < 10**9:
                assert abs(found[key] - value) <= 1.01 * 10 ** -oracle.SCALES[kind] + abs(value) * 1e-12, (key, found[key], value)
    assert on_the_edge >= 60


def geo_rows(draw: random.Random) -> list[dict]:
    rows = []
    for group in ("test", "control"):
        for index in range(draw.randint(1, 6)):
            for period, month in (("pre", "10"), ("post", "11")):
                for day in range(1, draw.choice((1, 2, 3, 4, 8)) + 1):
                    rows.append({"date": f"2026-{month}-{day:02d}", "geo": f"{group}{index}", "group": group, "period": period,
                                 "conversions": draw.randint(0, 9) + (3 if (group, period) == ("test", "post") else 0),
                                 "spend": draw.choice((0, 1, 2.5, 1000, None)) if group == "test" else 0,
                                 "revenue": draw.choice((10, 12.5, 900, None, 0.01))})
    return rows


def test_geo_point_estimates_equal_the_formulas_done_in_fractions(contracts):
    draw = random.Random(SEED)
    on_the_edge = with_interval = 0
    for _ in range(CASES):
        rows = geo_rows(draw)
        found = calc.run("lift.geo_did", {"rows": rows}, contracts)
        expected = oracle.geo(rows)
        assert oracle.same(found, expected["exact"]) == [], rows
        on_the_edge += ties(expected["exact"])
        changes = expected["changes"]
        n_t, n_c = len(changes["test"]), len(changes["control"])
        squares = sum((value - sum(values) / len(values)) ** 2 for values in changes.values() for value in values)
        if min(n_t, n_c) < 4 or squares == 0:
            assert found["t"] is None and found["ci_low"] is None and found["p_value"] is None
            continue
        # t 통계량, p 값, 신뢰구간: 연분수로 구한 배정밀도 t 분포와 마지막 자리의 한 단위 안에서 같다.
        df = n_t + n_c - 2
        error = (float(squares) / df * (1 / n_t + 1 / n_c)) ** 0.5
        t, margin = float(expected["estimate"]) / error, oracle.t_quantile(0.975, df) * error
        wanted = {"t": (t, "stat"), "p_value": (oracle.t_two_sided_p(t, df), "p_value"),
                  "ci_low": (float(expected["estimate"]) - margin, "count"), "ci_high": (float(expected["estimate"]) + margin, "count")}
        for key, (value, kind) in wanted.items():
            assert abs(found[key] - value) <= 1.01 * 10 ** -oracle.SCALES[kind] + abs(value) * 1e-10, (key, found[key], value)
        assert found["df"] == df
        with_interval += 1
    assert on_the_edge >= 60 and with_interval >= 30


def test_design_equals_the_formula_with_exact_rates_and_an_independent_quantile(contracts):
    """정방향 설계: 효과와 기대율은 분수로, 표본은 따로 구한 z(십진 90자리)와 분수의 식으로 계산해 올림까지 같다."""
    draw = random.Random(SEED)
    on_the_edge = designed = 0
    for _ in range(CASES):
        base = draw.choice((0.01075, 0.01005, 0.25, 0.5, 0.1, 0.02, 0.000125, 0.3, 0.0625, 0.015, 0.999, 0.000001))
        effect = draw.choice((0.05, 0.15, 0.00001, 0.2, 0.5, 1, 0.000005, 0.01, 0.025, 3, 0.000125, 0.1))
        alpha, power = draw.choice(((0.05, 0.8), (0.01, 0.9), (0.1, 0.5), (0.05, 0.95), (0.2, 0.6), (0.001, 0.99)))
        daily = draw.choice((1, 10, 3, 2000, 999983))
        payload = {"baseline_rate": base, "mde_relative": effect, "daily_users": daily, "alpha": alpha, "power": power}
        expected = oracle.design(base, effect, daily, alpha, power)
        if expected["sample"] is None or not 2 <= expected["sample"] <= 10**12:
            with pytest.raises(calc.CalcError):
                calc.run("lift.design", payload, contracts)
            continue
        found = calc.run("lift.design", payload, contracts)
        rates = {"expected_rate": (expected["expected"], "rate"), "mde_absolute": (expected["difference"], "rate"),
                 "mde_relative": (oracle.read(effect), "rate"), "baseline_rate": (oracle.read(base), "rate")}
        assert oracle.same(found, rates) == [], payload
        assert (found["sample_per_group"], found["total_sample"], found["days"]) == (
            expected["sample"], 2 * expected["sample"], expected["days"]), payload
        on_the_edge += ties(rates)
        designed += 1
        # 역산: 그 표본으로 다시 풀면 검출할 수 있는 효과는 처음 준 효과보다 크지 않다(표본을 올림했으므로).
        back = calc.run("lift.design", {"baseline_rate": base, "sample_per_group": expected["sample"], "daily_users": daily,
                                        "alpha": alpha, "power": power}, contracts)
        assert oracle.read(back["mde_absolute"]) <= oracle.half_up(expected["difference"], "rate"), payload
    assert on_the_edge >= 20 and designed >= 150
