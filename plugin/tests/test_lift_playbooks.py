"""`lift.design`, `lift.analyze`, 증분 결과의 배분표 반영(부록 C.5·F·L, PRD §6.4 C, flow 6-7~9, AC6 = 완료선 c2).

증분 산출물의 모든 수는 가져온 파일과 파라미터로 계산기를 다시 돌린 값과 같아야 저장된다. 기준값은 손으로 계산한 것이다.
"""
from __future__ import annotations

import base64

import pytest
from planning import approved_strategy, plan_answer, waiting_plan
from test_mix_plan import changed, nudged, numeric_leaves, plan_of, refusal

from haven_marketing import calc, imports
from haven_marketing.approvals import cards
from haven_marketing.contracts import artifact_types, recalc
from haven_marketing.contracts import store as contracts_store
from haven_marketing.evidence import store as evidence
from haven_marketing.runner import controls, engine, inbox
from haven_marketing.runner.engine import Caller
from haven_marketing.state import layout, versions
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")
AGENT = Ctx(actor="agent", agent="haven-performance")
PERFORMANCE_AGENT = Caller(actor="agent", agent="haven-performance")
KEYS = sorted(["schema_version", "playbook_version", "contract_versions", "kind", "channel", "media_plan_id", "import_evidence_id",
               "calc_evidence_id", "params", "design", "two_group", "geo_did", "calculator", "interpretation"])
READING = {"summary": "광고를 본 집단의 전환이 뚜렷하게 많았다", "cautions": []}
# 2집단: 실험 10,000명 가운데 1,200건(지출 600,000, 매출 12,000,000), 대조 10,000명 가운데 1,000건(매출 10,000,000)
#   전환율 0.12 와 0.10. 증분 전환 = (0.12 − 0.10) × 10,000 = 200. iCPA = 600,000 ÷ 200 = 3,000
#   증분 매출 = (1,200 − 1,000) × 10,000 = 2,000,000. iROAS = 2,000,000 ÷ 600,000 = 3.3333
#   증분 계수 = (0.12 − 0.10) ÷ 0.12 = 0.166666… → 0.166667
TWO_GROUP = "group,users,conversions,revenue,spend\ntest,6000,700,7000000,400000\ntest,4000,500,5000000,200000\ncontrol,10000,1000,10000000,\n"


def geo_csv(test_post=(60, 62, 58, 60), control_post=(50, 52, 48, 50), days: int = 2) -> str:
    """집단마다 지역 넷. 사전 기간은 모든 지역이 하루 50건이고 사후 기간의 하루 전환은 인자와 같다. 실험 지역의 사후 지출은 하루 1,000."""
    lines = ["date,geo,group,period,conversions,spend"]
    for group, post in (("test", test_post), ("control", control_post)):
        for index, daily in enumerate(post):
            for day in range(1, days + 1):
                lines.append(f"2026-10-{day:02d},{group}{index},{group},pre,50,0")
                lines.append(f"2026-11-{day:02d},{group}{index},{group},post,{daily},{1000 if group == 'test' else 0}")
    return "\n".join(lines) + "\n"


def imported(text: str, kind: str) -> str:
    body = {"kind": kind, "file_name": "lift.csv", "content_base64": base64.b64encode(text.encode()).decode(), "currency": "KRW"}
    return imports.run("acme", body, USER)["evidence_id"]


def analysed(evidence_id: str, reading: dict | None = None, **args) -> dict:
    """`lift.analyze` 를 사용자가 시작해 끝까지(해석은 담당자가 낸다): 실행의 응답."""
    opened = engine.start("lift.analyze", "acme", {"import_evidence_id": evidence_id, "channel": "meta", **args}, engine.USER)
    assert (opened["step"], opened["type"]) == ("interpret", "judge"), opened
    return engine.submit("acme", opened["run_id"], reading or READING, PERFORMANCE_AGENT)


def saved_lift(workspace) -> tuple[dict, dict]:
    """가장 나중에 만든 증분 산출물의 유효 버전과 그 내용."""
    found = max((item for item in versions.list_versions(workspace) if item["type"] == "incrementality" and item["effective"]),
                key=lambda item: item["created_at"])
    return found, versions.read_data(workspace, found["artifact_id"], found["version"])


def approved_plan(workspace) -> str:
    waiting = waiting_plan(workspace)
    (approval_id,) = waiting["reason"]["approval_ids"]
    cards.approve(workspace, USER, approval_id)
    controls.after_decision("acme", approval_id)
    return waiting["reason"]["artifact_ids"][0]


# ---- lift.design ----


def test_a_holdout_design_is_computed_and_shows_up_as_done_and_unread(acme):
    """기준값은 test_calc_lift 의 손 계산과 같다: 기준 전환율 0.02, 상대 효과 0.2 → 집단당 21,109명? 이 아니라
    p1 = 0.05, p2 = 0.06 → n = 7.848879 × (0.0475 + 0.0564) ÷ 0.0001 = 8,154.98… → 8,155. 일평균 2,000명이면 16,310 ÷ 2,000 → 9일."""
    plan = approved_plan(acme)
    done = engine.start("lift.design", "acme", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}, engine.USER)

    assert (done["status"], done["reason"]) == ("succeeded", None)
    found, data = saved_lift(acme)
    assert (found["status"], found["effective"], found["read_at"], found["title"]) == ("checked", True, None, "홀드아웃 설계 · meta")
    assert [item["artifact_id"] for item in inbox.unread("acme")] == [found["artifact_id"]]
    assert sorted(data) == KEYS and (data["kind"], data["channel"], data["media_plan_id"]) == ("design", "meta", plan)
    assert data["design"] == {"baseline_rate": 0.05, "expected_rate": 0.06, "mde_absolute": 0.01, "mde_relative": 0.2,
                              "sample_per_group": 8155, "total_sample": 16310, "days": 9, "alpha": 0.05, "power": 0.8, "warnings": []}
    assert (data["two_group"], data["geo_did"], data["interpretation"], data["calc_evidence_id"]) == (None, None, None, None)
    assert data["calculator"] == {"id": "lift.design", "version": "1.0.0"} and data["playbook_version"] == "lift.design@1.0.0"
    assert data["params"] == {"baseline_rate": 0.05, "mde_relative": 0.2, "sample_per_group": None, "daily_users": 2000, "alpha": None,
                              "power": None, "design_days": None, "observed_days": None}
    view = (layout.version_dir("acme", "incrementality", found["artifact_id"], 1) / "view.md").read_text(encoding="utf-8")
    assert "| sample_per_group | 8,155 |" in view and "| days | 9 |" in view


def test_a_design_needs_a_plan_with_that_channel_and_exactly_one_of_effect_or_sample(acme):
    with pytest.raises(engine.RunError, match="media_plan"):
        engine.start("lift.design", "acme", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}, engine.USER)
    approved_plan(acme)
    both = engine.start("lift.design", "acme", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "sample_per_group": 100,
                                                "daily_users": 2000}, engine.USER)
    assert both["status"] == "waiting_human" and "하나만 준다" in both["reason"]["message"]
    other = engine.start("lift.design", "acme", {"channel": "naver", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}, engine.USER)
    assert "미디어 플랜에 naver 채널이 없다" in other["reason"]["message"]
    long = engine.start("lift.design", "acme", {"channel": "meta", "baseline_rate": 0.0512345678, "mde_relative": 0.2, "daily_users": 2000}, engine.USER)
    assert long["reason"]["violations"][0]["kind"] == "calc_input"  # 자릿수를 넘는 입력은 반올림하지 않는다
    assert [item for item in versions.list_versions(acme) if item["type"] == "incrementality"] == []


# ---- lift.analyze ----


def test_a_two_group_analysis_matches_the_hand_computed_values_and_records_the_calculation(acme):
    source = imported(TWO_GROUP, "lift_two_group")
    opened = engine.start("lift.analyze", "acme", {"import_evidence_id": source, "channel": "meta"}, engine.USER)

    assert (opened["step"], opened["type"]) == ("interpret", "judge")
    assert opened["input"]["kind"] == "two_group" and opened["input"]["result"]["incremental_conversions"] == 200
    assert set(opened["schema"]["properties"]) == {"summary", "cautions"}  # 담당자는 글만 낸다
    assert "숫자 글자를 쓰지 않는다" in opened["instruction"]
    wrong = engine.submit("acme", opened["run_id"], {"summary": "전환이 20% 늘었다", "cautions": ["p 값 0.01 미만"]}, PERFORMANCE_AGENT)
    assert [(item["field"], item["kind"]) for item in wrong["violations"]] == [("/summary", "number_in_text"), ("/cautions/0", "number_in_text")]

    done = engine.submit("acme", opened["run_id"], READING, PERFORMANCE_AGENT)
    assert (done["status"], done["reason"]) == ("succeeded", None)
    found, data = saved_lift(acme)
    assert (found["status"], found["effective"], found["read_at"]) == ("checked", True, None)
    assert sorted(data) == KEYS and (data["kind"], data["import_evidence_id"], data["interpretation"]) == ("two_group", source, READING)
    result = data["two_group"]
    assert (result["rate_test"], result["rate_control"], result["rate_diff"], result["lift"]) == (0.12, 0.1, 0.02, 0.2)
    assert (result["incremental_conversions"], result["icpa"], result["incremental_revenue"], result["iroas"]) == (200, 3000, 2000000, 3.3333)
    assert (result["incrementality_factor"], result["significant"], result["warnings"]) == (0.166667, True, [])
    assert (result["rate_diff_low"], result["rate_diff_high"]) == (0.011332, 0.028668)  # test_calc_lift 의 손 계산

    record = evidence.get("acme", data["calc_evidence_id"])
    assert (record["source_type"], record["level"], record["intact"], record["source_uri"]) == ("calc", "L2", True, "calc:lift.two_group")
    assert record["meta"]["calc"]["input_evidence_id"] == source
    assert set(record["calc"]) == {"calculator_id", "calculator_version", "channel", "input_evidence_id", "input_content_hash", "params", "output"}
    assert record["calc"]["output"]["incremental_conversions"] == 200  # 계산 칩의 패널이 그릴 파라미터와 결과(design §5.2)
    assert evidence.get("acme", source)["calc"] is None  # 계산 증거가 아니면 없다
    assert record["meta"]["calc"]["input_content_hash"] == evidence.get("acme", source)["content_hash"]
    assert evidence.get("acme", source)["level"] == "L2"  # 결과가 가져온 파일에서 다시 계산한 값과 같았다


def test_a_geo_analysis_matches_the_hand_computed_values(acme):
    """지역별 일평균 변화: 실험 +10, +12, +8, +10 (평균 10), 대조 0, +2, −2, 0 (평균 0) → 추정 10.
    편차 제곱합 8 + 8 = 16, s² = 16 ÷ 6, SE = √(s² × (1/4 + 1/4)) = 1.154700…, t = 8.660254 → 8.6603, 자유도 6
    t₀.₉₇₅(6) = 2.446912 → 구간 10 ± 2.825450 = [7.174550, 12.825450] → [7.17, 12.83]
    증분 전환 = 10 × (지역 4 × 사후 2일) = 80, 구간 × 8 = [57.4, 102.6]. 실험 지역의 사후 전환 = 2 × 240 = 480 → 증분 계수 80 ÷ 480 = 0.166667
    iCPA = 사후 지출 8,000 ÷ 80 = 100."""
    done = analysed(imported(geo_csv(), "lift_geo"))
    assert done["status"] == "succeeded", done
    _, data = saved_lift(acme)
    result = data["geo_did"]
    assert (result["estimate"], result["ci_low"], result["ci_high"], result["t"], result["df"]) == (10, 7.17, 12.83, 8.6603, 6)
    assert (result["incremental_conversions"], result["incremental_conversions_low"], result["incremental_conversions_high"]) == (80, 57.4, 102.6)
    assert (result["incrementality_factor"], result["icpa"], result["significant"], result["warnings"]) == (0.166667, 100, True, [])
    assert (result["geos"], result["days"]) == ({"test": 4, "control": 4}, {"pre": 2, "post": 2})
    assert data["calculator"] == {"id": "lift.geo_did", "version": "1.0.0"} and data["two_group"] is None


def test_an_analysis_needs_an_untouched_lift_file_and_a_known_channel(acme):
    """선행 조건(부록 C.5)은 실행을 만들기 전에 본다: 가져온 증분 CSV 가 없으면 실행이 생기지 않는다."""
    performance = imported("date,channel,spend,conversions\n2026-11-01,meta,1000,2\n", "performance")
    for evidence_id, reason in ((performance, "증분 CSV 가 아니다"), ("ev_000000000000", "없는 가져오기"), ("../x", "없는 가져오기")):
        with pytest.raises(engine.RunError, match=reason):
            engine.start("lift.analyze", "acme", {"import_evidence_id": evidence_id, "channel": "meta"}, engine.USER)
    assert engine.list_runs("acme") == []
    source = imported(TWO_GROUP, "lift_two_group")
    assert "channel_vocab 계약에 없는 채널이다" in engine.start(
        "lift.analyze", "acme", {"import_evidence_id": source, "channel": "tiktok"}, engine.USER)["reason"]["message"]

    opened = engine.start("lift.analyze", "acme", {"import_evidence_id": source, "channel": "meta"}, engine.USER)
    path = layout.evidence_dir("acme", source) / "table.json"
    path.write_bytes(path.read_bytes().replace(b"700", b"900"))  # 계산한 뒤 저장하기 전에 파일이 바뀌었다
    stopped = engine.submit("acme", opened["run_id"], READING, PERFORMANCE_AGENT)
    assert stopped["status"] != "succeeded" and "바뀌어 쓸 수 없다" in str(stopped)
    assert [item for item in versions.list_versions(acme) if item["type"] == "incrementality"] == []


# ---- 저장 검사: 모든 수가 계산기 재실행과 같아야 한다 (완료선 c2) ----


def recomputed(workspace, data: dict) -> dict:
    """저장된 증분 산출물의 입력으로 계산기를 다시 돌린 값(테스트가 저장 검사와 따로 구한다)."""
    table = imports.table("acme", data["import_evidence_id"]) if data["import_evidence_id"] else None
    return calc.run(recalc.CALCULATOR_OF[data["kind"]], recalc.lift_input(data, table), contracts_store.load("acme"))


@pytest.mark.parametrize("kind", ["design", "two_group", "geo_did"])
def test_changing_any_single_number_of_a_stored_analysis_never_stores_a_number_the_calculator_did_not_give(acme, kind):
    """AC6: 증분 산출물의 수 하나하나를 바꿔 본다. 결과의 수는 하나라도 바꾸면 저장되지 않는다.
    입력(파라미터)을 바꾼 것은 거부되거나, 저장된다면 결과가 그 입력으로 계산기를 돌린 값 그대로일 때뿐이다."""
    approved_plan(acme)
    if kind == "design":
        engine.start("lift.design", "acme", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000,
                                             "alpha": 0.05, "power": 0.8}, engine.USER)
    elif kind == "two_group":
        analysed(imported(TWO_GROUP, "lift_two_group"), alpha=0.05, design_days=14, observed_days=14)
    else:
        analysed(imported(geo_csv(), "lift_geo"), alpha=0.05)
    _, data = saved_lift(acme)
    assert data["kind"] == kind
    leaves = [(pointer, value) for pointer, value in numeric_leaves(data) if not pointer.startswith(("/schema_version", "/contract_versions"))]
    outputs = [pointer for pointer, _ in leaves if pointer.startswith(f"/{kind}/")]
    assert len(outputs) >= 9 and len(leaves) > len(outputs)
    stored_anyway = []
    for pointer, value in leaves:
        candidate = changed(data, pointer, nudged(value))
        try:
            versions.save_draft(acme, AGENT, artifact_type="incrementality", title="고친 것", data=candidate)
        except artifact_types.ContractViolation as refused:
            assert refused.violations, pointer
            continue
        stored_anyway.append(pointer)
        assert candidate[kind] == recomputed(acme, candidate), pointer
    assert not [pointer for pointer in stored_anyway if not pointer.startswith("/params/")], "결과의 수를 바꾼 것이 저장됐다"
    # 분석은 계산 기록과도 묶여 있어 파라미터 하나만 바꿔도 저장되지 않는다. 설계는 결과가 같은 입력(일평균 대상 +1)만 저장된다.
    assert stored_anyway == (["/params/daily_users"] if kind == "design" else [])


def test_an_analysis_that_does_not_fit_its_kind_its_file_or_its_record_is_not_stored(acme):
    source = imported(TWO_GROUP, "lift_two_group")
    analysed(source)
    _, data = saved_lift(acme)
    kinds = lambda candidate: [item["kind"] for item in refusal(acme, "incrementality", candidate)]  # noqa: E731
    assert kinds(changed(data, "/two_group/incrementality_factor", 0.5)) == ["calc_mismatch"]
    assert kinds(changed(data, "/channel", "google")) == ["calc_record_mismatch"]  # 그 계산 기록은 meta 의 것이다
    assert kinds(changed(data, "/channel", "tiktok"))[0] == "vocab"
    assert kinds(changed(data, "/interpretation", None)) == ["required"]
    assert kinds(changed(data, "/interpretation/summary", "전환이 200건 늘었다")) == ["number_in_text"]
    assert kinds(changed(data, "/calc_evidence_id", source)) == ["evidence_type"]
    assert kinds(changed(data, "/import_evidence_id", data["calc_evidence_id"])) == ["evidence_type"]
    assert kinds(changed(data, "/import_evidence_id", None)) == ["evidence_missing"]
    assert kinds(changed(data, "/kind", "geo_did"))[0] == "kind"
    assert kinds(changed(data, "/params/power", 0.8)) == ["params"]
    assert kinds({**data, "design": data["two_group"]})[0] == "schema"
    other = imported(geo_csv(), "lift_geo")
    assert kinds(changed(data, "/import_evidence_id", other)) == ["evidence_type"]

    # 가져온 파일이 저장한 뒤에 바뀌면 그 분석을 다시 저장할 수 없다.
    path = layout.evidence_dir("acme", source) / "source.csv"
    path.write_bytes(path.read_bytes() + b"\n")
    assert kinds(data) == ["snapshot_changed"]


# ---- 증분 결과를 배분표에 반영 (flow 6-9) ----


def test_applying_a_lift_result_makes_a_new_plan_version_with_a_measured_factor(acme, api):
    """meta 의 증분 계수가 추정 0.5 에서 측정값 0.166667 로 바뀐다. 손 계산(전환 562.5, 매출 28,125,000, 예산 18,000,000):
    증분 전환 = 562.5 × 0.166667 = 93.7501875 → 93.75. iCPA = 18,000,000 ÷ 93.7501875 = 191,999.616… → 191,999.62
    증분 매출 = 28,125,000 × 0.166667 = 4,687,509.375 → 4,687,509.38. iROAS = 4,687,509.375 ÷ 18,000,000 = 0.26041… → 0.2604
    합계: 증분 전환 93.75 + 300 = 393.75. iCPA = 30,000,000 ÷ 393.75 = 76,190.476… → 76,190.48
          증분 매출 4,687,509.38 + 12,000,000 = 16,687,509.38. iROAS = 16,687,509.38 ÷ 30,000,000 = 0.55625… → 0.5563"""
    plan = approved_plan(acme)
    first = versions.read_data(acme, plan, 1)
    analysed(imported(TWO_GROUP, "lift_two_group"), media_plan_id=plan)
    lift, lift_data = saved_lift(acme)
    assert lift_data["media_plan_id"] == plan and api.get("/projects/acme/trust")["unmeasured"]["not_measured"] == 2

    applied = api.post(f"/artifacts/{plan}/revisions", {"base_version": 1, "apply_lift": {"artifact_id": lift["artifact_id"]}})

    assert (applied["version"], applied["status"]) == (2, "pending")
    second = versions.read_data(acme, plan, 2)
    meta, google = second["channels"]
    assert meta["assumptions"]["incrementality"] == {"value": 0.166667, "source": "measured", "evidence_id": lift_data["calc_evidence_id"],
                                                     "date_from": None, "date_to": None}
    assert google["assumptions"] == first["channels"][1]["assumptions"] and meta["assumptions"]["cpm"] == first["channels"][0]["assumptions"]["cpm"]
    row, total = second["forecast"]["rows"][0], second["forecast"]["total"]
    assert (row["incremental_conversions"], row["icpa"], row["incremental_revenue"], row["iroas"]) == (93.75, 191999.62, 4687509.38, 0.2604)
    assert (total["incremental_conversions"], total["icpa"], total["incremental_revenue"], total["iroas"]) == (393.75, 76190.48, 16687509.38, 0.5563)
    assert (row["conversions"], row["cpa"]) == (562.5, 32000)  # 증분 계수만 바뀌었다
    unmeasured = [item["field"] for item in applied["warnings"] if item["kind"] == "unmeasured"]
    assert unmeasured == ["/channels/1/assumptions/incrementality"]  # meta 는 이제 측정값이다
    found = versions.get(acme, plan, 2)
    assert f"{lift['artifact_id']}#/two_group/incrementality_factor" in found["deps_hash_map"]
    # 기존 버전은 그대로이고 승인 전까지 유효 버전이다.
    assert versions.read_data(acme, plan, 1) == first and versions.get(acme, plan)["version"] == 1

    api.post(f"/approvals/{applied['approval_id']}/approve")
    assert versions.get(acme, plan)["version"] == 2
    assert api.get("/projects/acme/trust")["unmeasured"] == {"count": 9, "llm_guess": 8, "not_measured": 1, "plans": 1}
    # 측정값이라고 적힌 값은 그 계산 기록의 값이어야 한다.
    found = refusal(acme, "media_plan", changed(second, "/channels/0/assumptions/incrementality/value", 0.9))
    assert ("/channels/0/assumptions/incrementality/value", "measured_mismatch", ["0.166667"]) in [
        (item["field"], item["kind"], item["allowed"]) for item in found]
    borrowed = changed(second, "/channels/1/assumptions/incrementality", meta["assumptions"]["incrementality"])
    assert "measured_mismatch" in [item["kind"] for item in refusal(acme, "media_plan", borrowed)]  # meta 의 측정값을 google 에 쓸 수 없다

    # 다음에 만드는 플랜은 그 채널의 측정값을 쓴다(담당자가 추정하지 않는다).
    opened = engine.start("mix.plan", "acme", {"strategy_id": first["strategy_id"]}, PERFORMANCE_AGENT)
    channels = {item["channel"]: item for item in opened["input"]["channels"]}
    assert channels["meta"]["known"] == {"incrementality": {"value": 0.166667, "source": "measured"}}
    assert "incrementality" not in channels["meta"]["estimate"] and "incrementality" in channels["google"]["estimate"]
    waiting = engine.submit("acme", opened["run_id"], plan_answer(), PERFORMANCE_AGENT)
    _, third = plan_of(waiting)
    assert third["channels"][0]["assumptions"]["incrementality"]["source"] == "measured"


def test_a_result_with_warnings_is_applied_only_after_the_user_acknowledges_them(acme, api):
    """flow 6 의 예외: 표본 부족 → 결과에 경고, 배분표 반영에 확인 절차."""
    plan = approved_plan(acme)
    small = "group,users,conversions,spend\ntest,1000,60,100000\ncontrol,1000,50,\n"
    done = analysed(imported(small, "lift_two_group"), {"summary": "차이가 있다고 말할 수 없다", "cautions": ["표본이 적다"]},
                    design_days=14, observed_days=7)
    assert done["status"] == "succeeded"
    lift, data = saved_lift(acme)
    assert sorted(item["kind"] for item in data["two_group"]["warnings"]) == ["not_significant", "short_period", "small_sample"]

    path = f"/artifacts/{plan}/revisions"
    held = api.post(path, {"base_version": 1, "apply_lift": {"artifact_id": lift["artifact_id"]}}, status=422)
    assert [(item["field"], item["kind"], item["allowed"]) for item in held["violations"]] == [
        ("/apply_lift/acknowledge_warnings", "needs_acknowledgement", ["not_significant", "short_period", "small_sample"])]
    assert [item["version"] for item in versions.list_versions(acme, plan)] == [1]
    applied = api.post(path, {"base_version": 1, "apply_lift": {"artifact_id": lift["artifact_id"], "acknowledge_warnings": True}})
    factor = versions.read_data(acme, plan, applied["version"])["channels"][0]["assumptions"]["incrementality"]
    # 증분 계수 = (0.06 − 0.05) ÷ 0.06 = 0.166666… → 0.166667
    assert (factor["value"], factor["source"]) == (0.166667, "measured")

    # 설계, 다른 유형, 플랜에 없는 채널의 분석은 반영할 수 없다.
    engine.start("lift.design", "acme", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}, engine.USER)
    design, _ = saved_lift(acme)
    latest = applied["version"]
    assert "설계에는 반영할 측정값이 없다" in api.post(path, {"base_version": latest, "apply_lift": {"artifact_id": design["artifact_id"]}}, status=409)["error"]
    assert api.post(path, {"base_version": latest, "apply_lift": {"artifact_id": approved_strategy(acme)}}, status=409)["error"]
    opened = engine.start("lift.analyze", "acme", {"import_evidence_id": imported(TWO_GROUP, "lift_two_group"), "channel": "naver"}, engine.USER)
    engine.submit("acme", opened["run_id"], READING, PERFORMANCE_AGENT)
    naver, _ = saved_lift(acme)
    assert "naver 채널이 없다" in api.post(path, {"base_version": latest, "apply_lift": {"artifact_id": naver["artifact_id"]}}, status=409)["error"]
