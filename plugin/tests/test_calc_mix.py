"""`mix.allocate`, `mix.forecast`, `mix.actuals` 의 기준값(부록 L "미디어믹스 정의", 완료선 c1).

기준값은 손으로 계산한 것이다. 계산 과정을 각 테스트의 주석에 적는다. 구현이 낸 값을 옮겨 적지 않는다.
"""
from __future__ import annotations

import pytest
from appendix import section, table_rows, values

from haven_marketing import calc
from haven_marketing.calc import mix, numbers
from haven_marketing.contracts import store


@pytest.fixture
def contracts(home):
    return store.load(None)


def kinds(output: dict) -> list[tuple[str, str]]:
    return [(item["field"], item["kind"]) for item in output["warnings"]]


# ---- 부록 L 과 코드 ----

RULES = section("## L. 계산기 카탈로그").split("**수의 규칙**")[1].split("**미디어믹스 정의**")[0]


def test_the_scale_of_each_kind_is_the_appendix_table():
    scales = table_rows(RULES.split("| 경고 |")[0])
    assert {kind.strip("`"): int(scale) for kind, scale, _ in scales} == numbers.SCALES


def test_the_warning_kinds_and_what_blocks_saving_are_the_appendix_table():
    rows = table_rows("| 경고 |" + RULES.split("| 경고 |")[1])
    documented = {kind: {"막음": True, "남김": False}[blocks] for kinds_, _, _, blocks in rows for kind in values(kinds_)}
    assert documented == mix.WARNING_KINDS
    with pytest.raises(KeyError, match="경고 표에 없는 경고"):
        mix.warning("/x", "made_up", "표에 없는 경고")


# ---- 수의 규칙 ----


def test_rounding_is_half_up_at_the_scale_of_each_kind():
    # 0.125 → 소수 2자리: 버리는 자리가 정확히 5 이므로 올린다(0.13). 은행원 반올림이면 0.12 다.
    assert numbers.rounded(numbers.dec(0.125), "money") == 0.13 and numbers.rounded(numbers.dec(-0.125), "money") == -0.13
    assert numbers.rounded(numbers.dec(2.5), "count") == 2.5 and numbers.rounded(numbers.dec(0.00005), "share") == 0.0001
    assert numbers.rounded(numbers.dec(0.0000005), "rate") == 0.000001 and numbers.rounded(numbers.dec(0.00000049), "rate") == 0.0
    assert str(numbers.rounded(numbers.dec(-0.0001), "money")) == "0.0"  # 음의 0 을 내지 않는다
    assert numbers.SCALES == {"money": 2, "count": 2, "share": 4, "multiple": 4, "stat": 4, "rate": 6, "p_value": 6}


def test_a_value_json_cannot_hold_exactly_is_refused_not_stored_approximately(contracts):
    """JSON 수(배정밀도)가 정한 자릿수까지 정확히 담지 못하는 크기는 계산하지 않는다(부록 L). 근사값을 저장하지 않는다."""
    assert numbers.rounded(numbers.dec(999999999999.99), "money") == 999999999999.99  # 입력 상한 안의 금액은 정확히 담긴다
    # 한계는 반올림한 뒤의 |값 × 10^자릿수| < 10^15 다: 금액(소수 2자리)은 9,999,999,999,999.99 까지, 비율(6자리)은 999,999,999.999999 까지.
    assert numbers.rounded(numbers.dec("9999999999999.99"), "money") == 9999999999999.99
    assert numbers.rounded(numbers.dec("9999999999999.994"), "money") == 9999999999999.99
    for value, kind in (("10000000000000", "money"), ("9999999999999.995", "money"), ("-10000000000000", "money"), ("1000000000", "rate")):
        with pytest.raises(numbers.OutOfRange):
            numbers.rounded(numbers.dec(value), kind)
    # 60,599,999,999,998,990 은 가장 짧은 십진 표기로는 되돌아오지만 배정밀도의 값은 …998,992 다(정수로 읽으면 2 가 틀린다). 내지 않는다.
    assert int(float("60599999999998990")) == 60599999999998992
    with pytest.raises(numbers.OutOfRange):
        numbers.rounded(numbers.dec("60599999999998990"), "money")
    with pytest.raises(numbers.OutOfRange):
        numbers.rounded(numbers.dec("19999999999999666666.67"), "money")
    with pytest.raises(numbers.OutOfRange):
        numbers.rounded(numbers.dec(10) ** 40, "money")
    # 예산 599,999,999,999.99, CPM 0.03, CTR = CVR = 1, 객단가 1,000: 매출 = 599,999,999,999.99 ÷ 0.03 × 1000 × 1000
    #   = 19,999,999,999,999,666,666.67 (유효숫자 22자리). 배정밀도에 담으면 1.999999999999967e+19 로 뭉개진다.
    huge = {"currency": "KRW", "channels": [{"channel": "meta", "budget": 599999999999.99,
                                             "assumptions": assumed(0.03, 1, 1, 1000)}]}
    with pytest.raises(calc.CalcError, match="정확히 담을 수 없다"):
        calc.run("mix.forecast", huge, contracts)
    # 예산과 객단가가 각 10¹², CPM 0.01: 매출 = 10¹² ÷ 0.01 × 1000 × 10¹² = 10²⁹. 십진 연산의 유효숫자도 넘는다.
    overflow = {"currency": "KRW", "channels": [{"channel": "meta", "budget": 10**12, "assumptions": assumed(0.01, 1, 1, 10**12)}]}
    with pytest.raises(calc.CalcError, match="정확히 담을 수 없다"):
        calc.run("mix.forecast", overflow, contracts)


def test_text_for_people_is_the_decimal_value_of_the_field():
    """view.md 의 수(부록 L "서술"): 필드의 십진값 그대로, 천 단위 쉼표만. 지수 표기나 이진 근사가 보이지 않는다."""
    shown = {2640: "2,640", 1200.0: "1,200", 11363.64: "11,363.64", 0.0125: "0.0125", 0.000001: "0.000001", 0: "0",
             9999999999999.99: "9,999,999,999,999.99", 8999999999999.1: "8,999,999,999,999.1", -1500.5: "-1,500.5"}
    assert {value: numbers.shown(value) for value in shown} == shown


def test_comparison_has_no_tolerance():
    assert numbers.same({"a": [1, 2.0, None]}, {"a": [1.0, 2, None]})
    assert not numbers.same(0.1 + 0.2, 0.3) and not numbers.same(1, True) and not numbers.same({"a": 1}, {"a": 1, "b": None})
    assert numbers.differences({"rows": [{"x": 1.0, "y": 2}], "t": None}, {"rows": [{"x": 1.01, "y": 2}], "t": 3}) == [
        ("/rows/0/x", 1.0, 1.01), ("/t", None, 3)]


def test_an_input_past_its_scale_is_refused_not_rounded(contracts):
    channels = [{"channel": "meta", "share": 0.33333}, {"channel": "google", "share": 0.66667}]
    with pytest.raises(calc.CalcError, match="소수 4자리를 넘는다"):
        calc.run("mix.allocate", {"currency": "KRW", "total_budget": 1000, "channels": channels}, contracts)
    with pytest.raises(calc.CalcError, match="소수 2자리를 넘는다"):
        calc.run("mix.allocate", {"currency": "KRW", "total_budget": 1000.005, "channels": [{"channel": "meta", "share": 1}]}, contracts)


# ---- mix.allocate ----


def test_allocate_splits_the_budget_by_share(contracts):
    # 30,000,000 × 0.5 = 15,000,000 / × 0.3 = 9,000,000 / × 0.2 = 6,000,000. 합 30,000,000, 남는 금액 0.
    out = calc.run("mix.allocate", {"currency": "KRW", "total_budget": 30000000, "channels": [
        {"channel": "meta", "share": 0.5}, {"channel": "google", "share": 0.3}, {"channel": "naver", "share": 0.2}]}, contracts)
    assert out == {
        "currency": "KRW", "total_budget": 30000000, "share_total": 1, "allocated": 30000000, "unallocated": 0, "warnings": [],
        "rows": [{"channel": "meta", "share": 0.5, "budget": 15000000}, {"channel": "google", "share": 0.3, "budget": 9000000},
                 {"channel": "naver", "share": 0.2, "budget": 6000000}]}


def test_allocate_gives_the_rounding_remainder_to_the_largest_remainders(contracts):
    # 100.01 × 0.3333 = 33.333333 → 내림 33.33 (나머지 0.003333)
    # 100.01 × 0.3333 = 33.333333 → 내림 33.33 (나머지 0.003333)
    # 100.01 × 0.3334 = 33.343334 → 내림 33.34 (나머지 0.003334)
    # 내림의 합 100.00, 목표 100.01 → 0.01 하나를 나머지가 가장 큰 셋째 채널에: 33.35. 합 100.01.
    out = calc.run("mix.allocate", {"currency": "USD", "total_budget": 100.01, "channels": [
        {"channel": "a", "share": 0.3333}, {"channel": "b", "share": 0.3333}, {"channel": "c", "share": 0.3334}]}, contracts)
    assert [row["budget"] for row in out["rows"]] == [33.33, 33.33, 33.35]
    assert (out["allocated"], out["unallocated"], out["warnings"]) == (100.01, 0, [])

    # 0.02 × 0.25 = 0.005 가 넷: 내림은 전부 0.00, 나머지도 전부 0.005 로 같다. 목표 0.02 → 0.01 둘을 입력 순서대로 앞의 둘에.
    tie = calc.run("mix.allocate", {"currency": "USD", "total_budget": 0.02, "channels": [
        {"channel": name, "share": 0.25} for name in "abcd"]}, contracts)
    assert [row["budget"] for row in tie["rows"]] == [0.01, 0.01, 0, 0] and tie["allocated"] == 0.02


def test_allocate_warns_when_shares_do_not_sum_to_one_or_break_their_bounds(contracts):
    # 비중 합 0.8: 1000 × 0.5 = 500, 1000 × 0.3 = 300. 배분 800, 남는 금액 200.
    short = calc.run("mix.allocate", {"currency": "KRW", "total_budget": 1000, "channels": [
        {"channel": "meta", "share": 0.5}, {"channel": "google", "share": 0.3}]}, contracts)
    assert (short["share_total"], short["allocated"], short["unallocated"]) == (0.8, 800, 200)
    assert kinds(short) == [("/channels", "share_sum_mismatch")] and short["warnings"][0]["value"] == 0.8
    # 비중 합 1.2: 700 + 500 = 1200. 남는 금액 −200.
    over = calc.run("mix.allocate", {"currency": "KRW", "total_budget": 1000, "channels": [
        {"channel": "meta", "share": 0.7}, {"channel": "google", "share": 0.5}]}, contracts)
    assert (over["share_total"], over["allocated"], over["unallocated"]) == (1.2, 1200, -200)

    bounded = calc.run("mix.allocate", {"currency": "KRW", "total_budget": 1000, "channels": [
        {"channel": "meta", "share": 0.2, "min_share": 0.3, "max_share": None},
        {"channel": "google", "share": 0.5, "max_share": 0.4}, {"channel": "naver", "share": 0.3, "min_share": 0.3, "max_share": 0.3}]},
        contracts)
    assert kinds(bounded) == [("/channels/0/share", "below_min"), ("/channels/1/share", "above_max")]
    assert bounded["warnings"][0]["allowed"] == [">= 0.3"] and bounded["warnings"][1]["allowed"] == ["<= 0.4"]


@pytest.mark.parametrize("payload, message", [
    ({"total_budget": 1000, "channels": [{"channel": "meta", "share": 0.5}, {"channel": "meta", "share": 0.5}]}, "같은 채널이 두 번"),
    ({"total_budget": 1000, "channels": [{"channel": "meta", "share": 1, "min_share": 0.6, "max_share": 0.4}]}, "min_share 가 max_share 보다"),
    ({"total_budget": 0, "channels": [{"channel": "meta", "share": 1}]}, "total_budget"),
    ({"total_budget": 1000, "channels": [{"channel": "meta", "share": -0.1}]}, "share"),
    ({"total_budget": 1000, "channels": [{"channel": "meta", "share": None}]}, "share"),
    ({"total_budget": 1000, "channels": []}, "channels"),
    ({"total_budget": "1000", "channels": [{"channel": "meta", "share": 1}]}, "total_budget"),
])
def test_allocate_refuses_inputs_it_cannot_compute(contracts, payload, message):
    with pytest.raises(calc.CalcError, match=message):
        calc.run("mix.allocate", {"currency": "KRW", **payload}, contracts)


# ---- mix.forecast ----


def assumed(cpm, ctr, cvr, aov=None, incrementality=None, *, guessed=(), measured=()) -> dict:
    """가정치 묶음. 출처는 `guessed`(llm_guess), `measured` 에 든 것 말고는 user_input 이다."""
    values = {"cpm": cpm, "ctr": ctr, "cvr": cvr, "aov": aov, "incrementality": incrementality}
    source = {**dict.fromkeys(guessed, "llm_guess"), **dict.fromkeys(measured, "measured")}
    return {key: None if value is None else {"value": value, "source": source.get(key, "user_input")} for key, value in values.items()}


FORECAST = {"currency": "KRW", "channels": [
    {"channel": "meta", "budget": 15000000,
     "assumptions": assumed(5000, 0.012, 0.025, 40000, 0.6, guessed=("cpm", "incrementality"))},
    {"channel": "google", "budget": 9000000, "assumptions": assumed(12000, 0.035, 0.04, 38000, 0.45, measured=("incrementality",))},
    {"channel": "naver", "budget": 6000000, "assumptions": assumed(7000, 0.011, 0.013)},
]}


def test_forecast_matches_the_hand_computed_table(contracts):
    out = calc.run("mix.forecast", FORECAST, contracts)
    # meta: 노출 15,000,000 ÷ 5,000 × 1000 = 3,000,000 / 클릭 × 0.012 = 36,000 / 전환 × 0.025 = 900
    #   CPA 15,000,000 ÷ 900 = 16,666.666… → 16,666.67 / 매출 900 × 40,000 = 36,000,000 / ROAS 36 ÷ 15 = 2.4
    #   증분 전환 900 × 0.6 = 540 / iCPA 15,000,000 ÷ 540 = 27,777.777… → 27,777.78
    #   증분 매출 36,000,000 × 0.6 = 21,600,000 / iROAS 21.6 ÷ 15 = 1.44
    assert out["rows"][0] == {
        "channel": "meta", "budget": 15000000, "impressions": 3000000, "clicks": 36000, "conversions": 900, "cpa": 16666.67,
        "revenue": 36000000, "roas": 2.4, "incremental_conversions": 540, "icpa": 27777.78, "incremental_revenue": 21600000,
        "iroas": 1.44}
    # google: 노출 9,000,000 ÷ 12,000 × 1000 = 750,000 / 클릭 × 0.035 = 26,250 / 전환 × 0.04 = 1,050
    #   CPA 9,000,000 ÷ 1,050 = 8,571.428… → 8,571.43 / 매출 1,050 × 38,000 = 39,900,000 / ROAS 39.9 ÷ 9 = 4.4333…
    #   증분 전환 1,050 × 0.45 = 472.5 / iCPA 9,000,000 ÷ 472.5 = 19,047.619… → 19,047.62
    #   증분 매출 39,900,000 × 0.45 = 17,955,000 / iROAS 17.955 ÷ 9 = 1.995
    assert out["rows"][1] == {
        "channel": "google", "budget": 9000000, "impressions": 750000, "clicks": 26250, "conversions": 1050, "cpa": 8571.43,
        "revenue": 39900000, "roas": 4.4333, "incremental_conversions": 472.5, "icpa": 19047.62, "incremental_revenue": 17955000,
        "iroas": 1.995}
    # naver(객단가·증분 계수 없음): 노출 6,000,000 ÷ 7,000 × 1000 = 857,142.857… → 857,142.86
    #   클릭 857,142.857… × 0.011 = 9,428.571… → 9,428.57 / 전환 9,428.571… × 0.013 = 122.571… → 122.57
    #   (중간값은 자르지 않는다: 자른 9,428.57 × 0.013 = 122.5714 로도 같지만 원칙은 자르기 전 값이다)
    #   CPA 6,000,000 ÷ 122.571428… = 48,951.048… → 48,951.05. 매출과 증분은 값이 없다.
    assert out["rows"][2] == {
        "channel": "naver", "budget": 6000000, "impressions": 857142.86, "clicks": 9428.57, "conversions": 122.57, "cpa": 48951.05,
        "revenue": None, "roas": None, "incremental_conversions": None, "icpa": None, "incremental_revenue": None, "iroas": None}
    # 합계는 반올림한 줄 값의 합: 예산 30,000,000 / 노출 3,000,000 + 750,000 + 857,142.86 = 4,607,142.86
    #   클릭 36,000 + 26,250 + 9,428.57 = 71,678.57 / 전환 900 + 1,050 + 122.57 = 2,072.57
    #   CPA 30,000,000 ÷ 2,072.57 = 14,474.782… → 14,474.78. 매출·증분은 빈 줄이 있어 합이 없다.
    assert out["total"] == {
        "budget": 30000000, "impressions": 4607142.86, "clicks": 71678.57, "conversions": 2072.57, "cpa": 14474.78,
        "revenue": None, "roas": None, "incremental_conversions": None, "icpa": None, "incremental_revenue": None, "iroas": None}
    assert out["currency"] == "KRW"


def test_forecast_warns_about_guessed_assumptions_and_unmeasured_factors(contracts):
    out = calc.run("mix.forecast", FORECAST, contracts)
    # meta 의 증분 계수는 모델의 추정이고(llm_guess) 측정값도 아니다(unmeasured): 두 경고가 따로 붙는다. google 의 것은 측정값이다.
    assert kinds(out) == [
        ("/channels/0/assumptions/cpm", "llm_guess"), ("/channels/0/assumptions/incrementality", "llm_guess"),
        ("/channels/0/assumptions/incrementality", "unmeasured"), ("/channels/2/assumptions/incrementality", "unmeasured")]
    assert [item["value"] for item in out["warnings"]] == [5000, 0.6, 0.6, None]


def test_forecast_leaves_a_ratio_empty_when_its_denominator_is_zero(contracts):
    # 전환율 0: 전환 0 → CPA 는 15,000 ÷ 0 이라 값이 없다. 예산 0: 노출·클릭·전환 0, CPA·ROAS 는 0 ÷ 0 이라 값이 없다.
    out = calc.run("mix.forecast", {"currency": "KRW", "channels": [
        {"channel": "meta", "budget": 15000, "assumptions": assumed(5000, 0.01, 0, 1000, 0.5, measured=("incrementality",))},
        {"channel": "google", "budget": 0, "assumptions": assumed(5000, 0.01, 0.1, 1000, 0, measured=("incrementality",))}]}, contracts)
    assert [(row["conversions"], row["cpa"], row["revenue"], row["roas"], row["icpa"], row["iroas"]) for row in out["rows"]] == [
        (0, None, 0, 0, None, 0), (0, None, 0, None, None, None)]
    assert out["total"]["cpa"] is None and out["total"]["roas"] == 0  # 0 ÷ 15,000 = 0
    assert kinds(out) == [("/rows/0/cpa", "undefined_ratio"), ("/rows/0/icpa", "undefined_ratio"), ("/rows/1/cpa", "undefined_ratio"),
                          ("/rows/1/roas", "undefined_ratio"), ("/rows/1/icpa", "undefined_ratio"), ("/rows/1/iroas", "undefined_ratio"),
                          ("/total/cpa", "undefined_ratio"), ("/total/icpa", "undefined_ratio")]


@pytest.mark.parametrize("change, message", [
    ({"cpm": {"value": 0, "source": "user_input"}}, "cpm"), ({"ctr": {"value": 1.5, "source": "user_input"}}, "ctr"),
    ({"cvr": {"value": -0.1, "source": "user_input"}}, "cvr"), ({"cvr": {"value": 0.1, "source": "guess"}}, "source"),
    ({"ctr": {"value": 0.0123456789, "source": "user_input"}}, "소수 6자리를 넘는다"), ({"cpm": None}, "cpm"),
])
def test_forecast_refuses_negative_empty_and_overlong_assumptions(contracts, change, message):
    channel = {"channel": "meta", "budget": 1000, "assumptions": {**assumed(5000, 0.01, 0.02), **change}}
    with pytest.raises(calc.CalcError, match=message):
        calc.run("mix.forecast", {"currency": "KRW", "channels": [channel]}, contracts)


# ---- mix.actuals ----


def test_actuals_sums_rows_by_channel_and_derives_the_observed_rates(contracts):
    out = calc.run("mix.actuals", {"currency": "KRW", "rows": [
        {"channel": "meta", "spend": 1000000, "impressions": 200000, "clicks": 2400, "conversions": 60, "revenue": 2400000},
        {"channel": "google", "spend": 800000, "impressions": None, "clicks": 2000, "conversions": 50, "revenue": None},
        {"channel": "meta", "spend": 500000, "impressions": 100000, "clicks": 1100, "conversions": 30, "revenue": 1350000},
    ]}, contracts)
    # meta: 지출 1,500,000 / 노출 300,000 / 클릭 3,500 / 전환 90 / 매출 3,750,000
    #   CPM 1,500,000 ÷ 300,000 × 1000 = 5,000 / CTR 3,500 ÷ 300,000 = 0.011666… → 0.011667
    #   CVR 90 ÷ 3,500 = 0.025714… → 0.025714 / 객단가 3,750,000 ÷ 90 = 41,666.666… → 41,666.67
    #   CPA 1,500,000 ÷ 90 = 16,666.67 / ROAS 3.75 ÷ 1.5 = 2.5
    assert out["rows"][0] == {
        "channel": "meta", "spend": 1500000, "impressions": 300000, "clicks": 3500, "conversions": 90, "revenue": 3750000,
        "cpm": 5000, "ctr": 0.011667, "cvr": 0.025714, "aov": 41666.67, "cpa": 16666.67, "roas": 2.5}
    # google: 노출과 매출이 빈 줄이 있어 그 합이 없다 → CPM·CTR·객단가·ROAS 도 없다. CVR 50 ÷ 2,000 = 0.025, CPA 800,000 ÷ 50 = 16,000
    assert out["rows"][1] == {
        "channel": "google", "spend": 800000, "impressions": None, "clicks": 2000, "conversions": 50, "revenue": None,
        "cpm": None, "ctr": None, "cvr": 0.025, "aov": None, "cpa": 16000, "roas": None}
    # 전체: 지출 2,300,000 / 클릭 5,500 / 전환 140. CVR 140 ÷ 5,500 = 0.025454… → 0.025455 / CPA 2,300,000 ÷ 140 = 16,428.571… → 16,428.57
    assert out["total"] == {
        "spend": 2300000, "impressions": None, "clicks": 5500, "conversions": 140, "revenue": None,
        "cpm": None, "ctr": None, "cvr": 0.025455, "aov": None, "cpa": 16428.57, "roas": None}
    assert out["warnings"] == []

    empty = calc.run("mix.actuals", {"currency": "KRW", "rows": [
        {"channel": "meta", "spend": 0, "impressions": 0, "clicks": 0, "conversions": 0, "revenue": 0}]}, contracts)
    assert {key: empty["rows"][0][key] for key in ("cpm", "ctr", "cvr", "aov", "cpa", "roas")} == dict.fromkeys(
        ("cpm", "ctr", "cvr", "aov", "cpa", "roas"))
    assert len(empty["warnings"]) == 12 and {item["kind"] for item in empty["warnings"]} == {"undefined_ratio"}
