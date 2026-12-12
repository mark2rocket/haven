"""`lift.design`, `lift.two_group`, `lift.geo_did` 의 기준값(부록 L "통계 정의", 완료선 c1).

기준값은 손으로 계산한 것이다. 분위수와 꼬리 확률은 공표된 분포표의 값이고, 계산 과정을 각 테스트의 주석에 적는다.
구현이 낸 값을 옮겨 적지 않는다.
"""
from __future__ import annotations

import pytest

from haven_marketing import calc
from haven_marketing.calc import stats
from haven_marketing.contracts import store


@pytest.fixture
def contracts(home):
    return store.load(None)


def kinds(output: dict) -> list[str]:
    return [item["kind"] for item in output["warnings"]]


# ---- 분포 함수: 공표된 표와 대조 ----


def test_normal_quantiles_and_tails_equal_the_published_table():
    table = {0.8: 0.841621, 0.9: 1.281552, 0.95: 1.644854, 0.975: 1.959964, 0.995: 2.575829}
    assert {p: float(round(stats.z_quantile(p), 6)) for p in table} == table
    # 양측 꼬리 2(1 − Φ(z)): Φ(1) = 0.841345, Φ(2) = 0.977250, Φ(3) = 0.998650
    assert [float(round(stats.normal_two_sided_p(z), 6)) for z in (0, 1, 2, -2, 3)] == [1, 0.317311, 0.0455, 0.0455, 0.0027]


def test_t_quantiles_equal_the_published_table():
    """스튜던트 t 분포의 양측 5% 임계값 t(0.975, df) — 통계 교과서 부록의 표."""
    table = {1: 12.7062, 2: 4.3027, 3: 3.1824, 4: 2.7764, 5: 2.5706, 6: 2.4469, 7: 2.3646, 8: 2.3060, 9: 2.2622, 10: 2.2281,
             12: 2.1788, 15: 2.1314, 20: 2.0860, 30: 2.0423, 60: 2.0003, 120: 1.9799}
    assert {df: float(round(stats.t_quantile(0.975, df), 4)) for df in table} == table
    assert {df: float(round(stats.t_quantile(0.995, df), 4)) for df in (5, 10, 20)} == {5: 4.0321, 10: 3.1693, 20: 2.8453}  # 양측 1%
    # 임계값에서의 양측 p 값은 그 유의수준이다. 자유도가 크면 정규 분포에 가까워진다.
    assert float(round(stats.t_two_sided_p(2.2281, 10), 4)) == 0.05 and float(round(stats.t_two_sided_p(12.7062, 1), 4)) == 0.05
    assert float(round(stats.t_two_sided_p(1.959964, 100000), 4)) == 0.05 and stats.t_two_sided_p(0, 7) == 1


# ---- lift.design ----


def test_design_gives_the_sample_and_duration_for_a_relative_effect(contracts):
    # p₁ = 0.10, 상대 효과 20% → p₂ = 0.12.
    # k = (z₀.₉₇₅ + z₀.₈)² = (1.959964 + 0.841621)² = 2.801585² = 7.848879
    # p₁(1−p₁) + p₂(1−p₂) = 0.09 + 0.1056 = 0.1956,  (p₂−p₁)² = 0.0004
    # n = 7.848879 × 0.1956 ÷ 0.0004 = 3,838.10 → 올림 3,839 (집단당). 전체 7,678.
    # 일평균 대상 1,000명: 7,678 ÷ 1,000 = 7.678 → 올림 8일.
    out = calc.run("lift.design", {"baseline_rate": 0.1, "mde_relative": 0.2, "daily_users": 1000}, contracts)
    assert out == {"baseline_rate": 0.1, "expected_rate": 0.12, "mde_absolute": 0.02, "mde_relative": 0.2, "sample_per_group": 3839,
                   "total_sample": 7678, "days": 8, "alpha": 0.05, "power": 0.8, "warnings": []}


def test_design_solves_the_same_formula_backwards_for_a_given_sample(contracts):
    # n = 3,839, p₁ = 0.10 에서 검출할 수 있는 최소 차이 d: (n + k) d² − k(1 − 2p₁) d − 2k p₁(1 − p₁) = 0
    #   a = 3,839 + 7.848879 = 3,846.848879,  b = 7.848879 × 0.8 = 6.279103,  c = 2 × 7.848879 × 0.09 = 1.412798
    #   판별식 = 6.279103² + 4 × 3,846.848879 × 1.412798 = 39.4271 + 21,739.2836 = 21,778.7107,  제곱근 147.576119
    #   d = (6.279103 + 147.576119) ÷ (2 × 3,846.848879) = 153.855222 ÷ 7,693.697757 = 0.0199976 → 0.019998
    #   (3,838.10 을 3,839 로 올렸으므로 0.02 보다 조금 작다.) 상대 효과 0.0199976 ÷ 0.1 = 0.199976, p₂ = 0.119998
    out = calc.run("lift.design", {"baseline_rate": 0.1, "sample_per_group": 3839, "daily_users": 1000}, contracts)
    assert out == {"baseline_rate": 0.1, "expected_rate": 0.119998, "mde_absolute": 0.019998, "mde_relative": 0.199976,
                   "sample_per_group": 3839, "total_sample": 7678, "days": 8, "alpha": 0.05, "power": 0.8, "warnings": []}


def test_design_warns_when_the_expected_conversions_are_too_few(contracts):
    # p₁ = 0.01, 상대 효과 50% → p₂ = 0.015. n = 7.848879 × (0.0099 + 0.014775) ÷ 0.000025 = 7.848879 × 987 = 7,746.84 → 7,747
    # 대조 집단의 예상 전환 7,747 × 0.01 = 77.47건 < 100건 → 표본 부족 경고. 일평균 500명: 15,494 ÷ 500 = 30.99 → 31일.
    out = calc.run("lift.design", {"baseline_rate": 0.01, "mde_relative": 0.5, "daily_users": 500}, contracts)
    assert (out["sample_per_group"], out["days"], kinds(out)) == (7747, 31, ["small_sample"])
    assert out["warnings"][0]["value"] == 77.47


@pytest.mark.parametrize("payload, message", [
    ({"baseline_rate": 0.1, "daily_users": 1000}, "하나만 준다"),
    ({"baseline_rate": 0.1, "mde_relative": 0.2, "sample_per_group": 100, "daily_users": 1000}, "하나만 준다"),
    ({"baseline_rate": 0.6, "mde_relative": 0.7, "daily_users": 1000}, "기대 전환율이 1 이상"),
    ({"baseline_rate": 0, "mde_relative": 0.2, "daily_users": 1000}, "baseline_rate"),
    ({"baseline_rate": 0.1, "mde_relative": 0, "daily_users": 1000}, "mde_relative"),
    ({"baseline_rate": 0.1, "mde_relative": 0.2, "daily_users": 0}, "daily_users"),
    ({"baseline_rate": 0.1, "mde_relative": 0.2, "daily_users": 1000, "alpha": 1}, "alpha"),
    # 전환율 0.000001 에서 상대 효과 0.000001: 차이가 10⁻¹² 이라 표본이 10¹⁹ 쯤이다(입력이 받는 표본의 상한 10¹² 을 넘는다).
    ({"baseline_rate": 0.000001, "mde_relative": 0.000001, "daily_users": 1000}, "10\\^12 을 넘는 설계"),
    # 역산: 표본 2명으로 검출할 수 있는 차이를 기준 전환율 0.8 에 더하면 1 을 넘는다(전환율이 될 수 없다).
    ({"baseline_rate": 0.8, "sample_per_group": 2, "daily_users": 20}, "기대 전환율이 1 이상"),
    # z(1 − 0.5/2) + z(0.25) = 0.6745 − 0.6745 = 0: 표본이 0명인 설계가 된다.
    ({"baseline_rate": 0.1, "mde_relative": 0.2, "daily_users": 100, "alpha": 0.5, "power": 0.25}, "alpha 와 power"),
    ({"baseline_rate": 0.1, "sample_per_group": 500, "daily_users": 100, "alpha": 0.5, "power": 0.25}, "alpha 와 power"),
    # z(1 − 0.9/2) + z(0.5) = 0.1257: n = 0.0158 × (0.09 + 0.25) ÷ 0.16 = 0.03… → 1명. 집단당 2명이 안 되는 설계다.
    ({"baseline_rate": 0.1, "mde_relative": 4, "daily_users": 100, "alpha": 0.9, "power": 0.5}, "집단당 표본이 2 미만"),
])
def test_design_refuses_inputs_it_cannot_compute(contracts, payload, message):
    with pytest.raises(calc.CalcError, match=message):
        calc.run("lift.design", payload, contracts)


# ---- lift.two_group ----


def test_two_group_point_estimates_are_exact_at_the_rounding_boundary(contracts):
    """부록 L 의 반올림 예(0.125 → 0.13)가 나눗셈 결과에서도 지켜진다: 점추정은 정확한 분수로 계산한다."""
    out = calc.run("lift.two_group", {"test": {"users": 14, "conversions": 9, "revenue": 9, "spend": 1},
                                      "control": {"users": 14, "conversions": 1, "revenue": 1}}, contracts)
    # 증분 전환 = (9/14 − 1/14) × 14 = 8 (정확히). iCPA = 1 ÷ 8 = 0.125 → 0.13. 배정밀도로는 8/14×14 가 7.999… 가 되어 0.12 가 된다.
    # 증분 매출 = (9/14 − 1/14) × 14 = 8, iROAS = 8 ÷ 1 = 8. 증분 계수 = 8 ÷ 9 = 0.888888… → 0.888889
    # 전환율 9/14 = 0.642857142… → 0.642857, 1/14 = 0.071428571… → 0.071429, 차이 8/14 = 0.571428571… → 0.571429
    # Lift = (8/14) ÷ (1/14) = 8
    assert (out["incremental_conversions"], out["icpa"], out["incremental_revenue"], out["iroas"]) == (8, 0.13, 8, 8)
    assert (out["rate_test"], out["rate_control"], out["rate_diff"], out["lift"]) == (0.642857, 0.071429, 0.571429, 8)
    assert out["incrementality_factor"] == 0.888889
    # 지출 3, 증분 전환 8: 3 ÷ 8 = 0.375 → 0.38 (절반은 올린다)
    again = calc.run("lift.two_group", {"test": {"users": 14, "conversions": 9, "spend": 3}, "control": {"users": 14, "conversions": 1}}, contracts)
    assert again["icpa"] == 0.38


def test_two_group_matches_the_hand_computed_analysis(contracts):
    out = calc.run("lift.two_group", {"test": {"users": 10000, "conversions": 1200, "revenue": 60000000, "spend": 2000000},
                                      "control": {"users": 10000, "conversions": 1000, "revenue": 48000000}}, contracts)
    # 전환율 p_t = 0.12, p_c = 0.10, 차이 0.02.
    # 검정(합동 분산): p̄ = 2,200 ÷ 20,000 = 0.11, SE = √(0.11 × 0.89 × 0.0002) = √0.00001958 = 0.00442493
    #   z = 0.02 ÷ 0.00442493 = 4.5198. 양측 p = 2(1 − Φ(4.52)) ≈ 6.2 × 10⁻⁶ → 0.000006 (표: 1 − Φ(4.5) = 3.40 × 10⁻⁶)
    # 차이의 95% 신뢰구간(비합동 Wald): SE = √(0.12 × 0.88 ÷ 10,000 + 0.10 × 0.90 ÷ 10,000) = √0.00001956 = 0.00442267
    #   0.02 ± 1.959964 × 0.00442267 = 0.02 ± 0.00866827 → [0.011332, 0.028668]
    # Lift = 0.02 ÷ 0.10 = 0.2. 델타 방법: Var = 0.00001056 ÷ 0.01 + 0.0144 × 0.000009 ÷ 0.0001 = 0.001056 + 0.001296 = 0.002352
    #   SE = 0.0484974, 0.2 ± 1.959964 × 0.0484974 = 0.2 ± 0.0950532 → [0.104947, 0.295053]
    # 증분 전환 = 0.02 × 10,000 = 200, 구간 [113.32, 286.68]. iCPA = 2,000,000 ÷ 200 = 10,000
    # 증분 매출 = (6,000 − 4,800) × 10,000 = 12,000,000, iROAS = 12 ÷ 2 = 6. 증분 계수 = 0.02 ÷ 0.12 = 0.166667
    assert out == {
        "rate_test": 0.12, "rate_control": 0.1, "rate_diff": 0.02, "rate_diff_low": 0.011332, "rate_diff_high": 0.028668,
        "z": 4.5198, "p_value": 0.000006, "significant": True, "lift": 0.2, "lift_low": 0.104947, "lift_high": 0.295053,
        "incremental_conversions": 200, "incremental_conversions_low": 113.32, "incremental_conversions_high": 286.68,
        "icpa": 10000, "incremental_revenue": 12000000, "iroas": 6, "incrementality_factor": 0.166667, "alpha": 0.05, "warnings": []}


def test_two_group_p_value_equals_the_table_at_a_round_z(contracts):
    out = calc.run("lift.two_group", {"test": {"users": 5000, "conversions": 2575, "spend": 1500000},
                                      "control": {"users": 5000, "conversions": 2425}}, contracts)
    # p_t = 0.515, p_c = 0.485, 차이 0.03. p̄ = 0.5, SE = √(0.25 × 0.0004) = 0.01 → z = 3 정확히.
    # 양측 p = 2(1 − Φ(3)) = 2 × 0.00135 = 0.0027 (표: Φ(3) = 0.998650)
    # Wald: SE = √(2 × 0.515 × 0.485 ÷ 5,000) = √0.00009991 = 0.00999550, 0.03 ± 0.01959082 → [0.010409, 0.049591]
    # Lift = 0.03 ÷ 0.485 = 0.061856. Var = (0.249775 ÷ 5,000) ÷ 0.485² + 0.515² × (0.249775 ÷ 5,000) ÷ 0.485⁴ = 0.000451828
    #   SE = 0.0212562, 0.061856 ± 0.0416615 → [0.020194, 0.103517]
    # 증분 전환 = 0.03 × 5,000 = 150, 구간 [52.05, 247.95]. iCPA = 1,500,000 ÷ 150 = 10,000. 증분 계수 = 0.03 ÷ 0.515 = 0.058252
    assert out == {
        "rate_test": 0.515, "rate_control": 0.485, "rate_diff": 0.03, "rate_diff_low": 0.010409, "rate_diff_high": 0.049591,
        "z": 3, "p_value": 0.0027, "significant": True, "lift": 0.061856, "lift_low": 0.020194, "lift_high": 0.103517,
        "incremental_conversions": 150, "incremental_conversions_low": 52.05, "incremental_conversions_high": 247.95,
        "icpa": 10000, "incremental_revenue": None, "iroas": None, "incrementality_factor": 0.058252, "alpha": 0.05, "warnings": []}


def test_two_group_warns_about_small_samples_short_periods_and_missing_lift(contracts):
    # 전환 60건·50건: 집단당 100건 미만. 관측 10일 < 설계 14일. p 값이 0.05 이상이다.
    weak = calc.run("lift.two_group", {"test": {"users": 1000, "conversions": 60, "spend": 500000},
                                       "control": {"users": 1000, "conversions": 50}, "design_days": 14, "observed_days": 10}, contracts)
    assert kinds(weak) == ["not_significant", "small_sample", "short_period"] and weak["significant"] is False
    assert weak["warnings"][1]["value"] == 50 and weak["incrementality_factor"] == 0.166667  # (0.06 − 0.05) ÷ 0.06

    # 실험 집단이 더 낮다: 증분 전환 (0.10 − 0.12) × 10,000 = −200. iCPA 는 값이 없고 증분 계수는 0 이다.
    negative = calc.run("lift.two_group", {"test": {"users": 10000, "conversions": 1000, "spend": 2000000},
                                           "control": {"users": 10000, "conversions": 1200}}, contracts)
    assert (negative["incremental_conversions"], negative["icpa"], negative["incrementality_factor"], negative["lift"]) == (
        -200, None, 0, -0.166667)
    assert kinds(negative) == ["no_lift"] and negative["significant"] is True


def test_two_group_leaves_undefined_values_empty(contracts):
    # 대조 집단의 전환이 0: Lift 는 0 으로 나누는 값이라 없다. 차이와 증분 전환은 계산된다.
    no_control = calc.run("lift.two_group", {"test": {"users": 1000, "conversions": 200, "spend": 0, "revenue": 1000},
                                             "control": {"users": 1000, "conversions": 0, "revenue": 0}}, contracts)
    assert (no_control["lift"], no_control["lift_low"], no_control["lift_high"]) == (None, None, None)
    assert (no_control["incremental_conversions"], no_control["incrementality_factor"], no_control["iroas"]) == (200, 1, None)
    assert kinds(no_control) == ["undefined_ratio", "small_sample", "undefined_ratio"]
    # 두 집단 모두 전환이 0: 분산이 0 이라 검정할 수 없다.
    nothing = calc.run("lift.two_group", {"test": {"users": 1000, "conversions": 0, "spend": 1000},
                                          "control": {"users": 1000, "conversions": 0}}, contracts)
    assert (nothing["z"], nothing["p_value"], nothing["significant"], nothing["incrementality_factor"]) == (None, None, None, 0)
    assert kinds(nothing) == ["no_variance", "undefined_ratio", "small_sample", "no_lift"]
    with pytest.raises(calc.CalcError, match="전환이 대상 수보다 많다"):
        calc.run("lift.two_group", {"test": {"users": 10, "conversions": 11, "spend": 0}, "control": {"users": 10, "conversions": 1}},
                 contracts)
    with pytest.raises(calc.CalcError, match="users"):
        calc.run("lift.two_group", {"test": {"users": 0, "conversions": 0, "spend": 0}, "control": {"users": 10, "conversions": 1}},
                 contracts)


# ---- lift.geo_did ----

PRE, POST = ("2026-01-01", "2026-01-02"), ("2026-01-03", "2026-01-04")
# 지역 → (집단, 사전 이틀의 전환, 사후 이틀의 전환). 일평균은 괄호 안의 값이다.
GEOS = {
    "seoul": ("test", (98, 102), (128, 132)),      # 100 → 130: +30
    "busan": ("test", (118, 122), (149, 151)),     # 120 → 150: +30
    "daegu": ("test", (79, 81), (97, 103)),        # 80 → 100: +20
    "incheon": ("test", (100, 100), (135, 145)),   # 100 → 140: +40
    "gwangju": ("control", (99, 101), (108, 112)),   # 100 → 110: +10
    "daejeon": ("control", (88, 92), (94, 96)),      # 90 → 95: +5
    "ulsan": ("control", (110, 110), (118, 122)),    # 110 → 120: +10
    "sejong": ("control", (97, 103), (113, 117)),    # 100 → 115: +15
}


def geo_rows(geos: dict = GEOS, *, spend: int | None = None) -> list[dict]:
    rows = []
    for geo, (group, before, after) in geos.items():
        for period, days, values in (("pre", PRE, before), ("post", POST, after)):
            for day, conversions in zip(days, values):
                rows.append({"date": day, "geo": geo, "group": group, "period": period, "conversions": conversions,
                             "spend": spend if group == "test" and period == "post" else None})
    return rows


def test_geo_did_matches_the_hand_computed_estimate_and_interval(contracts):
    out = calc.run("lift.geo_did", {"rows": geo_rows(spend=100000)}, contracts)
    # 변화량: 실험 +30, +30, +20, +40 (평균 30) / 대조 +10, +5, +10, +15 (평균 10). 추정치 = 30 − 10 = 20 (지역·일당 전환)
    # 합동 분산: 편차 제곱합 실험 0 + 0 + 100 + 100 = 200, 대조 0 + 25 + 0 + 25 = 50 → s² = 250 ÷ (4 + 4 − 2) = 41.6667
    #   SE = √(41.6667 × (1/4 + 1/4)) = √20.8333 = 4.564355,  t = 20 ÷ 4.564355 = 4.3818, 자유도 6
    #   t(0.975, 6) = 2.446912 (표 2.4469) → 20 ± 2.446912 × 4.564355 = 20 ± 11.168574 → [8.83, 31.17]
    # p 값(자유도 6 의 닫힌 식): sin θ = √(t² ÷ (6 + t²)) = √(19.2 ÷ 25.2) = 0.872872, cos²θ = 6 ÷ 25.2 = 0.238095
    #   1 − p = sin θ × (1 + ½cos²θ + ⅜cos⁴θ) = 0.872872 × (1 + 0.119048 + 0.021259) = 0.995341 → p = 0.004659
    # 증분 전환 = 20 × (실험 4개 지역 × 사후 2일 = 8) = 160, 구간 [8.831426 × 8, 31.168574 × 8] = [70.65, 249.35]
    # iCPA = 800,000 ÷ 160 = 5,000. 실험 지역의 사후 전환 = (130 + 150 + 100 + 140) × 2 = 1,040 → 증분 계수 160 ÷ 1,040 = 0.153846
    assert out == {
        "estimate": 20, "ci_low": 8.83, "ci_high": 31.17, "t": 4.3818, "df": 6, "p_value": 0.004659, "significant": True,
        "test_change": 30, "control_change": 10, "geos": {"test": 4, "control": 4}, "days": {"pre": 2, "post": 2},
        "incremental_conversions": 160, "incremental_conversions_low": 70.65, "incremental_conversions_high": 249.35,
        "icpa": 5000, "incremental_revenue": None, "iroas": None, "incrementality_factor": 0.153846, "alpha": 0.05, "warnings": []}


def test_geo_did_point_estimates_are_exact_at_the_rounding_boundary(contracts):
    """지역 하나씩, 사후 3일. 일평균의 차이가 무한소수여도 증분 전환은 정확한 분수로 구한다."""
    rows = [{"date": f"2026-10-0{day}", "geo": geo, "group": group, "period": "pre", "conversions": before, "spend": None, "revenue": None}
            for geo, group, before in (("a", "test", 0), ("b", "control", 0)) for day in (1, 2, 3)]
    rows += [{"date": f"2026-10-1{day}", "geo": "a", "group": "test", "period": "post", "conversions": count, "spend": 1, "revenue": None}
             for day, count in ((1, 3), (2, 3), (3, 2))]
    rows += [{"date": f"2026-10-1{day}", "geo": "b", "group": "control", "period": "post", "conversions": 0, "spend": None, "revenue": None}
             for day in (1, 2, 3)]
    out = calc.run("lift.geo_did", {"rows": rows}, contracts)
    # 실험 지역의 일평균 변화 = 8/3 − 0 = 2.666… → 2.67, 대조 0. 추정치 8/3. 증분 전환 = 8/3 × (지역 1 × 3일) = 8 (정확히).
    # 지출 3: iCPA = 3 ÷ 8 = 0.375 → 0.38. 증분 계수 = 8 ÷ 사후 실험 전환 8 = 1.
    assert (out["estimate"], out["test_change"], out["incremental_conversions"], out["icpa"], out["incrementality_factor"]) == (
        2.67, 2.67, 8, 0.38, 1)


def test_geo_did_gives_only_the_estimate_with_fewer_than_four_geos_per_group(contracts):
    """부록 L: 집단당 지역이 4개 미만이면 추정치만 내고 "신뢰구간 산출 불가"를 표시한다."""
    three = {geo: spec for geo, spec in GEOS.items() if geo != "incheon"}
    out = calc.run("lift.geo_did", {"rows": geo_rows(three)}, contracts)
    # 실험 +30, +30, +20 → 평균 26.6667. 추정치 26.6667 − 10 = 16.67. 증분 전환 16.6667 × (3 × 2) = 100.
    # 실험 지역의 사후 전환 = (130 + 150 + 100) × 2 = 760 → 증분 계수 100 ÷ 760 = 0.131579
    assert (out["estimate"], out["test_change"], out["geos"]) == (16.67, 26.67, {"test": 3, "control": 4})
    assert (out["ci_low"], out["ci_high"], out["t"], out["df"], out["p_value"], out["significant"]) == (None,) * 6
    assert (out["incremental_conversions"], out["incremental_conversions_low"], out["incrementality_factor"]) == (100, None, 0.131579)
    assert kinds(out) == ["ci_unavailable"] and "신뢰구간 산출 불가" in out["warnings"][0]["message"]
    assert out["icpa"] is None  # 지출이 빈 줄이 있다


def test_geo_did_warns_about_uneven_periods_small_samples_and_missing_lift(contracts):
    rows = [row for row in geo_rows() if not (row["geo"] == "seoul" and row["date"] == PRE[0])]  # 서울의 사전 기간이 하루뿐
    assert "period_mismatch" in kinds(calc.run("lift.geo_did", {"rows": rows}, contracts))

    small = {geo: (group, tuple(v // 10 for v in before), tuple(v // 10 for v in after)) for geo, (group, before, after) in GEOS.items()}
    assert "small_sample" in kinds(calc.run("lift.geo_did", {"rows": geo_rows(small)}, contracts))

    swapped = {geo: ("control" if group == "test" else "test", before, after) for geo, (group, before, after) in GEOS.items()}
    reverse = calc.run("lift.geo_did", {"rows": geo_rows(swapped)}, contracts)  # 추정치 −20: 증분이 없다
    assert (reverse["estimate"], reverse["incrementality_factor"], reverse["icpa"]) == (-20, 0, None) and "no_lift" in kinds(reverse)

    flat = {geo: (group, (100, 100), (110, 110) if group == "control" else (130, 130)) for geo, (group, _, _) in GEOS.items()}
    same = calc.run("lift.geo_did", {"rows": geo_rows(flat)}, contracts)  # 지역별 변화량이 집단 안에서 전부 같다
    assert (same["estimate"], same["t"], same["ci_low"]) == (20, None, None) and "no_variance" in kinds(same)


def test_geo_did_refuses_rows_whose_structure_is_wrong(contracts):
    rows = geo_rows()

    def refused(changed: list[dict]) -> str:
        with pytest.raises(calc.CalcError) as error:
            calc.run("lift.geo_did", {"rows": changed}, contracts)
        return "; ".join(error.value.problems)

    assert "두 집단에 속한다" in refused([{**rows[0], "group": "control"}, *rows[1:]])
    assert "두 번 있다" in refused([*rows, rows[0]])
    assert "사전 또는 사후 기간의 줄이 없다" in refused([row for row in rows if not (row["geo"] == "seoul" and row["period"] == "post")])
    assert "사전 기간이 사후 기간보다 뒤" in refused([{**row, "period": {"pre": "post", "post": "pre"}[row["period"]]} for row in rows])
    assert "control 집단의 지역이 없다" in refused([row for row in rows if row["group"] == "test"])
    assert "날짜가 아니다" in refused([{**rows[0], "date": "2026-02-30"}, *rows[1:]])
    assert "date" in refused([{**rows[0], "date": "01/02/2026"}, *rows[1:]])
    assert "conversions" in refused([{**rows[0], "conversions": -1}, *rows[1:]])
