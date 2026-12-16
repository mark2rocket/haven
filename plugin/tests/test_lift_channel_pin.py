"""증분 분석 산출물은 한 채널의 실험이다(부록 C.5): 같은 산출물의 새 버전으로 채널을 바꿀 수 없다.

미디어 플랜의 근거 키(`<증분 분석>#/<종류>/incrementality_factor`)가 언제나 한 채널의 계수를 가리키게 하려는 것이다.
"""
from __future__ import annotations

import pytest
from conftest import brief_data
from planning import waiting_plan
from test_lift_playbooks import geo_csv
from test_plan_integrity import CLEAN, PERFORMANCE_AGENT, READING, STRONGER, USER, analysed, imported, open_cards, plan_of

from haven_marketing.runner import controls, engine
from haven_marketing.state import versions
from haven_marketing.state.workspace import StateError


def factor_keys(workspace, plan: str, version: int) -> list[str]:
    return sorted(key for key in versions.get(workspace, plan, version)["deps_hash_map"] if key.endswith("/incrementality_factor"))


def test_a_new_version_of_an_analysis_cannot_move_to_another_channel(acme):
    lift = analysed(CLEAN, channel="meta")
    moved = {"import_evidence_id": imported(STRONGER, "lift_two_group"), "channel": "google", "artifact_id": lift}
    with pytest.raises(engine.RunError, match="meta 채널의 실험이다"):
        engine.start("lift.analyze", "acme", moved, engine.USER)
    # 멈춘 실행의 인자를 바꿔 재개해도 같다(미디어 플랜이 아닌 것을 가리켜 첫 단계에서 멈춘 실행).
    stopped = engine.start("lift.analyze", "acme", {**moved, "channel": "meta", "media_plan_id": lift}, engine.USER)
    assert stopped["status"] == "waiting_human"
    with pytest.raises(engine.RunError, match="meta 채널의 실험이다"):
        controls.resume("acme", stopped["run_id"], args=moved)
    assert [versions.read_data(acme, lift, item["version"])["channel"] for item in versions.list_versions(acme, lift)] == ["meta"]


def test_editing_another_channel_keeps_the_basis_of_a_measured_factor(acme, api):
    """meta 의 계수가 측정값인 플랜에서 google 만 고친다: meta 가 읽은 증분 분석은 근거에 그대로 남는다.
    그 분석이 그 뒤에 바뀌었으면 새 버전의 카드는 근거가 바뀐 카드(drifted)이고 일반 승인이 되지 않는다."""
    lift = analysed(CLEAN, channel="meta")
    plan, data = plan_of(waiting_plan(acme))
    assert data["channels"][0]["assumptions"]["incrementality"]["source"] == "measured"
    key = f"{lift}#/two_group/incrementality_factor"
    path = f"/artifacts/{plan}/revisions"
    google = {"channels": [{"channel": "google", "assumptions": {"incrementality": 0.87}}]}
    second = api.post(path, {"base_version": 1, **google})
    assert (factor_keys(acme, plan, 2), second["status"]) == ([key], "pending")

    analysed(STRONGER, channel="meta", artifact_id=lift)  # 같은 채널의 다시 한 분석: 계수가 바뀐다
    third = api.post(path, {"base_version": 2, "channels": [{"channel": "google", "assumptions": {"incrementality": 0.5}}]})
    assert (factor_keys(acme, plan, 3), third["status"]) == ([key], "drifted")
    assert api.post(f"/approvals/{third['approval_id']}/approve", {}, status=409)["error"]
    assert open_cards(acme, plan) == [(3, "drifted")]


def test_an_analysis_redone_with_another_method_replaces_its_basis(acme, api):
    """같은 산출물·같은 채널을 2집단에서 지역 비교로 다시 분석한다: 옛 키로 읽은 플랜은 근거가 바뀐 것이고, 다시 반영하면 새 키만 남는다."""
    lift = analysed(CLEAN, channel="meta")
    plan, _ = plan_of(waiting_plan(acme))
    opened = engine.start("lift.analyze", "acme", {"import_evidence_id": imported(geo_csv(), "lift_geo"), "channel": "meta",
                                                  "artifact_id": lift}, engine.USER)
    assert engine.submit("acme", opened["run_id"], READING, PERFORMANCE_AGENT)["status"] == "succeeded"
    assert open_cards(acme, plan) == [(1, "drifted")]
    path = f"/artifacts/{plan}/revisions"
    kept = api.post(path, {"base_version": 1, "total_budget": 20000000})
    assert (factor_keys(acme, plan, 2), kept["status"]) == ([f"{lift}#/two_group/incrementality_factor"], "drifted")
    applied = api.post(path, {"base_version": 2, "apply_lift": {"artifact_id": lift, "acknowledge_warnings": True}})
    assert (factor_keys(acme, plan, 3), applied["status"]) == ([f"{lift}#/geo_did/incrementality_factor"], "pending")


def test_the_fixed_field_is_compared_where_the_version_number_is_assigned(acme):
    """저장하는 쪽(`save_draft` 의 fixed)이 번호를 매기는 잠금 안에서 앞 버전과 견준다: 시작 전 검사를 지난 실행도 채널을 바꾼 버전을 남기지 못한다."""
    saved = versions.save_draft(acme, USER, artifact_type="brief", title="브리프", data=brief_data(), fixed=("constraints",))
    again = versions.save_draft(acme, USER, artifact_type="brief", artifact_id=saved["artifact_id"], data=brief_data(), fixed=("constraints",))
    assert again["version"] == 2
    with pytest.raises(StateError, match="constraints 는 새 버전에서 바꿀 수 없다"):
        versions.save_draft(acme, USER, artifact_type="brief", artifact_id=saved["artifact_id"],
                            data=brief_data(constraints=["가격 언급 금지"]), fixed=("constraints",))
    assert [item["version"] for item in versions.list_versions(acme, saved["artifact_id"])] == [1, 2]
