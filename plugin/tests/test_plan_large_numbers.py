"""큰 수(부록 L "수의 규칙"): JSON 수가 정확히 담는 범위(유효숫자 15자리) 밖의 결과는 저장하지 않고, 보기의 수는 산출물의 십진값 그대로다."""
from __future__ import annotations

from planning import approved_strategy, waiting_plan
from test_plan_integrity import PLANNER, imported, plan_of

from haven_marketing.runner import engine
from haven_marketing.state import versions

# meta 에 전부 싣는다: CPM 100, CTR = CVR = 증분 계수 = 1 이면 전환 = 예산 × 1000 ÷ 100 = 예산 × 10 이다.
ALL_ON_META = [{"channel": "meta", "share": 1}, {"channel": "google", "share": 0}]


def edit(budget: float, aov: int) -> dict:
    channels = [{**ALL_ON_META[0], "assumptions": {"cpm": 100, "ctr": 1, "cvr": 1, "aov": aov, "incrementality": 1}}, ALL_ON_META[1]]
    return {"base_version": 1, "total_budget": budget, "channels": channels}


def test_a_result_past_fifteen_digits_is_refused_and_no_version_is_made(acme, api):
    """예산 599,999,999,999.99, 객단가 10,100: 매출 = 599,999,999,999.99 × 10 × 10,100 = 60,599,999,999,998,990.
    배정밀도는 이 값을 …998,992 로 담는다(정수 부분이 2 틀린다). 계산하지 않고 거부한다."""
    plan, _ = plan_of(waiting_plan(acme))
    refused = api.post(f"/artifacts/{plan}/revisions", edit(599999999999.99, 10100), status=422)
    assert "정확히 담을 수 없다" in refused["problems"][0]
    assert [item["version"] for item in versions.list_versions(acme, plan)] == [1]


def test_the_stored_view_shows_the_decimal_values_of_the_artifact(acme, api):
    """예산 99,999,999,999.99, 객단가 9: 전환 = 999,999,999,999.9, 매출 = 999,999,999,999.9 × 9 = 8,999,999,999,999.1 (유효숫자 14자리)."""
    plan, _ = plan_of(waiting_plan(acme))
    api.post(f"/artifacts/{plan}/revisions", edit(99999999999.99, 9))
    stored = api.get(f"/artifacts/{plan}/versions/2")
    row = stored["data"]["forecast"]["rows"][0]
    assert (row["conversions"], row["revenue"]) == (999999999999.9, 8999999999999.1)
    (line,) = [line for line in stored["view_md"].splitlines() if line.startswith("| meta |") and "8,999" in line]
    assert "| 999,999,999,999.9 | 0.1 | 8,999,999,999,999.1 |" in line  # 전환, CPA, 매출
    assert stored["view_md"].startswith("# 배분표 (KRW, 총예산 99,999,999,999.99)")


def test_rows_that_add_up_past_the_limit_stop_the_run_with_a_reason(acme):
    """칸마다는 입력 상한(10¹²) 안이어도 더하면 넘는다: 실험 집단 11줄의 매출 999,999,999,999 씩 = 10,999,999,999,989.
    계산기에 넣기 전의 합계도 거부로 끝난다(예외로 실행이 running 에 남지 않는다)."""
    lines = ["group,users,conversions,revenue,spend", *["test,1000,120,999999999999,1000"] * 11, "control,11000,1000,1000,"]
    opened = engine.start("lift.analyze", "acme", {"import_evidence_id": imported("\n".join(lines) + "\n", "lift_two_group"),
                                                  "channel": "meta"}, engine.USER)
    assert (opened["status"], opened["reason"]["step"]) == ("waiting_human", "compute")
    assert "너무 커서 정확히 담을 수 없다" in opened["reason"]["violations"][0]["message"]
    assert not [item for item in versions.list_versions(acme) if item["type"] == "incrementality"]


def test_imported_rows_that_add_up_past_the_limit_stop_the_plan_with_a_reason(acme):
    """성과 CSV 도 같다: meta 11줄의 지출 999,999,999,999 씩은 합이 한계를 넘는다. 고른 파일이든 가리킨 파일이든
    `mix.plan` 은 사유와 함께 멈춘다(추정으로 바꾸지 않는다). 기간을 좁혀 합이 한계 안이면 그 줄들로 간다."""
    lines = ["date,channel,spend,impressions,clicks,conversions",
             *[f"2026-11-{day:02d},meta,999999999999,400000,8000,160" for day in range(1, 12)]]
    source = imported("\n".join(lines) + "\n", "performance")
    strategy = approved_strategy(acme)
    for args in ({}, {"import_evidence_id": source}):
        stopped = engine.start("mix.plan", "acme", {"strategy_id": strategy, **args}, engine.USER)
        assert (stopped["status"], stopped["reason"]["step"]) == ("waiting_human", "load"), stopped
        assert "너무 커서 정확히 담을 수 없다" in stopped["reason"]["violations"][0]["message"]
    narrowed = engine.start("mix.plan", "acme", {"strategy_id": strategy, "date_from": "2026-11-01", "date_to": "2026-11-01"}, engine.USER)
    assert (narrowed["step"], narrowed["input"]["channels"][0]["known"]["cpm"]["source"]) == ("assume", "imported")
    assert not [run for run in engine.list_runs("acme") if run["status"] == "running" and run["id"] != narrowed["run_id"]]


def test_day_counts_have_the_same_ceiling_as_every_other_count(acme):
    """정수 인자에도 상한이 있다: 9,007,199,254,740,993 일(배정밀도가 담지 못하는 정수)은 파라미터로 저장되지 않는다."""
    source = imported("group,users,conversions,spend\ntest,10000,1200,600000\ncontrol,10000,1000,\n", "lift_two_group")
    stopped = engine.start("lift.analyze", "acme", {"import_evidence_id": source, "channel": "meta", "design_days": 9007199254740993,
                                                   "observed_days": 7}, engine.USER)
    assert (stopped["status"], stopped["reason"]["step"]) == ("waiting_human", "compute")
    assert "design_days" in stopped["reason"]["violations"][0]["message"]
    assert not [item for item in versions.list_versions(acme) if item["type"] == "incrementality"]


def test_an_exported_page_writes_small_rates_as_decimals(acme, api):
    """HTML 내보내기도 필드의 십진값을 적는다: CTR 0.000001 이 `1e-06` 으로 나가지 않는다."""
    plan, _ = plan_of(waiting_plan(acme))
    api.post(f"/artifacts/{plan}/revisions", {"base_version": 1, "channels": [{"channel": "meta", "assumptions": {"ctr": 0.000001}}]})
    exported = api.post("/projects/acme/exports", {"artifact_id": plan, "version": 2, "format": "html"})
    page = open(exported["path"], encoding="utf-8").read()
    assert "<dd>0.000001</dd>" in page and "e-0" not in page
