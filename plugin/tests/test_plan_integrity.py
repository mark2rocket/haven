"""미디어 플랜·증분 분석에 계산기와 사용자를 거치지 않은 수가 남는 길을 막는다(AC6, 부록 C.3·C.5·L).

검토에서 나온 길들이다: 에이전트가 인자로 넣는 수와 제목, 통화가 다른 금액, 경고가 있는 측정의 자동 반영,
읽은 뒤에 바뀐 근거, 같은 버전을 보고 고친 두 요청.
"""
from __future__ import annotations

import base64
import threading

import pytest
from conftest import brief_data
from planning import approved_strategy, plan_answer, waiting_plan

from haven_marketing import imports, media_plan
from haven_marketing.approvals import cards
from haven_marketing.contracts import artifact_types
from haven_marketing.evidence import store as evidence
from haven_marketing.runner import controls, engine
from haven_marketing.runner.engine import Caller
from haven_marketing.state import layout, projects, versions
from haven_marketing.state.workspace import Ctx, StateError

USER = Ctx(actor="user")
AGENT = Ctx(actor="agent", agent="haven-performance")
PERFORMANCE_AGENT = Caller(actor="agent", agent="haven-performance")
CMO = Caller(actor="agent", agent="haven-cmo")
READING = {"summary": "광고를 본 집단의 전환이 뚜렷하게 많았다", "cautions": []}
GUESSES = [{"channel": channel, "key": key, "value": value}
           for channel, values in (("meta", {"cpm": 8000, "ctr": 0.0125, "cvr": 0.02, "aov": 50000, "incrementality": 0.5}),
                                   ("google", {"cpm": 12000, "ctr": 0.03, "cvr": 0.04, "aov": 40000, "incrementality": 0.25}))
           for key, value in values.items()]
PERFORMANCE = "date,channel,spend,impressions,clicks,conversions,revenue\n2026-11-01,meta,2000000,400000,8000,160,8000000\n"
# 실험 10,000명 1,200건, 대조 10,000명 1,000건: 증분 계수 = (0.12 − 0.10) ÷ 0.12 = 0.166667 (경고 없음)
CLEAN = "group,users,conversions,revenue,spend\ntest,10000,1200,12000000,600000\ncontrol,10000,1000,10000000,\n"
# 실험 전환 1,900건: 증분 계수 = (0.19 − 0.10) ÷ 0.19 = 0.473684… → 0.473684 (경고 없음)
STRONGER = "group,users,conversions,revenue,spend\ntest,10000,1900,19000000,600000\ncontrol,10000,1000,10000000,\n"
# 2명씩, 실험 1건: 표본 부족, 유의하지 않음, Lift 계산 불가
WEAK = "group,users,conversions,spend\ntest,2,1,100\ncontrol,2,0,\n"


def imported(text: str, kind: str) -> str:
    body = {"kind": kind, "file_name": "data.csv", "content_base64": base64.b64encode(text.encode()).decode(),
            "currency": projects.load("acme")["currency"]}  # 사용자가 확인한 통화: 지금의 프로젝트 통화
    return imports.run("acme", body, USER)["evidence_id"]


def analysed(text: str, channel: str = "meta", **args) -> str:
    """증분 CSV 를 가져와 분석을 끝낸다: 증분 산출물 ID."""
    opened = engine.start("lift.analyze", "acme", {"import_evidence_id": imported(text, "lift_two_group"), "channel": channel, **args},
                          engine.USER)
    done = engine.submit("acme", opened["run_id"], READING, PERFORMANCE_AGENT)
    assert done["status"] == "succeeded", done
    return max((item for item in versions.list_versions(versions.Workspace("acme")) if item["type"] == "incrementality"),
               key=lambda item: item["created_at"])["artifact_id"]


def plan_of(reply: dict) -> tuple[str, dict]:
    (artifact_id,) = reply["reason"]["artifact_ids"]
    workspace = versions.Workspace("acme")
    return artifact_id, versions.read_data(workspace, artifact_id, versions.list_versions(workspace, artifact_id)[-1]["version"])


def sources(data: dict) -> dict:
    return {item["channel"]: {key: given and given["source"] for key, given in item["assumptions"].items()} for item in data["channels"]}


def open_cards(workspace, artifact_id: str) -> list[tuple[int, str]]:
    return [(card["version"], card["status"]) for card in cards.open_cards(workspace) if card["artifact_id"] == artifact_id]


# ---- 수와 제목은 사용자만 넣는다 ----


def test_the_chat_agent_cannot_pass_numbers_or_a_title_as_if_the_user_gave_them(tools, hermes, acme):
    """채팅의 CMO 가 `haven_start` 인자로 가정치와 제목을 넣어도 사용자 입력으로 저장되지 않는다: 시작이 거부된다."""
    strategy = approved_strategy(acme)
    runs = len(engine.list_runs("acme"))
    hermes.profile = "haven-cmo"
    for args, named in (({"assumptions": GUESSES, "title": "CPA 999999원 확정"}, "assumptions, title"),
                        ({"channels": [{"channel": "meta", "share": 0.9, "min_share": 0.1}, {"channel": "google", "share": 0.1}]},
                         "channels[].min_share, channels[].share"),
                        ({"total_budget": 999999999}, "total_budget")):
        refused = tools("haven_start", {"playbook": "mix.plan", "project": "acme", "args": {"strategy_id": strategy, **args}})
        assert f"mix.plan 의 {named} 는 사용자가 화면에서 직접 넣는 값이다" in refused["error"], refused
    design = tools("haven_start", {"playbook": "lift.design", "project": "acme", "args": {
        "channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}})
    assert "baseline_rate, daily_users, mde_relative" in design["error"] and "화면에서 실행을 시작해 달라고 안내한다" in design["error"]
    analysis = tools("haven_start", {"playbook": "lift.analyze", "project": "acme", "args": {
        "import_evidence_id": imported(CLEAN, "lift_two_group"), "channel": "meta", "alpha": 0.9, "title": "유의함"}})
    assert "lift.analyze 의 alpha, title" in analysis["error"]
    assert len(engine.list_runs("acme")) == runs  # 거부된 시작은 실행을 만들지 않는다

    # 값 없이 시작하면 담당자가 추정하고, 전부 추정으로 표시된다. 제목은 코드가 브리프의 기간으로 만든다.
    opened = engine.start("mix.plan", "acme", {"strategy_id": strategy, "channels": [{"channel": "meta"}]}, CMO)
    waiting = engine.submit("acme", opened["run_id"], plan_answer(), PERFORMANCE_AGENT)
    artifact_id, data = plan_of(waiting)
    assert {source for row in sources(data).values() for source in row.values()} == {"llm_guess"}
    assert [item["kind"] for item in data["forecast"]["warnings"]].count("llm_guess") == 10
    assert versions.get(acme, artifact_id, 1)["title"] == "미디어 플랜 · 2026-12-15~2027-01-15"


def test_changing_the_arguments_of_a_stopped_run_follows_the_same_rule(acme):
    strategy = approved_strategy(acme)
    stopped = engine.start("mix.plan", "acme", {"strategy_id": strategy, "channels": [{"channel": "meta", "share": 0.5}]}, engine.USER)
    assert stopped["status"] == "waiting_human"
    with pytest.raises(engine.RunError, match="assumptions 는 사용자가 화면에서 직접 넣는 값"):
        controls.resume("acme", stopped["run_id"], args={"strategy_id": strategy, "assumptions": GUESSES}, caller=CMO)
    with pytest.raises(engine.RunError, match="같은 항목이 두 번 있다"):
        controls.resume("acme", stopped["run_id"], args={"strategy_id": strategy, "assumptions": [GUESSES[0], GUESSES[0]]})
    resumed = controls.resume("acme", stopped["run_id"], args={"strategy_id": strategy, "assumptions": GUESSES})
    assert resumed["status"] in ("running", "queued")


def test_it_needs_an_approved_strategy_and_a_budget(acme):
    with pytest.raises(engine.RunError, match="strategy"):
        engine.start("mix.plan", "acme", {}, PERFORMANCE_AGENT)
    strategy = approved_strategy(acme)
    with pytest.raises(engine.RunError, match="인자가 맞지 않는다"):
        engine.start("mix.plan", "acme", {"strategy_id": strategy, "total_budget": 0}, engine.USER)
    partial = engine.start("mix.plan", "acme", {"strategy_id": strategy, "channels": [{"channel": "meta", "share": 0.5}]}, engine.USER)
    assert partial["status"] == "waiting_human" and "비중은 모든 채널에 주거나 전부 생략한다" in partial["reason"]["message"]
    unknown = engine.start("mix.plan", "acme", {"strategy_id": strategy, "channels": [{"channel": "tiktok"}]}, PERFORMANCE_AGENT)
    assert "channel_vocab 계약에 없는 채널이다: tiktok" in unknown["reason"]["message"]


def test_repeated_keys_and_impossible_dates_do_not_start_a_run(acme):
    strategy = approved_strategy(acme)
    runs = len(engine.list_runs("acme"))
    twice = [{"channel": "meta", "share": 0.3}, {"channel": "meta", "share": 0.6}, {"channel": "google", "share": 0.4}]
    for args, reason in (({"channels": twice}, "channels: 같은 항목이 두 번 있다: meta"),
                         ({"assumptions": [GUESSES[0], {**GUESSES[0], "value": 9000}]}, "assumptions: 같은 항목이 두 번 있다"),
                         ({"date_to": "2026-11-31"}, "date_to: 달력에 없는 날짜다"),
                         ({"date_from": "2026-11-02", "date_to": "2026-11-01"}, "date_from 이 date_to 보다 뒤다")):
        with pytest.raises(engine.RunError, match=reason):
            engine.start("mix.plan", "acme", {"strategy_id": strategy, **args}, engine.USER)
    assert len(engine.list_runs("acme")) == runs


def test_a_number_too_large_from_the_agent_is_sent_back_not_left_running(acme):
    waiting = waiting_plan(acme, plan_answer(channels=[{**plan_answer()["channels"][0], "cpm": 10**35}, plan_answer()["channels"][1]]))
    assert waiting["status"] == "rejected" and waiting["violations"][0]["field"] == "/channels/0/cpm"


# ---- 통화 ----


def test_a_plan_keeps_the_currency_of_its_brief_and_never_mixes_amounts_of_another(acme):
    strategy = approved_strategy(acme)
    other = engine.start("mix.plan", "acme", {"strategy_id": strategy, "currency": "USD"}, engine.USER)
    assert other["status"] == "waiting_human" and "인자 currency(USD)가 브리프 예산의 통화(KRW)와 다르다" in other["reason"]["message"]
    same = engine.start("mix.plan", "acme", {"strategy_id": strategy, "currency": "KRW"}, engine.USER)
    assert (same["step"], same["input"]["plan"]["currency"]) == ("assume", "KRW")

    won = imported(PERFORMANCE, "performance")
    projects.update("acme", {"currency": "USD"}, USER)
    dollars = imported(PERFORMANCE, "performance")  # 같은 숫자지만 달러로 가져온 파일
    assert (imports.table("acme", won)["currency"], imports.table("acme", dollars)["currency"]) == ("KRW", "USD")
    # 가리킨 파일의 통화가 다르면 멈춘다(추정으로 바꾸지 않는다). 가리키지 않으면 같은 통화의 파일만 고른다.
    pointed = engine.start("mix.plan", "acme", {"strategy_id": strategy, "import_evidence_id": dollars}, engine.USER)
    assert pointed["status"] == "waiting_human" and "통화(USD)가 이 플랜의 통화(KRW)와 다르다" in pointed["reason"]["message"]
    waiting = waiting_plan(acme, strategy_id=strategy)
    _, data = plan_of(waiting)
    assert data["channels"][0]["assumptions"]["cpm"] == {"value": 5000, "source": "imported", "evidence_id": won,
                                                         "date_from": None, "date_to": None}
    # 저장 검사: 달러 파일의 값을 원화 플랜의 근거로 적은 것은 저장되지 않는다.
    forged = {**data, "channels": [{**data["channels"][0], "assumptions": {
        **data["channels"][0]["assumptions"], "cpm": {**data["channels"][0]["assumptions"]["cpm"], "evidence_id": dollars}}},
        data["channels"][1]]}
    with pytest.raises(artifact_types.ContractViolation) as caught:
        versions.save_draft(acme, AGENT, artifact_type="media_plan", title="x", data=forged)
    assert [(item["field"], item["kind"]) for item in caught.value.violations] == [
        ("/channels/0/assumptions/cpm/evidence_id", "currency_mismatch")]


# ---- 측정값의 자동 반영 ----


def test_a_measurement_with_warnings_is_never_applied_without_the_user_and_an_older_clean_one_is_not_used_instead(acme):
    strategy = approved_strategy(acme)
    analysed(CLEAN)
    analysed(WEAK)  # 같은 채널의 더 나중 분석: 표본 부족, 유의하지 않음, 증분 계수 1(factor_capped 는 아니다: 1 ÷ 1)
    opened = engine.start("mix.plan", "acme", {"strategy_id": strategy}, engine.USER)
    meta = opened["input"]["channels"][0]
    assert "incrementality" not in meta["known"] and "incrementality" in meta["estimate"]
    assert meta["measured_not_applied"] == ["not_significant", "small_sample", "undefined_ratio"]
    waiting = engine.submit("acme", opened["run_id"], plan_answer(), PERFORMANCE_AGENT)
    artifact_id, data = plan_of(waiting)
    assert data["channels"][0]["assumptions"]["incrementality"]["source"] == "llm_guess"
    kinds = [(item["field"], item["kind"]) for item in data["forecast"]["warnings"]]
    assert ("/channels/0/assumptions/incrementality", "unmeasured") in kinds
    assert not [key for key in versions.get(acme, artifact_id, 1)["deps_hash_map"] if "incrementality_factor" in key]


def test_a_measurement_whose_source_file_changed_is_not_trusted(acme, api):
    waiting = waiting_plan(acme)
    plan, _ = plan_of(waiting)
    lift = analysed(CLEAN)
    applied = api.post(f"/artifacts/{plan}/revisions", {"base_version": 1, "apply_lift": {"artifact_id": lift}})
    source = versions.read_data(acme, lift)["import_evidence_id"]
    path = layout.evidence_dir("acme", source) / "source.csv"
    path.write_bytes(path.read_bytes().replace(b"1200", b"9999"))  # 분석한 뒤에 원본이 바뀌었다
    assert evidence.get("acme", source)["intact"] is False

    # 그 측정값을 가진 플랜은 다시 저장되지 않고, 새 플랜도 그 측정값을 쓰지 않는다.
    held = api.post(f"/artifacts/{plan}/revisions", {"base_version": applied["version"], "total_budget": 20000000}, status=422)
    assert [(item["field"], item["kind"]) for item in held["violations"]] == [
        ("/channels/0/assumptions/incrementality/evidence_id", "snapshot_changed")]
    opened = engine.start("mix.plan", "acme", {"strategy_id": versions.read_data(acme, plan, 1)["strategy_id"]}, engine.USER)
    assert opened["input"]["channels"][0]["measured_not_applied"] == ["snapshot_changed"]
    # 사용자가 그 칸을 직접 고치면(측정값을 버리면) 저장된다.
    fixed = api.post(f"/artifacts/{plan}/revisions", {"base_version": applied["version"], "channels": [
        {"channel": "meta", "assumptions": {"incrementality": 0.2}}]})
    assert not [key for key in versions.get(acme, plan, fixed["version"])["deps_hash_map"] if key.startswith(lift)]


# ---- 읽은 시점의 근거 ----


def test_a_revision_keeps_the_basis_its_base_version_read(acme, api):
    """분석이 다시 나와 계수가 바뀐 뒤 예산만 고치면: 옛 계수를 가진 새 버전은 근거가 바뀐 카드(drifted)로 올라온다."""
    waiting = waiting_plan(acme)
    plan, _ = plan_of(waiting)
    lift = analysed(CLEAN)
    path = f"/artifacts/{plan}/revisions"
    second = api.post(path, {"base_version": 1, "apply_lift": {"artifact_id": lift}})
    key = f"{lift}#/two_group/incrementality_factor"
    read = versions.get(acme, plan, 2)["deps_hash_map"][key]
    assert read == versions.read_fields(acme, lift, 1, ["/two_group/incrementality_factor"])[1][key] and second["status"] == "pending"

    analysed(STRONGER, artifact_id=lift)  # 같은 분석의 둘째 버전: 계수 0.166667 → 0.473684
    assert versions.read_data(acme, lift)["two_group"]["incrementality_factor"] == 0.473684
    third = api.post(path, {"base_version": 2, "total_budget": 20000000})
    found = versions.get(acme, plan, third["version"])
    assert versions.read_data(acme, plan, 3)["channels"][0]["assumptions"]["incrementality"]["value"] == 0.166667
    assert found["deps_hash_map"][key] == read  # 읽지 않은 새 계수의 해시를 붙이지 않는다
    assert (third["status"], open_cards(acme, plan)) == ("drifted", [(3, "drifted")])
    with pytest.raises(StateError, match="drifted 상태라 승인할 수 없다"):
        cards.approve(acme, USER, third["approval_id"])

    # 다시 읽으면(apply_lift) 그 버전의 해시와 값이 들어가고 일반 승인이 된다.
    fourth = api.post(path, {"base_version": 3, "apply_lift": {"artifact_id": lift}})
    assert versions.read_data(acme, plan, 4)["channels"][0]["assumptions"]["incrementality"]["value"] == 0.473684
    assert versions.get(acme, plan, 4)["deps_hash_map"][key] != read and fourth["status"] == "pending"
    assert cards.approve(acme, USER, fourth["approval_id"])["status"] == "approved"

    # 같은 채널의 계수를 다른 분석으로 바꾸면 종전 분석의 근거 키는 빠진다.
    other = analysed(CLEAN)
    fifth = api.post(path, {"base_version": 4, "apply_lift": {"artifact_id": other}})
    keys = [found for found in versions.get(acme, plan, fifth["version"])["deps_hash_map"] if "incrementality_factor" in found]
    assert keys == [f"{other}#/two_group/incrementality_factor"]


def _approve_new_brief_version(workspace, brief_id: str, **changes) -> None:
    saved = versions.save_draft(workspace, AGENT, artifact_type="brief", artifact_id=brief_id, data=brief_data(**changes))
    versions.mark_checked(workspace, AGENT, brief_id, saved["version"])
    cards.approve(workspace, USER, cards.create(workspace, AGENT, brief_id, saved["version"])["id"])


def test_a_plan_made_from_a_brief_that_changed_meanwhile_is_not_offered_as_current(acme):
    """담당자를 기다리는 동안 브리프의 예산이 바뀌었다: 옛 예산으로 만든 플랜은 근거가 바뀐 카드로 올라온다."""
    strategy = approved_strategy(acme)
    opened = engine.start("mix.plan", "acme", {"strategy_id": strategy}, engine.USER)
    brief = versions.read_data(acme, strategy)["brief_id"]
    _approve_new_brief_version(acme, brief, budget={"amount": 60000000, "currency": "KRW"})
    waiting = engine.submit("acme", opened["run_id"], plan_answer(), PERFORMANCE_AGENT)
    plan, data = plan_of(waiting)
    assert data["total_budget"] == 30000000 and open_cards(acme, plan) == [(1, "drifted")]
    (approval_id,) = waiting["reason"]["approval_ids"]
    with pytest.raises(StateError, match="drifted 상태라 승인할 수 없다"):
        cards.approve(acme, USER, approval_id)


def test_a_strategy_written_from_a_brief_that_changed_meanwhile_is_not_offered_as_current(acme):
    from conftest import approved_brief
    from planning import strategy_draft

    brief = approved_brief(acme)
    opened = engine.start("strategy.build", "acme", {"brief_id": brief}, CMO)
    _approve_new_brief_version(acme, brief, constraints=["할인 문구 금지", "경쟁사 언급 금지"])
    waiting = engine.submit("acme", opened["run_id"], strategy_draft(), CMO)
    (strategy,) = waiting["reason"]["artifact_ids"]
    assert open_cards(acme, strategy) == [(1, "drifted")]


# ---- 같은 버전을 보고 고친 두 요청 ----


def test_two_revisions_of_the_same_version_do_not_both_land(acme):
    waiting = waiting_plan(acme)
    plan, _ = plan_of(waiting)
    barrier, results = threading.Barrier(2), []

    def revise(body: dict) -> None:
        barrier.wait()
        try:
            results.append(media_plan.revise("acme", plan, {"base_version": 1, **body}, USER)["version"])
        except StateError as refused:
            results.append(str(refused))

    workers = [threading.Thread(target=revise, args=(body,)) for body in (
        {"total_budget": 5000}, {"channels": [{"channel": "meta", "assumptions": {"cpm": 999}}]})]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    # 늦은 쪽은 최신 버전을 읽을 때나(먼저 끝난 뒤에 읽었다) 버전 번호를 매기는 잠금 안에서(같이 읽었다) 멈춘다.
    (landed,), (refused,) = [r for r in results if r == 2], [r for r in results if r != 2]
    assert landed == 2 and "가장 최근 버전" in refused
    assert [item["version"] for item in versions.list_versions(acme, plan)] == [1, 2] and open_cards(acme, plan) == [(2, "pending")]

    # 번호를 매기는 잠금 안의 비교 자체: 기대한 번호가 아니면 버전이 생기지 않는다.
    data = versions.read_data(acme, plan, 2)
    assert versions.save_draft(acme, AGENT, artifact_type="media_plan", artifact_id=plan, data=data, expected_version=3)["version"] == 3
    with pytest.raises(StateError, match="가장 최근 버전은 v3 이다"):
        versions.save_draft(acme, AGENT, artifact_type="media_plan", artifact_id=plan, data=data, expected_version=3)
    assert [item["version"] for item in versions.list_versions(acme, plan)] == [1, 2, 3]


def test_a_late_card_for_an_older_version_cannot_replace_the_newest_card(acme, api):
    """앞 요청이 버전을 만들고 카드를 만들기 전에 다음 요청이 끝난 경우: 옛 버전의 카드는 만들어지지 않는다."""
    waiting = waiting_plan(acme)
    plan, _ = plan_of(waiting)
    api.post(f"/artifacts/{plan}/revisions", {"base_version": 1, "total_budget": 20000000})
    api.post(f"/artifacts/{plan}/revisions", {"base_version": 2, "total_budget": 10000000})
    with pytest.raises(StateError, match="더 새로운 버전"):
        cards.create(acme, USER, plan, 2, latest_only=True)
    assert open_cards(acme, plan) == [(3, "pending")]
    assert api.post(f"/artifacts/{plan}/revisions", {"base_version": 2, "total_budget": 1}, status=409)["error"]


def test_a_run_reaching_its_gate_after_a_newer_revision_does_not_replace_that_card(acme, monkeypatch):
    """실행이 v1 을 저장하고 게이트에 닿기 전에 사용자가 표를 고쳐 v2 를 만든 경우: 실행은 v1 의 카드를 만들지 않고 멈춘다."""
    create = cards.create

    def revised_first(workspace, ctx, artifact_id, version, **options):
        # 실행의 게이트가 미디어 플랜의 카드를 만들려는 순간, 사용자의 표 편집이 먼저 끝난다
        if ctx.actor == "agent" and versions.get(workspace, artifact_id, version)["type"] == "media_plan":
            media_plan.revise("acme", artifact_id, {"base_version": 1, "total_budget": 20000000}, USER)
        return create(workspace, ctx, artifact_id, version, **options)

    monkeypatch.setattr(cards, "create", revised_first)
    stopped = waiting_plan(acme)
    (plan,) = [item["artifact_id"] for item in versions.list_versions(acme) if item["type"] == "media_plan" and item["version"] == 2]
    assert (stopped["status"], stopped["reason"]["kind"]) == ("waiting_human", "error") and "더 새로운 버전(v2)" in stopped["reason"]["message"]
    assert open_cards(acme, plan) == [(2, "pending")]


# ---- 표 편집의 입력 ----


def test_a_revision_refuses_repeated_channels_and_numbers_json_cannot_hold(acme, api):
    waiting = waiting_plan(acme)
    plan, _ = plan_of(waiting)
    path = f"/artifacts/{plan}/revisions"
    twice = {"base_version": 1, "channels": [{"channel": "meta", "assumptions": {"cpm": 9000}}, {"channel": "meta", "assumptions": {"cpm": 8000}}]}
    assert "같은 채널이 두 번 있다: meta" in api.post(path, twice, status=400)["error"]
    # 총예산 999,999,999,999.99 × 0.6 ÷ CPM 0.03 × 1000 × 객단가 1,000 = 19,999,999,999,999,666,666.67: JSON 수가 담지 못한다.
    huge = {"base_version": 1, "total_budget": 999999999999.99, "channels": [
        {"channel": "meta", "assumptions": {"cpm": 0.03, "ctr": 1, "cvr": 1, "aov": 1000}}]}
    assert "정확히 담을 수 없다" in str(api.post(path, huge, status=422))
    overflow = {"input": {"currency": "KRW", "channels": [{"channel": "meta", "budget": 10**12, "assumptions": {
        "cpm": {"value": 0.01, "source": "user_input"}, "ctr": {"value": 1, "source": "user_input"},
        "cvr": {"value": 1, "source": "user_input"}, "aov": {"value": 10**12, "source": "user_input"}, "incrementality": None}}]}}
    assert "정확히 담을 수 없다" in str(api.post("/calc/mix.forecast", overflow, status=422))
    assert [item["version"] for item in versions.list_versions(acme, plan)] == [1]
