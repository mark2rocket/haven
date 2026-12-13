"""추적 표 저장 직전의 프로젝트 상태 변경. 잠금 전에 다른 정상 요청을 완료한다."""
import pytest
from conftest import approved_brief
from test_assets import import_batch
from test_content import PRODUCER
from test_runner_engine import ITEMS

from haven_marketing.approvals import cards
from haven_marketing.runner import engine
from haven_marketing.state import versions


def before_first_table(monkeypatch, change):
    save = versions.save_draft

    def interleave(workspace, ctx, **kwargs):
        if kwargs["artifact_type"] == "naming_table":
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
        before_first_table(monkeypatch, lambda: api.post("/artifacts/cr0001/archive"))
    else:
        before_first_table(monkeypatch, lambda: import_batch(api, count=1))
    item = dict(level="ad", tokens={"format": "img", "date": "261215"}, creative_code="cr0001",
                landing_url="https://acme.example/fall", utm_source="meta", utm_medium="paid_social", utm_campaign="fall")
    result = engine.start("tracking.build", "acme", {"items": [item]}, PRODUCER)
    asset = versions.get(acme, "cr0001", 1)
    assert asset["archived"] if change == "archive" else asset["status"] == "in_review"
    assert result["reason"]["kind"] == "check_failed", result
    assert not any(v["type"].endswith("_table") for v in versions.list_versions(acme))


def test_two_first_writers_do_not_create_duplicate_tables(acme, monkeypatch):
    approved_brief(acme)
    def track():
        return engine.start("tracking.build", "acme", {"items": ITEMS}, PRODUCER, origin="routine")

    winner = {}
    before_first_table(monkeypatch, lambda: winner.update(track()))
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
    reply = engine.start("tracking.build", "acme", {"items": ITEMS}, PRODUCER)
    assert reply["reason"]["approval_ids"] == ["apr_zzzz", "apr_aaaa"]
    items = api.get("/inbox", project="acme")["items"]
    assert [item["type"] for item in items] == ["naming_table", "utm_table"]
    assert [card["id"] for card in cards.open_cards(acme)] == reply["reason"]["approval_ids"]
