"""묶음 카드 저장과 실행 기록 사이에서 끊긴 게이트 복구."""
import pytest
from planning import approved_strategy
from test_assets import import_batch, upload
from test_content import FIXTURES, PRODUCER, produce
from test_content_versions import newer_import

from haven_marketing.approvals import cards
from haven_marketing.runner import engine
from haven_marketing.state import images, versions
from haven_marketing.state.workspace import Ctx, StateError


def interrupted_batch(api, monkeypatch, book="asset.import"):
    create = cards.create_batch
    saved = {}

    def stop_after_commit(workspace, ctx, items, **options):
        saved.update(create(workspace, ctx, items, **options), run_id=ctx.run_id)
        raise RuntimeError("게이트 기록 전 중단")

    with monkeypatch.context() as patch:
        patch.setattr(cards, "create_batch", stop_after_commit)
        with pytest.raises(RuntimeError, match="기록 전 중단"):
            args = {"source_ids": [upload(api)] * 3} if book == "asset.import" else {"source_id": upload(api)}
            engine.start(book, "acme", args, PRODUCER)
    return saved["run_id"], saved["cards"]


@pytest.mark.parametrize("newer", [True, False])
def test_recovery_never_reopens_rejected_asset(acme, api, monkeypatch, newer):
    run, (a, b, c) = interrupted_batch(api, monkeypatch)
    api.post(f"/approvals/{b['id']}/request-changes", {"comment": "다른 사진"})
    if newer:
        newer_import(acme, c["artifact_id"])
    before = cards.open_cards(acme)
    result = engine.next_step("acme", run, PRODUCER)
    assert all(card["artifact_id"] != b["artifact_id"] for card in cards.open_cards(acme))
    api.post(f"/approvals/{b['id']}/approve", status=409)
    assert result["reason"]["kind"] == "error"
    assert cards.open_cards(acme) == before
    assert cards.get(acme, a["id"])["status"] == "pending"
    assert cards.get(acme, b["id"])["status"] == "rejected"
    with pytest.raises(StateError, match="수정 요청"):
        cards.create(acme, Ctx(actor="user"), b["artifact_id"], 1)


def test_recovery_reuses_original_batch_after_partial_approval(acme, api, monkeypatch):
    run, (a, b, c) = interrupted_batch(api, monkeypatch)
    api.post(f"/approvals/{a['id']}/approve")
    result = engine.next_step("acme", run, PRODUCER)
    assert result["reason"]["approval_ids"] == [b["id"], c["id"]]
    assert {card["batch_id"] for card in cards.open_cards(acme)} == {a["batch_id"]}


@pytest.mark.parametrize("approved", [False, True])
def test_recovery_checks_latest_even_for_an_existing_card(acme, api, monkeypatch, approved):
    run, (a, _, _) = interrupted_batch(api, monkeypatch)
    if approved:
        api.post(f"/approvals/{a['id']}/approve")
    key = a["artifact_id"]
    data = versions.read_data(acme, key, 1)
    versions.save_draft(acme, Ctx(actor="user"), artifact_id=key, artifact_type="asset", origin_kind="imported",
                        data=data, attachments={"image.png": images.read_source("acme", data["source_id"])})
    before = cards.open_cards(acme)
    result = engine.next_step("acme", run, PRODUCER)
    assert result["reason"]["kind"] == "error" and "v2" in result["reason"]["message"]
    assert cards.open_cards(acme) == before


def test_existing_batches_cannot_be_combined(acme, api):
    items = [import_batch(api, count=1)["reason"]["artifact_ids"][0] for _ in range(2)]
    before = cards.open_cards(acme)
    with pytest.raises(StateError, match="서로 다른 묶음"):
        cards.create_batch(acme, Ctx(actor="user"), [(key, 1) for key in items])
    assert cards.open_cards(acme) == before


def test_recovery_after_all_approvals_finishes_without_new_cards(acme, api, monkeypatch):
    run, batch = interrupted_batch(api, monkeypatch)
    api.post(f"/approvals/batch/{batch[0]['batch_id']}/approve", {"approval_ids": [c["id"] for c in batch]})
    assert engine.next_step("acme", run, PRODUCER)["status"] == "succeeded"
    assert cards.open_cards(acme) == []


def test_recovery_keeps_drifted_cards_and_blocks_normal_approval(acme, api, monkeypatch):
    approved_strategy(acme)
    produce(acme, "content.plan")
    copy_id = produce(acme, "copy.write")
    produce(acme, "creative.brief")
    api.put("/contracts/brand_kit", {"content": {}}, project="acme")
    run, batch = interrupted_batch(api, monkeypatch, "asset.compose")
    first = FIXTURES["copy.write/write"]["variants"][0]
    monkeypatch.setitem(first["hook"], "text", "새로운 출발")
    produce(acme, "copy.write", artifact_id=copy_id)

    result = engine.next_step("acme", run, PRODUCER)
    assert result["reason"]["approval_ids"] == [c["id"] for c in batch]
    assert {c["status"] for c in cards.open_cards(acme)} == {"drifted"}
    api.post(f"/approvals/{batch[0]['id']}/approve", status=409)
