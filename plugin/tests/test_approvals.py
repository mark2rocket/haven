"""승인 카드(부록 C.3): drift 판정, 산출물당 대기 카드 1장, 묶음 승인, 승인된 버전의 불변(AC3)."""
from __future__ import annotations

import json

import pytest
from conftest import COMMON, brief_data, delete_index, dump_index, naming_data

from haven_marketing.approvals import cards, drift
from haven_marketing.state import hashing, index, layout, versions
from haven_marketing.state.workspace import Ctx, StateError, Workspace

AGENT = Ctx(actor="agent", agent="haven-planner", run_id="run_1")
USER = Ctx(actor="user")


def submit(acme, artifact_type: str, data: dict, *, artifact_id: str | None = None, deps=(), title="산출물", ctx=AGENT) -> tuple[str, int, dict]:
    """저장 → 검사 통과 → 승인 카드. (산출물 ID, 버전, 카드)를 돌려준다."""
    saved = versions.save_draft(acme, ctx, artifact_type=artifact_type, title=title, artifact_id=artifact_id, data=data, deps=deps)
    versions.mark_checked(acme, ctx, saved["artifact_id"], saved["version"])
    return saved["artifact_id"], saved["version"], cards.create(acme, ctx, saved["artifact_id"], saved["version"])


def approved_brief(acme, artifact_id: str | None = None, **changes) -> str:
    artifact_id, _, card = submit(acme, "brief", brief_data(**changes), artifact_id=artifact_id, title="가을 브리프")
    assert cards.approve(acme, USER, card["id"])["status"] == "approved"
    return artifact_id


def strategy_on(acme, brief: str, **kwargs) -> tuple[str, int, dict]:
    return submit(acme, "strategy", {**COMMON, "positioning": "가성비"}, deps=[f"{brief}#/budget/amount", f"{brief}#/market"],
                  title="전략", **kwargs)


def status(acme, artifact_id: str, version: int) -> str:
    return versions.get(acme, artifact_id, version)["status"]


def open_cards_of(acme, artifact_id: str) -> list[dict]:
    return [card for card in cards.open_cards(acme) if card["artifact_id"] == artifact_id]


def test_a_card_puts_a_checked_gate_version_in_review_and_records_its_basis(acme, loose_types):
    brief = approved_brief(acme)
    strategy, version, card = strategy_on(acme, brief, ctx=Ctx(actor="agent", agent="haven-planner", origin="routine"))
    assert (card["status"], card["origin"], card["batch_id"], card["resolved_at"]) == ("pending", "routine", None, None)
    assert card["deps_hash_map"] == versions.get(acme, strategy, version)["deps_hash_map"] == {
        f"{brief}#/budget/amount": hashing.json_hash(30000000), f"{brief}#/market": hashing.json_hash("KR"),
    }
    assert status(acme, strategy, version) == "in_review"
    assert [event["action"] for event in card["events"]] == ["artifact.status_changed", "approval.created"]


def test_cards_are_only_for_checked_versions_of_gate_types(acme, loose_types):
    draft = versions.save_draft(acme, AGENT, artifact_type="brief", title="브리프", data=brief_data())
    with pytest.raises(StateError, match="draft 상태라"):
        cards.create(acme, AGENT, draft["artifact_id"], 1)
    research = versions.save_draft(acme, AGENT, artifact_type="content_plan", title="조사", data={**COMMON})
    versions.mark_checked(acme, AGENT, research["artifact_id"], 1)
    with pytest.raises(StateError, match="승인 게이트가 없다"):
        cards.create(acme, AGENT, research["artifact_id"], 1)
    versions.mark_checked(acme, AGENT, draft["artifact_id"], 1)
    cards.create(acme, AGENT, draft["artifact_id"], 1)
    with pytest.raises(StateError, match="in_review 상태라"):  # 같은 버전에 카드를 또 만들 수 없다
        cards.create(acme, AGENT, draft["artifact_id"], 1)
    with pytest.raises(StateError, match="없는 승인 카드"):
        cards.approve(acme, USER, "apr_missing")
    assert len(cards.open_cards(acme)) == 1


def test_approval_makes_the_version_effective_and_supersedes_the_older_one(acme):
    brief = approved_brief(acme)
    assert versions.get(acme, brief)["version"] == 1
    approved_brief(acme, artifact_id=brief, constraints=[])
    found = [(item["version"], item["status"], item["effective"]) for item in versions.list_versions(acme, brief)]
    assert found == [(1, "superseded", False), (2, "approved", True)]


def test_requesting_changes_needs_a_comment_and_returns_the_version_to_checked(acme):
    brief, version, card = submit(acme, "brief", brief_data())
    with pytest.raises(StateError, match="코멘트"):
        cards.request_changes(acme, USER, card["id"], "  ")
    cards.request_changes(acme, USER, card["id"], "예산을 다시 확인해 주세요")
    rejected = cards.get(acme, card["id"])
    assert (rejected["status"], rejected["comment"]) == ("rejected", "예산을 다시 확인해 주세요")
    assert rejected["resolved_at"] is not None and status(acme, brief, version) == "checked"
    for act in (lambda: cards.approve(acme, USER, card["id"]), lambda: cards.request_changes(acme, USER, card["id"], "또"),
                lambda: cards.approve_as_is(acme, USER, card["id"])):
        with pytest.raises(StateError, match="rejected 상태라"):
            act()


def test_a_new_card_for_the_same_artifact_supersedes_the_one_that_was_waiting(acme):
    brief, _, first = submit(acme, "brief", brief_data())
    _, _, second = submit(acme, "brief", brief_data(constraints=[]), artifact_id=brief)
    assert cards.get(acme, first["id"])["status"] == "superseded"
    assert [card["id"] for card in open_cards_of(acme, brief)] == [second["id"]]
    assert status(acme, brief, 1) == "checked"  # 카드를 잃은 버전은 검토 중이 아니다. 새 유효 버전이 생기면 대체됨이 된다
    cards.approve(acme, USER, second["id"])
    assert (status(acme, brief, 1), status(acme, brief, 2)) == ("superseded", "approved")
    with pytest.raises(StateError, match="superseded 상태라"):
        cards.approve(acme, USER, first["id"])


def test_when_the_upstream_effective_version_changes_a_waiting_card_drifts_and_shows_the_difference(acme, loose_types):
    """AC3: 상위 유효 버전이 바뀌면 대기 카드가 drifted 가 되고 차이가 보인다."""
    brief = approved_brief(acme)
    strategy, version, card = strategy_on(acme, brief)

    approved_brief(acme, artifact_id=brief, budget={"amount": 50000000, "currency": "KRW"})  # 예산이 바뀐 브리프 v2 승인

    drifted = cards.get(acme, card["id"])
    found = versions.get(acme, strategy, version)
    assert (drifted["status"], drifted["resolved_at"]) == ("drifted", None)  # 아직 사람을 기다린다
    assert (found["status"], found["stale"], found["stale_reason"]) == ("checked", True, [f"upstream:{brief}#/budget/amount"])
    assert [item["id"] for item in open_cards_of(acme, strategy)] == [card["id"]]
    assert drift.diff(acme, card["id"]) == [{
        "key": f"{brief}#/budget/amount", "artifact_id": brief, "pointer": "/budget/amount",
        "before_version": 1, "before": 30000000, "after_version": 2, "after": 50000000,
    }]
    for act in (lambda: cards.approve(acme, USER, card["id"]), lambda: cards.request_changes(acme, USER, card["id"], "고쳐 주세요")):
        with pytest.raises(StateError, match="drifted 상태라"):
            act()


def test_a_changed_upstream_version_with_the_same_referenced_fields_leaves_the_card_waiting(acme, loose_types):
    brief = approved_brief(acme)
    strategy, version, card = strategy_on(acme, brief)
    approved_brief(acme, artifact_id=brief, constraints=["경쟁사 언급 금지"])  # 전략이 읽지 않은 필드만 바뀌었다
    assert cards.get(acme, card["id"])["status"] == "pending"
    found = versions.get(acme, strategy, version)
    assert (found["status"], found["stale"]) == ("in_review", False)
    assert drift.diff(acme, card["id"]) == []
    assert cards.approve(acme, USER, card["id"])["status"] == "approved"


def test_approving_as_is_records_the_new_basis_and_clears_stale(acme, loose_types):
    brief = approved_brief(acme)
    strategy, version, card = strategy_on(acme, brief)
    with pytest.raises(StateError, match="pending 상태라"):  # 그대로 승인은 drifted 카드에만 있다
        cards.approve_as_is(acme, USER, card["id"])
    approved_brief(acme, artifact_id=brief, budget={"amount": 50000000, "currency": "KRW"})

    result = cards.approve_as_is(acme, USER, card["id"])

    new_basis = {f"{brief}#/budget/amount": hashing.json_hash(50000000), f"{brief}#/market": hashing.json_hash("KR")}
    found = versions.get(acme, strategy, version)
    assert cards.get(acme, card["id"])["status"] == "approved" and cards.get(acme, card["id"])["deps_hash_map"] == new_basis
    assert (found["status"], found["effective"], found["stale"], found["deps_hash_map"]) == ("approved", True, False, new_basis)
    resolved = next(event for event in result["events"] if event["action"] == "approval.resolved")
    assert (resolved["actor"], resolved["detail"]["event"], resolved["hashes"]["deps_hash_map"]) == ("user", "approve_as_is", new_basis)
    assert open_cards_of(acme, strategy) == [] and drift.diff(acme, card["id"]) == []


def test_rebuilding_after_a_drift_replaces_the_drifted_card(acme, loose_types):
    brief = approved_brief(acme)
    strategy, _, old = strategy_on(acme, brief)
    approved_brief(acme, artifact_id=brief, budget={"amount": 50000000, "currency": "KRW"})
    _, version, new = strategy_on(acme, brief, artifact_id=strategy)  # 다시 만들기: 새 버전, 새 카드
    assert cards.get(acme, old["id"])["status"] == "superseded"
    assert [card["id"] for card in open_cards_of(acme, strategy)] == [new["id"]]
    assert versions.get(acme, strategy, 1)["stale"] is False  # 새 버전을 만들면 꺼진다
    assert cards.approve(acme, USER, new["id"])["status"] == "approved"
    assert (status(acme, strategy, 1), status(acme, strategy, version)) == ("superseded", "approved")


def test_a_card_made_after_the_upstream_already_changed_drifts_at_once(acme, loose_types):
    brief = approved_brief(acme)
    saved = versions.save_draft(acme, AGENT, artifact_type="strategy", title="전략", data={**COMMON}, deps=[f"{brief}#/market", f"{brief}#/budget/amount"])
    versions.mark_checked(acme, AGENT, saved["artifact_id"], 1)
    approved_brief(acme, artifact_id=brief, budget={"amount": 1000, "currency": "KRW"})
    assert versions.get(acme, saved["artifact_id"], 1)["stale"] is True  # 카드가 없어도 근거 낡음은 켜진다
    card = cards.create(acme, AGENT, saved["artifact_id"], 1)
    assert card["status"] == "drifted" and status(acme, saved["artifact_id"], 1) == "checked"


def test_the_basis_is_checked_again_when_approve_is_pressed(acme, loose_types):
    brief = approved_brief(acme)
    strategy, version, card = strategy_on(acme, brief)
    # 연쇄 효과 없이 상위의 유효 버전만 바뀐 상황을 만든다(끊긴 쓰기 등으로 카드가 뒤처진 경우).
    saved = versions.save_draft(acme, AGENT, artifact_type="brief", artifact_id=brief, data=brief_data(market="KR", budget={"amount": 7, "currency": "KRW"}))
    with Workspace("acme").write(USER) as tx:
        for from_, to, cause in (("draft", "checked", "checks_passed"), ("checked", "in_review", "card_created"),
                                 ("in_review", "approved", "approved")):
            tx.emit("artifact.status_changed", {"kind": "artifact", "id": brief, "version": saved["version"]},
                    detail={"from": from_, "to": to, "cause": cause})
    assert cards.get(acme, card["id"])["status"] == "pending"

    result = cards.approve(acme, USER, card["id"])

    assert (result["status"], result["changed"]) == ("drifted", [f"{brief}#/budget/amount"])
    assert cards.get(acme, card["id"])["status"] == "drifted" and status(acme, strategy, version) == "checked"


def make_assets(acme, count: int) -> list[tuple[str, int]]:
    items = []
    for number in range(1, count + 1):
        saved = versions.save_draft(acme, AGENT, artifact_type="asset", artifact_id=f"cr{number:04d}", title=f"배너 {number}", data={**COMMON})
        versions.mark_checked(acme, AGENT, saved["artifact_id"], 1)
        items.append((saved["artifact_id"], 1))
    return items


def test_a_batch_is_one_card_row_per_asset_and_can_be_approved_in_part(acme, loose_types):
    items = make_assets(acme, 4)
    batch = cards.create_batch(acme, Ctx(actor="agent", agent="haven-producer", origin="routine"), items)
    ids = [card["id"] for card in batch["cards"]]
    assert len(set(ids)) == 4 and {card["batch_id"] for card in batch["cards"]} == {batch["batch_id"]}
    assert {card["origin"] for card in batch["cards"]} == {"routine"}

    result = cards.approve_batch(acme, USER, batch["batch_id"], ids[:2])

    assert [item["status"] for item in result["results"]] == ["approved", "approved"]
    assert [cards.get(acme, approval_id)["status"] for approval_id in ids] == ["approved", "approved", "pending", "pending"]
    assert [status(acme, artifact_id, 1) for artifact_id, _ in items] == ["approved", "approved", "in_review", "in_review"]
    cards.request_changes(acme, USER, ids[2], "로고가 잘렸어요")  # 일부에 수정 요청
    assert [card["id"] for card in cards.open_cards(acme)] == [ids[3]]


def test_a_batch_refuses_cards_that_are_not_its_own_and_changes_nothing(acme, loose_types):
    items = make_assets(acme, 2)
    batch = cards.create_batch(acme, AGENT, items)
    _, _, stranger = submit(acme, "brief", brief_data())
    with pytest.raises(StateError, match="묶음 .* 의 카드가 아니다"):
        cards.approve_batch(acme, USER, batch["batch_id"], [batch["cards"][0]["id"], stranger["id"]])
    with pytest.raises(StateError):
        cards.approve_batch(acme, USER, batch["batch_id"], [])
    with pytest.raises(StateError, match="서로 다른 산출물"):
        cards.create_batch(acme, AGENT, [items[0], items[0]])
    assert [card["status"] for card in cards.open_cards(acme)] == ["pending", "pending", "pending"]


def test_one_artifact_never_has_two_waiting_cards(acme, loose_types):
    """AC3: 같은 산출물의 대기 카드는 항상 1장이다. 카드가 생기고 바뀌는 모든 순간에 센다."""
    brief = approved_brief(acme)
    strategy = None

    def waiting() -> list[int]:
        with acme.read() as db:
            return [row[0] for row in db.execute(
                "SELECT COUNT(*) FROM approval WHERE project_id='acme' AND status IN ('pending', 'drifted') GROUP BY artifact_id")]

    for round_ in range(3):
        strategy, _, card = strategy_on(acme, brief, artifact_id=strategy)  # 새 버전의 카드
        assert max(waiting()) == 1
        strategy_on(acme, brief, artifact_id=strategy)  # 처리하기 전에 또 새 버전
        assert max(waiting()) == 1
        approved_brief(acme, artifact_id=brief, budget={"amount": 1000 + round_, "currency": "KRW"})  # 근거 변경
        assert max(waiting()) == 1 and len(open_cards_of(acme, strategy)) == 1
        assert open_cards_of(acme, strategy)[0]["status"] == "drifted"
    cards.approve_as_is(acme, USER, open_cards_of(acme, strategy)[0]["id"])
    assert waiting() == []


def test_an_approved_version_keeps_the_same_bytes_and_hash_afterwards(acme, loose_types):
    """AC3: 승인된 버전의 파일 해시가 이후에도 같다."""
    brief = approved_brief(acme)
    folder = layout.version_dir("acme", "brief", brief, 1)
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    recorded = versions.get(acme, brief, 1)["content_hash"]
    assert recorded == hashing.json_hash(json.loads(before["data.json"]), None)

    strategy, _, card = strategy_on(acme, brief)
    approved_brief(acme, artifact_id=brief, budget={"amount": 50000000, "currency": "KRW"})  # 대체됨
    cards.approve_as_is(acme, USER, card["id"])
    versions.mark_read(acme, USER, brief, 1)
    versions.set_archived(acme, USER, brief)
    index.reindex()

    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    assert versions.get(acme, brief, 1)["content_hash"] == recorded and versions.get(acme, brief, 1)["status"] == "superseded"
    assert versions.verify(acme) == []


def test_replaying_the_log_restores_cards_exactly(acme, loose_types):
    brief = approved_brief(acme)
    strategy, _, card = strategy_on(acme, brief)
    approved_brief(acme, artifact_id=brief, budget={"amount": 50000000, "currency": "KRW"})
    cards.approve_as_is(acme, USER, card["id"])
    _, _, rejected = submit(acme, "brief", brief_data(constraints=[]), artifact_id=brief)
    cards.request_changes(acme, USER, rejected["id"], "제약을 지우지 마세요")
    submit(acme, "brief", brief_data(), artifact_id=brief)
    submit(acme, "brief", brief_data(), artifact_id=brief)  # 기다리던 카드를 대체한다
    batch = cards.create_batch(acme, AGENT, make_assets(acme, 3))
    cards.approve_batch(acme, USER, batch["batch_id"], [batch["cards"][0]["id"]])
    live = dump_index()
    assert {row[5] for row in live["approval"]} == {"approved", "rejected", "superseded", "pending"}
    delete_index()
    index.reindex()
    assert dump_index() == live


def test_a_batch_survives_one_approval_drifting_a_later_card_of_the_same_batch(acme):
    """발견 1: 묶음 안에서 앞 카드의 승인이 뒤 카드의 근거를 바꾸면, 뒤 카드만 drifted 가 되고 묶음은 반영된다."""
    brief = approved_brief(acme)
    saved = versions.save_draft(acme, AGENT, artifact_type="brief", artifact_id=brief, data=brief_data(
        budget={"amount": 77000000, "currency": "KRW"}))
    versions.mark_checked(acme, AGENT, brief, saved["version"])
    table = versions.save_draft(acme, AGENT, artifact_type="naming_table", title="네이밍 표", data=naming_data(brief_id=brief),
                                deps=[f"{brief}#/budget/amount"])
    versions.mark_checked(acme, AGENT, table["artifact_id"], 1)
    batch = cards.create_batch(acme, AGENT, [(brief, saved["version"]), (table["artifact_id"], 1)])
    ids = [card["id"] for card in batch["cards"]]

    result = cards.approve_batch(acme, USER, batch["batch_id"], ids)

    assert [(item["status"], item["changed"]) for item in result["results"]] == [
        ("approved", []), ("drifted", [f"{brief}#/budget/amount"])]
    assert [cards.get(acme, approval_id)["status"] for approval_id in ids] == ["approved", "drifted"]
    assert status(acme, brief, saved["version"]) == "approved" and status(acme, table["artifact_id"], 1) == "checked"
    assert versions.get(acme, table["artifact_id"], 1)["stale"] is True


@pytest.mark.parametrize("ctx", [AGENT, Ctx(actor="system")], ids=["agent", "system"])
def test_only_a_person_can_decide_a_card(acme, loose_types, ctx):
    """발견 10: 승인·수정 요청·그대로 승인은 사람(actor=user)만 한다. 에이전트·시스템의 호출과 줄은 코어가 거부한다."""
    brief = approved_brief(acme)
    strategy, version, card = strategy_on(acme, brief)
    batch = cards.create_batch(acme, AGENT, make_assets(acme, 1))
    log_before = layout.state_log_file("acme").read_bytes()

    for act in (lambda: cards.approve(acme, ctx, card["id"]), lambda: cards.request_changes(acme, ctx, card["id"], "다시"),
                lambda: cards.approve_as_is(acme, ctx, card["id"]),
                lambda: cards.approve_batch(acme, ctx, batch["batch_id"], [batch["cards"][0]["id"]])):
        with pytest.raises(StateError, match="사람만"):
            act()
    # 승인 함수를 거치지 않고 줄을 직접 내도 같다.
    with pytest.raises(StateError, match="사람만"), acme.write(ctx) as tx:
        tx.emit("approval.resolved", {"kind": "approval", "id": card["id"]},
                detail={"status": "approved", "event": "approve", "comment": None})
    with pytest.raises(StateError, match="사람만"), acme.write(ctx) as tx:
        tx.emit("artifact.status_changed", {"kind": "artifact", "id": strategy, "version": version},
                detail={"from": "in_review", "to": "approved", "cause": "approved"})

    assert cards.get(acme, card["id"])["status"] == "pending" and status(acme, strategy, version) == "in_review"
    assert layout.state_log_file("acme").read_bytes() == log_before
    assert cards.approve(acme, USER, card["id"])["status"] == "approved"


def test_a_version_whose_card_was_replaced_is_not_stuck_in_review(acme):
    """사소 11: 새 카드가 이전 카드를 대체하면 이전 버전은 checked 로 돌아간다. 새 카드가 반려돼도 이전 버전에 다시 카드를 만들 수 있다."""
    brief, _, first = submit(acme, "brief", brief_data())
    _, _, second = submit(acme, "brief", brief_data(constraints=[]), artifact_id=brief)
    cards.request_changes(acme, USER, second["id"], "제약을 지우지 마세요")
    assert (status(acme, brief, 1), status(acme, brief, 2)) == ("checked", "checked")

    again = cards.create(acme, AGENT, brief, 1)

    assert again["status"] == "pending" and status(acme, brief, 1) == "in_review"
    assert cards.approve(acme, USER, again["id"])["status"] == "approved"
    assert versions.get(acme, brief)["version"] == 1
