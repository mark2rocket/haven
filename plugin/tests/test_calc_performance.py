"""성과 요약의 묶음·빈 칸·기간과 미디어 플랜 지표의 일치."""
import pytest

from haven_marketing import calc
from haven_marketing.contracts import recalc, store

ROW = dict(date="2027-01-03", channel="meta", campaign="겨울", spend=10, impressions=32, clicks=8, conversions=3, revenue=20)


def overview(rows, **period):
    return calc.run("perf.overview", {"currency": "KRW", "rows": rows, **period}, store.load(None))


def test_groups_keep_exact_mix_metrics_and_iso_mondays():
    rows = [dict(ROW, date="2027-01-05"), ROW, dict(ROW, channel="google", spend=25), dict(ROW, campaign="봄", spend=1)]
    actual = calc.run("mix.actuals", {"currency": "KRW", "rows": recalc.performance_rows({"rows": rows})}, store.load(None))
    out = overview(rows)
    assert out["rows"] == actual["rows"] and out["total"] == actual["total"]
    assert [(r["date"], r["spend"]) for r in out["daily"]] == [("2027-01-03", 36), ("2027-01-05", 10)]
    assert [(r["week_start"], r["conversions"]) for r in out["weekly"]] == [("2026-12-28", 9), ("2027-01-04", 3)]
    assert [(r["channel"], r["campaign"], r["spend"]) for r in out["campaigns"]] == [
        ("google", "겨울", 25), ("meta", "겨울", 20), ("meta", "봄", 1)]
    assert out["warnings"] == []
    day = overview(rows, date_from="2027-01-04", date_to="2027-01-05")
    assert day["period"] == {"date_from": "2027-01-05", "date_to": "2027-01-05"}
    assert day["total"]["cpa"] == 3.33 and day["campaigns"][0]["spend"] == 10


def test_missing_values_are_counted_in_each_affected_group():
    sparse = dict(ROW, clicks=None)
    out = overview([ROW, sparse, sparse, dict(ROW, channel="google", campaign=None)])
    assert out["total"]["clicks"] is out["total"]["ctr"] is out["total"]["cvr"] is None
    assert out["rows"][1]["clicks"] == 8 and out["rows"][0]["cpa"] == 3.33
    assert {(w["kind"], w["field"], w["value"]) for w in out["warnings"]} == {
        ("missing_values", f"/{path}/clicks", 2) for path in ("total", "rows/0", "daily/0", "weekly/0", "campaigns/0")}
    assert overview([dict(ROW, campaign=None)])["campaigns"] == []
    assert overview([dict(ROW, conversions=0)])["warnings"][0]["kind"] == "undefined_ratio"


def test_large_money_and_half_up_at_output_only():
    out = overview([dict(ROW, spend=999999999999.99, impressions=10**12, conversions=2)])
    assert out["total"]["cpa"] == 500000000000 and out["total"]["spend"] == 999999999999.99
    with pytest.raises(calc.CalcError, match="정확히"):
        overview([dict(ROW, spend=10**12, impressions=10**12)] * 10)


@pytest.mark.parametrize("period", [{"date_from": "2027-02-29"}, {"date_to": "20270103"},
                                     {"date_from": "2027-01-04", "date_to": "2027-01-03"}])
def test_invalid_period(period):
    with pytest.raises(calc.CalcError):
        overview([ROW], **period)
