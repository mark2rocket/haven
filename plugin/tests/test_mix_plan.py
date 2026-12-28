"""`mix.plan` 과 미디어 플랜(부록 C.5·F·L, PRD §6.4 C, AC6 = 완료선 c2).

산출물의 모든 수는 계산기를 다시 돌린 값과 같아야 저장된다. 기준값은 손으로 계산한 것이다(아래 표).
"""
from __future__ import annotations

import base64
import copy
import re

import pytest
from conftest import read_log
from planning import approved_strategy, plan_answer, waiting_plan

from haven_marketing import imports, media_plan
from haven_marketing.approvals import cards
from haven_marketing.contracts import artifact_types
from haven_marketing.evidence import claims
from haven_marketing.evidence import store as evidence
from haven_marketing.runner import controls, engine
from haven_marketing.runner.engine import Caller
from haven_marketing.state import layout, versions
from haven_marketing.state.workspace import Ctx, Workspace

USER = Ctx(actor="user")
AGENT = Ctx(actor="agent", agent="haven-performance")
PERFORMANCE_AGENT = Caller(actor="agent", agent="haven-performance")
KEYS = sorted(["schema_version", "playbook_version", "contract_versions", "strategy_id", "brief_id", "currency", "total_budget",
               "period", "channels", "allocation", "forecast", "calculators", "rationale"])

# 손 계산 기준값 (총예산 30,000,000, 부록 L "미디어믹스 정의")
#   meta   비중 0.6 → 예산 18,000,000. 노출 = 18,000,000 ÷ 8,000 × 1000 = 2,250,000. 클릭 = × 0.0125 = 28,125. 전환 = × 0.02 = 562.5
#          CPA = 18,000,000 ÷ 562.5 = 32,000. 매출 = 562.5 × 50,000 = 28,125,000. ROAS = 28,125,000 ÷ 18,000,000 = 1.5625
#          증분 전환 = 562.5 × 0.5 = 281.25. iCPA = 18,000,000 ÷ 281.25 = 64,000. 증분 매출 = 14,062,500. iROAS = 0.78125 → 0.7813
#   google 비중 0.4 → 예산 12,000,000. 노출 = 12,000,000 ÷ 12,000 × 1000 = 1,000,000. 클릭 = × 0.03 = 30,000. 전환 = × 0.04 = 1,200
#          CPA = 10,000. 매출 = 1,200 × 40,000 = 48,000,000. ROAS = 4. 증분 전환 = 1,200 × 0.25 = 300. iCPA = 40,000. 증분 매출 = 12,000,000. iROAS = 1
#   합계   예산 30,000,000. 노출 3,250,000. 클릭 58,125. 전환 1,762.5. CPA = 30,000,000 ÷ 1,762.5 = 17,021.2765… → 17,021.28
#          매출 76,125,000. ROAS = 76,125,000 ÷ 30,000,000 = 2.5375. 증분 전환 581.25. iCPA = 30,000,000 ÷ 581.25 = 51,612.9032… → 51,612.9
#          증분 매출 26,062,500. iROAS = 26,062,500 ÷ 30,000,000 = 0.86875 → 0.8688
META = {"channel": "meta", "budget": 18000000, "impressions": 2250000, "clicks": 28125, "conversions": 562.5, "cpa": 32000,
        "revenue": 28125000, "roas": 1.5625, "incremental_conversions": 281.25, "icpa": 64000, "incremental_revenue": 14062500,
        "iroas": 0.7813}
GOOGLE = {"channel": "google", "budget": 12000000, "impressions": 1000000, "clicks": 30000, "conversions": 1200, "cpa": 10000,
          "revenue": 48000000, "roas": 4, "incremental_conversions": 300, "icpa": 40000, "incremental_revenue": 12000000, "iroas": 1}
TOTAL = {"budget": 30000000, "impressions": 3250000, "clicks": 58125, "conversions": 1762.5, "cpa": 17021.28, "revenue": 76125000,
         "roas": 2.5375, "incremental_conversions": 581.25, "icpa": 51612.9, "incremental_revenue": 26062500, "iroas": 0.8688}
PERFORMANCE = """date,channel,spend,impressions,clicks,conversions,revenue
2026-11-01,meta,1000000,200000,4000,100,5000000
2026-11-02,meta,1000000,200000,4000,60,3000000
2026-11-01,google,900000,0,0,0,0
"""


def plan_of(reply: dict) -> tuple[str, dict]:
    """승인을 기다리는 실행이 저장한 미디어 플랜: (산출물 ID, 가장 최근 버전의 내용)."""
    (artifact_id,) = reply["reason"]["artifact_ids"]
    workspace = Workspace("acme")
    return artifact_id, versions.read_data(workspace, artifact_id, versions.list_versions(workspace, artifact_id)[-1]["version"])


def sources(data: dict) -> dict:
    return {item["channel"]: {key: given and given["source"] for key, given in item["assumptions"].items()} for item in data["channels"]}


def rejected(answer: dict, **args) -> list[tuple[str, str]]:
    reply = waiting_plan(Workspace("acme"), answer, **args)
    assert reply["status"] == "rejected", reply
    return [(item["field"], item["kind"]) for item in reply["violations"]]


def imported_performance() -> str:
    body = {"kind": "performance", "file_name": "perf.csv", "content_base64": base64.b64encode(PERFORMANCE.encode()).decode(), "currency": "KRW"}
    return imports.run("acme", body, USER)["evidence_id"]


# ---- 플레이북 ----


def test_every_number_of_the_plan_comes_from_the_calculators_and_matches_the_hand_computed_table(acme):
    strategy = approved_strategy(acme)
    opened = engine.start("mix.plan", "acme", {"strategy_id": strategy}, PERFORMANCE_AGENT)

    assert (opened["step"], opened["type"]) == ("assume", "judge")
    assert opened["input"]["plan"] == {"currency": "KRW", "total_budget": 30000000, "period": {"start": "2026-12-15", "end": "2027-01-15"}}
    assert [(item["channel"], item["known"], item["estimate"]) for item in opened["input"]["channels"]] == [
        ("meta", {}, ["cpm", "ctr", "cvr", "aov", "incrementality"]), ("google", {}, ["cpm", "ctr", "cvr", "aov", "incrementality"])]
    assert "수는 네가 계산하지 않는다" in opened["instruction"] and "숫자 글자를 쓰지 않는다" in opened["instruction"]
    properties = opened["schema"]["properties"]["channels"]["items"]["properties"]
    assert "source" not in properties and "budget" not in properties  # 담당자는 출처도 예산도 낼 수 없다

    waiting = engine.submit("acme", opened["run_id"], plan_answer(), PERFORMANCE_AGENT)
    assert (waiting["status"], waiting["reason"]["kind"]) == ("waiting_human", "approval")
    run = engine.get("acme", waiting["run_id"])
    assert [(step["step_key"], step["type"], step["status"]) for step in run["steps"]] == [
        ("load", "code", "succeeded"), ("assume", "judge", "succeeded"), ("compute", "code", "succeeded"),
        ("save", "code", "succeeded"), ("approve", "gate", "running")]

    artifact_id, data = plan_of(waiting)
    assert sorted(data) == KEYS and data["playbook_version"] == "mix.plan@1.0.0" and data["strategy_id"] == strategy
    assert data["allocation"]["rows"] == [{"channel": "meta", "share": 0.6, "budget": 18000000},
                                          {"channel": "google", "share": 0.4, "budget": 12000000}]
    assert (data["allocation"]["share_total"], data["allocation"]["allocated"], data["allocation"]["unallocated"]) == (1, 30000000, 0)
    assert data["forecast"]["rows"] == [META, GOOGLE] and data["forecast"]["total"] == TOTAL
    assert data["calculators"] == {"allocation": {"id": "mix.allocate", "version": "1.0.0"},
                                   "forecast": {"id": "mix.forecast", "version": "1.0.0"}}
    assert data["rationale"]["channels"][1] == {"channel": "google", "reason": "비교 검색을 하는 사람을 받는다"}

    found = versions.get(acme, artifact_id, 1)
    brief = data["brief_id"]
    assert sorted(found["deps_hash_map"]) == sorted([f"{strategy}#/messages", f"{brief}#/budget", f"{brief}#/period"])
    assert found["vocab_refs"] == ["channel_vocab#/channels/google", "channel_vocab#/channels/meta"]
    view = (layout.version_dir("acme", "media_plan", artifact_id, 1) / "view.md").read_text(encoding="utf-8")
    assert "| meta | 0.6 | 18,000,000 | 8,000 (추정) | 0.0125 (추정) |" in view
    assert "| 합계 | 3,250,000 | 58,125 | 1,762.5 | 17,021.28 | 76,125,000 | 2.5375 | 581.25 | 51,612.9 | 0.8688 |" in view


def test_values_the_agent_gives_are_marked_as_guesses_and_the_card_carries_the_warnings(acme, api):
    """AC6: `llm_guess` 가정치가 있으면 경고가 뜬다. 출처는 코드가 붙인다."""
    waiting = waiting_plan(acme)
    artifact_id, data = plan_of(waiting)
    guesses = {"cpm": "llm_guess", "ctr": "llm_guess", "cvr": "llm_guess", "aov": "llm_guess", "incrementality": "llm_guess"}
    assert sources(data) == {"meta": guesses, "google": guesses}
    kinds = [(item["field"], item["kind"]) for item in data["forecast"]["warnings"]]
    assert kinds[:5] == [("/channels/0/assumptions/cpm", "llm_guess"), ("/channels/0/assumptions/ctr", "llm_guess"),
                         ("/channels/0/assumptions/cvr", "llm_guess"), ("/channels/0/assumptions/aov", "llm_guess"),
                         ("/channels/0/assumptions/incrementality", "llm_guess")]
    # 증분 계수는 모델이 추정했고(llm_guess) 측정값도 아니다(unmeasured): 경고가 따로 둘 붙는다.
    assert kinds[5] == ("/channels/0/assumptions/incrementality", "unmeasured")
    assert len(kinds) == 12 and engine.get("acme", waiting["run_id"])["steps"][3]["status"] == "succeeded"

    (approval_id,) = waiting["reason"]["approval_ids"]
    card = api.get(f"/approvals/{approval_id}")
    assert [(item["field"], item["kind"]) for item in card["warnings"]] == kinds
    assert api.get("/projects/acme/trust")["unmeasured"] is None  # 아직 유효한 미디어 플랜이 없다

    cards.approve(acme, USER, approval_id)
    assert controls.after_decision("acme", approval_id)["status"] == "succeeded"
    assert versions.get(acme, artifact_id)["status"] == "approved"
    assert api.get("/projects/acme/trust")["unmeasured"] == {"count": 10, "llm_guess": 8, "not_measured": 2, "plans": 1}
    assert claims.trust("acme")["unmeasured"] == media_plan.unmeasured("acme")


def test_values_from_the_user_and_from_an_imported_file_carry_their_source_and_are_not_guessed(acme):
    """가져온 성과(meta 이틀): 지출 2,000,000, 노출 400,000, 클릭 8,000, 전환 160, 매출 8,000,000
    → CPM = 2,000,000 ÷ 400,000 × 1000 = 5,000 / CTR = 0.02 / CVR = 160 ÷ 8,000 = 0.02 / 객단가 = 8,000,000 ÷ 160 = 50,000.
    google 은 노출이 0 이라 관측값이 없다(나눌 수 없다): 담당자가 추정한다."""
    evidence_id = imported_performance()
    strategy = approved_strategy(acme)
    opened = engine.start("mix.plan", "acme", {"strategy_id": strategy, "assumptions": [
        {"channel": "google", "key": "cpm", "value": 9000}, {"channel": "meta", "key": "incrementality", "value": 0.4, "source": "benchmark"},
        {"channel": "meta", "key": "cvr", "value": 0.03}]}, engine.USER)  # 가정치는 사용자만 넣는다

    channels = {item["channel"]: item for item in opened["input"]["channels"]}
    assert channels["meta"]["known"] == {
        "cpm": {"value": 5000, "source": "imported"}, "ctr": {"value": 0.02, "source": "imported"},
        "cvr": {"value": 0.03, "source": "user_input"},  # 사용자가 준 값이 가져온 값보다 먼저다
        "aov": {"value": 50000, "source": "imported"}, "incrementality": {"value": 0.4, "source": "benchmark"}}
    assert channels["meta"]["estimate"] == [] and channels["google"]["known"] == {"cpm": {"value": 9000, "source": "user_input"}}
    assert channels["google"]["estimate"] == ["ctr", "cvr", "aov", "incrementality"]
    assert evidence.get("acme", evidence_id)["level"] == "L1"

    # 담당자가 근거 있는 값을 덮어쓰려 해도(meta 의 cpm 1) 코드의 값이 들어간다.
    answer = plan_answer()
    answer["channels"][0] = {**answer["channels"][0], "cpm": 1, "ctr": None, "cvr": None, "aov": None, "incrementality": None}
    answer["channels"][1] = {**answer["channels"][1], "cpm": None, "aov": None}
    waiting = engine.submit("acme", opened["run_id"], answer, PERFORMANCE_AGENT)
    _, data = plan_of(waiting)

    meta, google = data["channels"]
    assert meta["assumptions"]["cpm"] == {"value": 5000, "source": "imported", "evidence_id": evidence_id, "date_from": None, "date_to": None}
    assert sources(data) == {
        "meta": {"cpm": "imported", "ctr": "imported", "cvr": "user_input", "aov": "imported", "incrementality": "benchmark"},
        "google": {"cpm": "user_input", "ctr": "llm_guess", "cvr": "llm_guess", "aov": None, "incrementality": "llm_guess"}}
    # meta: 노출 = 18,000,000 ÷ 5,000 × 1000 = 3,600,000. 클릭 = × 0.02 = 72,000. 전환 = × 0.03 = 2,160. CPA = 8,333.33…
    assert [data["forecast"]["rows"][0][key] for key in ("impressions", "clicks", "conversions", "cpa")] == [3600000, 72000, 2160, 8333.33]
    assert data["forecast"]["rows"][1]["revenue"] is None and data["forecast"]["total"]["revenue"] is None  # 객단가가 없는 채널이 있다
    assert sorted({item["kind"] for item in data["forecast"]["warnings"]}) == ["llm_guess", "unmeasured"]
    # 참조한 값이 가져온 파일에서 다시 구한 값과 같았다: 그 증거가 L2 로 오른다(부록 L).
    assert evidence.get("acme", evidence_id)["level"] == "L2"
    assert read_log()[-1]["action"] in ("run.updated", "approval.created", "task.linked", "step.updated")


def test_the_agent_result_is_refused_when_the_plan_would_not_pass_the_save_check(acme):
    strategy = approved_strategy(acme)
    answer = plan_answer()
    meta, google = answer["channels"]
    reply = waiting_plan(acme, {**answer, "channels": [{**meta, "share": 0.7}, google]}, strategy_id=strategy)
    assert [(item["kind"], item["value"]) for item in reply["violations"]] == [("share_sum_mismatch", 1.1)]
    assert rejected({**answer, "channels": [{**meta, "reason": "예산의 60%를 둔다"}, google]}, strategy_id=strategy) == [
        ("/channels/0/reason", "number_in_text")]
    assert rejected({**answer, "summary": "피드에 육 대 사(6:4)로 둔다"}, strategy_id=strategy) == [("/summary", "number_in_text")]
    assert rejected({**answer, "channels": [{**meta, "cvr": None}, google]}, strategy_id=strategy) == [("/channels/0/cvr", "required")]
    assert rejected({**answer, "channels": [{**meta, "cpm": 0}, google]}, strategy_id=strategy) == [("/channels", "calc_input")]
    assert rejected({**answer, "channels": [meta, meta]}, strategy_id=strategy) == [("/channels", "channels")]
    assert rejected({**answer, "channels": [meta]}, strategy_id=strategy) == [("/channels", "schema")]
    assert rejected({**answer, "channels": [{**meta, "source": "measured"}, google]}, strategy_id=strategy) == [("/channels/0", "schema")]
    assert rejected({**answer, "channels": [{**meta, "channel": "naver"}, google]}, strategy_id=strategy) == [("/channels/0/channel", "schema")]
    bounded = {"strategy_id": strategy, "channels": [{"channel": "meta", "max_share": 0.5}, {"channel": "google"}]}
    assert rejected(answer, **bounded) == [("/channels/0/share", "above_max")]


# ---- 저장 검사: 모든 수가 계산기 재실행과 같아야 한다 (완료선 c2) ----


def numeric_leaves(value: object, where: str = "") -> list[tuple[str, int | float]]:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return []
    if isinstance(value, (int, float)):
        return [(where, value)]
    items = value.items() if isinstance(value, dict) else enumerate(value)
    return [leaf for key, child in items for leaf in numeric_leaves(child, f"{where}/{key}")]


def changed(data: dict, pointer: str, value: object) -> dict:
    copied = copy.deepcopy(data)
    node = copied
    *path, last = [int(part) if part.isdigit() else part for part in pointer.split("/")[1:]]
    for part in path:
        node = node[part]
    node[last] = value
    return copied


def nudged(value: int | float) -> int | float:
    """그 자리의 자릿수 안에서 조금 다른 값(1 이상은 +1, 그보다 작은 비율은 +0.0001)."""
    return value + 1 if value == 0 or abs(value) >= 1 else round(value + 0.0001, 6)


def refusal(workspace, artifact_type: str, data: dict) -> list[dict]:
    before = len(versions.list_versions(workspace))
    with pytest.raises(artifact_types.ContractViolation) as caught:
        versions.save_draft(workspace, AGENT, artifact_type=artifact_type, title="고친 것", data=data)
    assert len(versions.list_versions(workspace)) == before, "거부된 내용은 아무것도 남기지 않는다"
    return caught.value.violations


def test_changing_any_single_number_of_a_stored_plan_makes_the_save_check_refuse_it(acme):
    """AC6: 미디어 플랜의 수 하나하나를 바꿔 본다. 어느 하나라도 계산기 재실행과 다르면 저장되지 않는다.
    (서식 버전과 계약 버전은 플랜의 수가 아니다: 저장할 때 코드가 정한다.)"""
    _, data = plan_of(waiting_plan(acme))
    leaves = [(pointer, value) for pointer, value in numeric_leaves(data)
              if not pointer.startswith(("/schema_version", "/contract_versions"))]
    # 총예산 1 + 입력 12(채널 둘 × 비중과 가정치 다섯) + 배분 8 + 예측 33(줄 둘과 합계 × 11)
    #   + 경고에 실린 값 12(채널 둘 × 추정 다섯과 미측정 하나)
    assert len(leaves) == 66, [pointer for pointer, _ in leaves]
    versions.save_draft(acme, AGENT, artifact_type="media_plan", title="그대로", data=data)  # 손대지 않은 것은 저장된다
    kinds = set()
    for pointer, value in leaves:
        found = refusal(acme, "media_plan", changed(data, pointer, nudged(value)))
        kinds |= {item["kind"] for item in found}
        assert found, pointer
    assert kinds == {"calc_mismatch", "share_sum_mismatch"}

    # 없는 값을 채우거나 있는 값을 지워도, 계산기 이름을 바꿔도 같다.
    assert refusal(acme, "media_plan", changed(data, "/forecast/total/cpa", None))[0]["kind"] == "calc_mismatch"
    assert refusal(acme, "media_plan", changed(data, "/calculators/forecast/version", "0.9.0"))[0]["field"] == "/calculators/forecast/version"
    assert refusal(acme, "media_plan", changed(data, "/forecast/warnings", []))[0]["field"] == "/forecast/warnings"
    fixed = refusal(acme, "media_plan", changed(data, "/forecast/rows/0/conversions", 600))
    assert fixed == [{"field": "/forecast/rows/0/conversions", "value": 600, "kind": "calc_mismatch",
                      "message": "계산기 mix.forecast 를 다시 돌린 값과 다르다", "allowed": ["562.5"], "contract": None, "vocab": None}]


def test_a_plan_whose_inputs_break_the_rules_is_not_stored(acme):
    _, data = plan_of(waiting_plan(acme))
    assert refusal(acme, "media_plan", changed(data, "/channels/0/assumptions/cpm/source", "measured"))[0]["kind"] == "source"
    assert refusal(acme, "media_plan", changed(data, "/channels/0/assumptions/incrementality/source", "imported"))[0]["kind"] == "source"
    assert refusal(acme, "media_plan", changed(data, "/channels/0/assumptions/cpm/source", "imported"))[0]["kind"] == "evidence_missing"
    assert refusal(acme, "media_plan", changed(data, "/channels/0/assumptions/incrementality/source", "measured"))[0]["kind"] == "evidence_missing"
    assert refusal(acme, "media_plan", changed(data, "/channels/0/assumptions/cpm/evidence_id", "ev_000000000000"))[0]["kind"] == "evidence_missing"
    assert refusal(acme, "media_plan", changed(data, "/channels/0/channel", "tiktok"))[0]["kind"] == "vocab"
    assert refusal(acme, "media_plan", changed(data, "/rationale/summary", "전환 562.5건을 기대한다"))[0]["kind"] == "number_in_text"
    assert refusal(acme, "media_plan", changed(data, "/rationale/channels", data["rationale"]["channels"][:1]))[0]["kind"] == "channels"
    assert refusal(acme, "media_plan", changed(data, "/channels/0/assumptions/ctr/value", 1.5))[0]["kind"] == "calc_input"
    without_source = copy.deepcopy(data)
    del without_source["channels"][0]["assumptions"]["cpm"]["source"]
    assert refusal(acme, "media_plan", without_source)[0]["kind"] == "schema"  # 출처 없는 가정치는 없다


def test_an_imported_value_must_equal_the_file_and_a_changed_file_is_not_trusted(acme):
    _, data = plan_of(waiting_plan(acme))  # 가져온 것이 없을 때 만든 플랜: 전부 추정이다
    evidence_id = imported_performance()
    meta = data["channels"][0]["assumptions"]
    # 가져온 값이라고 적으려면 파일에서 다시 구한 값과 같아야 한다(CPM 5,000). 8,000 은 그 값이 아니다.
    claimed = changed(data, "/channels/0/assumptions/cpm", {**meta["cpm"], "source": "imported", "evidence_id": evidence_id})
    found = refusal(acme, "media_plan", claimed)
    assert ("/channels/0/assumptions/cpm/value", "import_mismatch", ["5000.0"]) in [
        (item["field"], item["kind"], item["allowed"]) for item in found]
    # 그 파일에 줄이 없는 기간을 가리키면 구할 값이 없다.
    nothing = changed(data, "/channels/0/assumptions/cpm", {"value": 5000, "source": "imported", "evidence_id": evidence_id,
                                                               "date_from": "2027-01-01", "date_to": None})
    assert [(item["kind"], item["allowed"]) for item in refusal(acme, "media_plan", nothing)][0] == ("import_mismatch", [])

    waiting = waiting_plan(acme, strategy_id=data["strategy_id"])  # 이번에는 가져온 값으로 만든다
    artifact_id, imported = plan_of(waiting)
    assert imported["channels"][0]["assumptions"]["cpm"]["source"] == "imported"
    source = layout.evidence_dir("acme", evidence_id) / "source.csv"
    source.write_bytes(source.read_bytes().replace(b"200000", b"999999"))
    found = refusal(acme, "media_plan", imported)
    assert {item["kind"] for item in found} == {"snapshot_changed"} and len(found) == 4  # meta 의 가져온 값 넷(cpm, ctr, cvr, aov)마다
    # 이미 저장된 버전은 그대로 있고, 표 편집으로 새 버전을 만들 때도 바뀐 파일은 쓰이지 않는다.
    with pytest.raises(artifact_types.ContractViolation, match="바뀌었다"):
        media_plan.revise("acme", artifact_id, {"base_version": 1, "total_budget": 20000000}, USER)


# ---- 표 편집: 모델 없이 새 버전 ----


def test_editing_the_table_recalculates_into_a_new_version_and_a_new_card_without_a_model(acme, api):
    """PRD §6.4 C, flow 6-5. 손 계산(비중 0.5씩, meta 의 CVR 을 0.04 로):
    meta   예산 15,000,000 → 노출 1,875,000 → 클릭 23,437.5 → 전환 = 23,437.5 × 0.04 = 937.5 → CPA 16,000
    google 예산 15,000,000 → 노출 1,250,000 → 클릭 37,500 → 전환 1,500 → CPA 10,000
    합계   전환 2,437.5 → CPA = 30,000,000 ÷ 2,437.5 = 12,307.6923… → 12,307.69"""
    waiting = waiting_plan(acme)
    artifact_id, first = plan_of(waiting)
    (old_card,) = waiting["reason"]["approval_ids"]
    v1 = versions.get(acme, artifact_id, 1)
    runs_before = len(api.get("/projects/acme/runs")["runs"])

    revised = api.post(f"/artifacts/{artifact_id}/revisions", {"base_version": 1, "channels": [
        {"channel": "meta", "share": 0.5, "assumptions": {"cvr": 0.04, "cpm": 8000}}, {"channel": "google", "share": 0.5}]})

    assert set(revised) == {"artifact_id", "version", "approval_id", "status", "warnings", "events"}
    assert (revised["version"], revised["status"]) == (2, "pending")
    second = versions.read_data(acme, artifact_id, 2)
    assert [row["budget"] for row in second["allocation"]["rows"]] == [15000000, 15000000]
    assert [(row["impressions"], row["clicks"], row["conversions"], row["cpa"]) for row in second["forecast"]["rows"]] == [
        (1875000, 23437.5, 937.5, 16000), (1250000, 37500, 1500, 10000)]
    assert (second["forecast"]["total"]["conversions"], second["forecast"]["total"]["cpa"]) == (2437.5, 12307.69)
    meta = second["channels"][0]["assumptions"]
    assert (meta["cvr"]["source"], meta["cpm"]["source"], meta["ctr"]["source"]) == ("user_input", "llm_guess", "llm_guess")  # 고친 값만 사용자 입력이 된다
    assert second["rationale"] == first["rationale"] and second["playbook_version"] == first["playbook_version"]
    assert [item["kind"] for item in revised["warnings"]].count("llm_guess") == 9  # 가정치 열 가운데 사용자가 고친 하나를 뺀 것

    # 이전 버전은 그대로다. 앞 카드는 대체됐고 새 카드가 기다린다. 실행은 생기지 않았다(모델도 부르지 않았다).
    assert versions.read_data(acme, artifact_id, 1) == first and versions.get(acme, artifact_id, 1)["content_hash"] == v1["content_hash"]
    assert (cards.get(acme, old_card)["status"], versions.get(acme, artifact_id, 1)["status"]) == ("superseded", "checked")
    assert (versions.get(acme, artifact_id, 2)["status"], versions.get(acme, artifact_id, 2)["deps_hash_map"]) == ("in_review", v1["deps_hash_map"])
    assert versions.get(acme, artifact_id, 2)["run_id"] is None
    assert [item["ref"]["id"] for item in api.get("/inbox")["items"] if item["tag"] == "approval"] == [revised["approval_id"]]
    runs = api.get("/projects/acme/runs")["runs"]
    assert len(runs) == runs_before
    # 앞 카드를 기다리던 실행은 대체된 카드를 더 기다리지 않는다(부록 C.4의 card_superseded).
    assert [(run["status"], (run["reason"] or {}).get("kind")) for run in runs if run["id"] == waiting["run_id"]] == [("cancelled", "card_superseded")]

    approved = api.post(f"/approvals/{revised['approval_id']}/approve")
    assert approved["status"] == "approved" and versions.get(acme, artifact_id)["version"] == 2


def test_a_revision_that_breaks_the_rules_or_is_not_on_the_latest_version_is_refused(acme, api):
    artifact_id, _ = plan_of(waiting_plan(acme))
    path = f"/artifacts/{artifact_id}/revisions"
    unbalanced = api.post(path, {"base_version": 1, "channels": [{"channel": "meta", "share": 0.7}]}, status=422)
    assert [(item["kind"], item["value"]) for item in unbalanced["violations"]] == [("share_sum_mismatch", 1.1)]
    assert api.post(path, {"base_version": 1, "channels": [{"channel": "naver", "share": 0.1}]}, status=422)["violations"][0]["kind"] == "channels"
    assert "소수 4자리를 넘는다" in api.post(path, {"base_version": 1, "channels": [{"channel": "meta", "share": 0.33333}]}, status=422)["problems"][0]
    assert api.post(path, {"base_version": 1, "channels": [{"channel": "meta", "assumptions": {"ctr": 1.5}}]}, status=422)["problems"]
    assert api.post(path, {"base_version": 1}, status=400)["error"]
    assert api.post(path, {"base_version": 1, "total_budget": "많이"}, status=400)["error"]
    assert api.post(path, {"base_version": 1, "channels": [{"channel": "meta", "assumptions": {"cpm": None}}]}, status=400)["error"]
    assert api.post(path, {"base_version": 3, "total_budget": 1000}, status=409)["error"]
    assert api.post("/artifacts/art_000000000000/revisions", {"base_version": 1, "total_budget": 1000}, status=404)["error"]
    assert [item["version"] for item in versions.list_versions(acme, artifact_id)] == [1]

    removed = api.post(path, {"base_version": 1, "total_budget": 20000000,
                              "channels": [{"channel": "google", "assumptions": {"aov": None, "incrementality": None}}]})
    data = versions.read_data(acme, artifact_id, removed["version"])
    assert data["total_budget"] == 20000000 and data["channels"][1]["assumptions"]["aov"] is None
    assert (data["forecast"]["rows"][1]["revenue"], data["forecast"]["total"]["iroas"]) == (None, None)
    assert api.post(path, {"base_version": 1, "total_budget": 1000}, status=409)["error"]  # v1 은 이제 최근 버전이 아니다
    strategy = data["strategy_id"]
    assert api.post(f"/artifacts/{strategy}/revisions", {"base_version": 1, "total_budget": 1000}, status=409)["error"]


# ---- 부록 F의 페이로드 ----


def test_the_revision_and_trust_payloads_have_the_keys_the_appendix_lists(acme, api):
    from test_rest_api import _documented_rows, _keys, _route_tables

    row = _documented_rows()[("POST", "/artifacts/{}/revisions")]
    artifact_id, _ = plan_of(waiting_plan(acme))
    revised = api.post(f"/artifacts/{artifact_id}/revisions", {"base_version": 1, "total_budget": 20000000})
    assert set(revised) == _keys(re.match(r"`(\{.*?\})`", row).group(1))[0]
    request = re.search(r"\| `POST /artifacts/\{id\}/revisions` \| `(\{.*?\})`\. ", _route_tables()[2]).group(1)
    assert _keys(request) == ({"base_version"}, set(media_plan.REVISION_SCHEMA["properties"]) - {"base_version"})
    assert _keys(re.search(r"channels\?\[(\{.*?\} \})\]", request).group(1)) == (
        {"channel"}, set(media_plan.REVISION_SCHEMA["properties"]["channels"]["items"]["properties"]) - {"channel"})

    api.post(f"/approvals/{revised['approval_id']}/approve")
    shape = re.search(r"`unmeasured`는 미측정·추정 건수 `(\{[^`]*\})`", _route_tables()[1]).group(1)
    assert set(api.get("/projects/acme/trust")["unmeasured"]) == _keys(shape)[0]


def test_excluded_import_still_supports_saved_plans_and_explicit_selection(acme, api):
    first, latest = imported_performance(), imported_performance()
    _, saved = plan_of(waiting_plan(acme))
    assert saved["channels"][0]["assumptions"]["cpm"]["evidence_id"] == latest
    api.post(f"/projects/acme/imports/{latest}/exclude")
    versions.save_draft(acme, AGENT, artifact_type="media_plan", title="저장 검사", data=saved)
    for args, expected in [({}, first), ({"import_evidence_id": latest}, latest)]:
        _, data = plan_of(waiting_plan(acme, strategy_id=saved["strategy_id"], **args))
        assert data["channels"][0]["assumptions"]["cpm"]["evidence_id"] == expected
