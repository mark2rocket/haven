"""추적 표 저장 직전의 프로젝트 상태 변경. 잠금 전에 다른 정상 요청을 완료한다."""
import pytest
from conftest import approved_brief, before_save_write
from test_assets import import_batch
from test_runner_engine import ITEMS, PERFORMANCE_AGENT

from haven_marketing.approvals import cards
from haven_marketing.runner import engine
from haven_marketing.state import versions


def before_table_save(monkeypatch, change, table="naming_table"):
    save = versions.save_draft

    def interleave(workspace, ctx, **kwargs):
        if kwargs["artifact_type"] == table:
            monkeypatch.setattr(versions, "save_draft", save)
            change()
        return save(workspace, ctx, **kwargs)

    monkeypatch.setattr(versions, "save_draft", interleave)


@pytest.mark.parametrize("change", ["first_import", "archive"])
def test_linked_asset_must_still_be_usable_at_save(acme, api, monkeypatch, change):
    approved_brief(acme)
    if change == "archive":
        card = import_batch(api, count=1)["reason"]["approval_ids"][0]
        api.post(f"/approvals/{card}/approve")
        before_table_save(monkeypatch, lambda: api.post("/artifacts/cr0001/archive"))
    else:
        before_table_save(monkeypatch, lambda: import_batch(api, count=1))
    item = dict(level="ad", tokens={"format": "img", "date": "261215"}, creative_code="cr0001",
                landing_url="https://acme.example/fall", utm_source="meta", utm_medium="paid_social", utm_campaign="fall")
    result = engine.start("tracking.build", "acme", {"items": [item]}, PERFORMANCE_AGENT)
    asset = versions.get(acme, "cr0001", 1)
    assert asset["archived"] if change == "archive" else asset["status"] == "in_review"
    assert result["reason"]["kind"] == "check_failed", result
    assert not any(v["type"].endswith("_table") for v in versions.list_versions(acme))


def test_two_first_writers_do_not_create_duplicate_tables(acme, monkeypatch):
    approved_brief(acme)
    def track():
        return engine.start("tracking.build", "acme", {"items": ITEMS}, PERFORMANCE_AGENT, origin="routine")

    winner = {}
    before_table_save(monkeypatch, lambda: winner.update(track()))
    delayed = track()
    ids = winner["reason"]["approval_ids"]
    assert len(ids) == 2 and {c["id"] for c in cards.open_cards(acme)} == set(ids)
    assert sorted(v["type"] for v in versions.list_versions(acme)) == ["brief", "naming_table", "utm_table"]
    assert delayed["reason"]["kind"] == "check_failed" or delayed["reason"]["approval_ids"] == ids
    assert track()["reason"]["approval_ids"] == ids


def test_tracking_inbox_follows_creation_order_when_timestamps_tie(acme, api, monkeypatch):
    approved_brief(acme)
    ids = iter(["apr_zzzz", "apr_aaaa"])
    monkeypatch.setattr(cards, "new_id", lambda _: next(ids))
    reply = engine.start("tracking.build", "acme", {"items": ITEMS}, PERFORMANCE_AGENT)
    assert reply["reason"]["approval_ids"] == ["apr_zzzz", "apr_aaaa"]
    items = api.get("/inbox", project="acme")["items"]
    assert [item["type"] for item in items] == ["naming_table", "utm_table"]
    assert [card["id"] for card in cards.open_cards(acme)] == reply["reason"]["approval_ids"]


@pytest.mark.parametrize("state", ["new", "pending", "approved"])
@pytest.mark.parametrize("table", ["naming_table", "utm_table"])
def test_tracking_keeps_the_contract_used_to_compose_each_table(acme, api, monkeypatch, state, table):
    approved_brief(acme)
    asset = import_batch(api, count=1)["reason"]["approval_ids"][0]
    api.post(f"/approvals/{asset}/approve")
    item = dict(level="ad", tokens={"format": "img", "date": "261215"}, creative_code="cr0001",
                landing_url="https://acme.example/fall", utm_source="meta", utm_medium="paid_social", utm_campaign="fall")

    def track():
        return engine.start("tracking.build", "acme", {"items": [item]}, PERFORMANCE_AGENT)

    if state != "new":
        first = track()
        if state == "approved":
            for key in first["reason"]["approval_ids"]:
                api.post(f"/approvals/{key}/approve")
    before = cards.open_cards(acme)
    changed = {}

    def change():
        changed.update(api.put("/contracts/naming_rules", {"content": {"separator": "-"}}, project="acme"))

    if state == "new":
        before_table_save(monkeypatch, change, table)
    else:
        before_save_write(monkeypatch, change, number=1 if table == "naming_table" else 2)

    late = track()
    assert changed["version"] == 1
    assert late["status"] == "waiting_human"
    assert late["reason"]["kind"] == "check_failed" and "계약" in late["reason"]["message"]
    assert cards.open_cards(acme) == before
    tables = [v for v in versions.list_versions(acme) if v["type"].endswith("_table")]
    expected = ["naming_table", "utm_table"]
    if state == "new":
        expected = [] if table == "naming_table" else ["naming_table"]
    assert sorted(v["type"] for v in tables) == expected
    for v in tables:
        saved = versions.read_data(acme, v["artifact_id"], v["version"])
        assert saved["contract_versions"]["naming_rules"]["project"] is None
        row = saved["rows"][0]
        assert row.get("name", row.get("utm_content")) == "cr0001_img_261215"

    fresh = track()
    assert fresh["reason"]["kind"] == "approval"
    for key in fresh["reason"]["approval_ids"]:
        card = cards.get(acme, key)
        saved = versions.read_data(acme, card["artifact_id"], card["version"])
        assert saved["contract_versions"]["naming_rules"]["project"] == changed["version"]
        row = saved["rows"][0]
        assert row.get("name", row.get("utm_content")) == "cr0001-img-261215"
