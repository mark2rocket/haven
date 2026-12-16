"""M3 공용 저장·승인 경계에 콘텐츠 실행을 연결한 회귀 검사."""
import pytest
from conftest import approved_brief, before_save_write, brief_data
from planning import approved_strategy
from test_assets import import_batch, upload
from test_content import FIXTURES, CONTENT_AGENT, produce

from haven_marketing.approvals import cards
from haven_marketing.runner import controls, engine
from haven_marketing.state import images, versions
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")


def test_copy_count_has_to_come_from_the_user_at_start_and_resume(acme):
    approved_strategy(acme)
    produce(acme, "content.plan")
    for caller in (CONTENT_AGENT, engine.Caller(actor="system")):
        with pytest.raises(engine.RunError, match="count"):
            engine.start("copy.write", "acme", {"count": 1}, caller)
    stuck = engine.start("copy.write", "acme", {"plan_id": "missing"}, CONTENT_AGENT)
    with pytest.raises(engine.RunError, match="count"):
        controls.resume("acme", stuck["run_id"], args={"count": 1}, caller=CONTENT_AGENT)
    reply = controls.resume("acme", stuck["run_id"], args={"count": 1})
    assert reply["schema"]["properties"]["variants"]["maxItems"] == 1


def test_two_writers_cannot_revise_the_same_copy_from_one_version(acme):
    approved_strategy(acme)
    produce(acme, "content.plan")
    key = produce(acme, "copy.write")
    slow = engine.start("copy.write", "acme", {"artifact_id": key}, CONTENT_AGENT)
    assert produce(acme, "copy.write", artifact_id=key) == key
    result = engine.submit("acme", slow["run_id"], FIXTURES["copy.write/write"], CONTENT_AGENT)
    assert result["status"] != "succeeded"
    assert [v["version"] for v in versions.list_versions(acme, key)] == [1, 2]


def newer_import(workspace, key):
    data = versions.read_data(workspace, key, 1)
    versions.save_draft(workspace, USER, artifact_id=key, artifact_type="asset", origin_kind="imported",
                        data=data, attachments={"image.png": images.read_source("acme", data["source_id"])})
    versions.mark_checked(workspace, USER, key, 2)
    cards.create(workspace, USER, key, 2, latest_only=True)


def test_newer_asset_between_save_and_gate_leaves_no_partial_batch(acme, api, monkeypatch):
    create = cards.create_batch

    def late(workspace, ctx, items, **options):
        newer_import(workspace, items[-1][0])
        return create(workspace, ctx, items, **options)

    monkeypatch.setattr(cards, "create_batch", late)
    stopped = import_batch(api)
    assert stopped["reason"]["kind"] == "error" and "v2" in stopped["reason"]["message"]
    assert [(c["artifact_id"], c["version"]) for c in cards.open_cards(acme)] == [("cr0002", 2)]
    assert versions.get(acme, "cr0001", 1)["status"] == "checked"


def test_late_asset_revision_cannot_displace_a_newer_card(acme, api, board):
    batch = import_batch(api, count=1)
    card = batch["reason"]["approval_ids"][0]
    api.post(f"/approvals/{card}/request-changes", {"comment": "사진을 바꾼다"})
    newer_import(acme, "cr0001")
    args = {"source_ids": [upload(api, size=(1080, 1350))]}
    stopped = api.post(f"/runs/{batch['run_id']}/resume", {"args": args})
    assert stopped["reason"]["kind"] == "check_failed"
    assert [c["version"] for c in cards.open_cards(acme)] == [2]
    assert [v["version"] for v in versions.list_versions(acme)] == [1, 2]


def test_tracking_uses_original_brief_hash_if_approval_races_save(acme, monkeypatch):
    brief = approved_brief(acme)
    _, basis = versions.read_fields(acme, brief, 1, ["/goal", "/period"])
    save = versions.save_draft
    drafts = []

    def late(workspace, ctx, **kwargs):
        if kwargs["artifact_type"] == "naming_table":
            data = brief_data(goal={"statement": "이용자를 늘린다", "kpi": "신규 가입"})
            save(acme, USER, artifact_type="brief", artifact_id=brief, data=data)
            versions.mark_checked(acme, USER, brief, 2)
            cards.approve(acme, USER, cards.create(acme, USER, brief, 2)["id"])
        saved = save(workspace, ctx, **kwargs)
        if kwargs["artifact_type"] == "naming_table":
            drafts.append(versions.get(workspace, saved["artifact_id"], saved["version"]))
        return saved

    monkeypatch.setattr(versions, "save_draft", late)
    item = dict(level="campaign", tokens=dict(brand="acme", channel="meta", objective="conv", date="261215"))
    result = engine.start("tracking.build", "acme", {"items": [item]}, CONTENT_AGENT)
    assert drafts[0]["stale_reason"] == [f"upstream:{brief}#/goal"]
    card = cards.get(acme, result["reason"]["approval_ids"][0])
    assert card["status"] == "drifted" and card["deps_hash_map"] == basis


@pytest.mark.parametrize("boundary", ["save_draft", "mark_checked"])
def test_brief_cannot_become_effective_after_selected_copy_changes(acme, api, monkeypatch, boundary):
    approved_strategy(acme)
    produce(acme, "content.plan")
    copy_id = produce(acme, "copy.write")
    run = engine.start("creative.brief", "acme", {}, CONTENT_AGENT)
    engine.submit("acme", run["run_id"], FIXTURES["creative.brief/direction"], CONTENT_AGENT)
    original = getattr(versions, boundary)

    def revise_before_lock(workspace, ctx, *args, **kwargs):
        if ctx.run_id == run["run_id"]:
            edit = engine.start("copy.write", "acme", {"artifact_id": copy_id}, CONTENT_AGENT)
            first, second = FIXTURES["copy.write/write"]["variants"]
            variant = dict(first, hook={"text": "새로운 첫걸음", "evidence_ids": []})
            changed = dict(variants=[variant, second], selected=0)
            assert engine.submit("acme", edit["run_id"], changed, CONTENT_AGENT)["status"] == "succeeded"
        return original(workspace, ctx, *args, **kwargs)

    monkeypatch.setattr(versions, boundary, revise_before_lock)
    result = engine.submit("acme", run["run_id"], FIXTURES["creative.brief/templates"], CONTENT_AGENT)
    assert versions.get(acme, copy_id)["version"] == 2
    assert versions.read_data(acme, copy_id)["variants"][0]["hook"]["text"] == "새로운 첫걸음"
    api.put("/contracts/brand_kit", {"content": {}}, project="acme")
    with pytest.raises(engine.RunError, match="creative_brief"):
        engine.start("asset.compose", "acme", {"source_id": upload(api)}, CONTENT_AGENT)
    assert result["status"] == "running" and copy_id in result["feedback"]["message"]
    briefs = [v for v in versions.list_versions(acme) if v["type"] == "creative_brief"]
    assert [v["status"] for v in briefs] == ([] if boundary == "save_draft" else ["draft"])
    assert not any(v["effective"] for v in briefs)
    assert not cards.open_cards(acme)


@pytest.mark.parametrize("boundary", ["save_draft", "mark_checked"])
def test_implicit_plan_must_still_be_unambiguous(acme, monkeypatch, boundary):
    approved_strategy(acme)
    produce(acme, "content.plan")
    run = engine.start("copy.write", "acme", {}, CONTENT_AGENT)
    original = getattr(versions, boundary)

    def add_plan_before_lock(*args, **kwargs):
        monkeypatch.setattr(versions, boundary, original)
        produce(acme, "content.plan")
        return original(*args, **kwargs)

    monkeypatch.setattr(versions, boundary, add_plan_before_lock)
    reply = engine.submit("acme", run["run_id"], FIXTURES["copy.write/write"], CONTENT_AGENT)
    items = versions.list_versions(acme)
    assert len([v for v in items if v["type"] == "content_plan" and v["effective"]]) == 2
    assert reply["status"] != "succeeded"
    assert not any(v["type"] == "copy" and v["effective"] for v in items)


def test_composition_rechecks_implicit_brief_in_write(acme, api, monkeypatch):
    approved_strategy(acme)
    produce(acme, "content.plan")
    produce(acme, "copy.write")
    produce(acme, "creative.brief")
    api.put("/contracts/brand_kit", {"content": {}}, project="acme")
    before_save_write(monkeypatch, lambda: produce(acme, "creative.brief"))
    reply = engine.start("asset.compose", "acme", {"source_id": upload(api)}, CONTENT_AGENT)
    items = versions.list_versions(acme)
    assert len([v for v in items if v["type"] == "creative_brief" and v["effective"]]) == 2
    assert reply["reason"]["kind"] == "check_failed"
    assert not any(v["type"] == "asset" for v in items)


@pytest.mark.parametrize("book", ["content.plan", "copy.write", "creative.brief"])
def test_contract_change_while_writing_requires_fresh_inputs(acme, api, book):
    approved_strategy(acme)
    if book != "content.plan":
        produce(acme, "content.plan")
    if book == "creative.brief":
        produce(acme, "copy.write")
    run = engine.start(book, "acme", {}, CONTENT_AGENT)
    api.put("/contracts/brand_kit", {"content": {}}, project="acme")
    while run["status"] == "running" and not run.get("feedback"):
        run = engine.submit("acme", run["run_id"], FIXTURES[book + "/" + run["step"]], CONTENT_AGENT)
    assert not any(v["run_id"] == run["run_id"] for v in versions.list_versions(acme))
    assert "계약" in (run.get("feedback") or run["reason"])["message"]
    saved = versions.read_data(acme, produce(acme, book))
    assert saved["contract_versions"]["brand_kit"]["project"] == 1


@pytest.mark.parametrize("book", ["asset.compose", "asset.import"])
def test_contract_change_before_image_batch_requires_fresh_inputs(acme, api, monkeypatch, book):
    if book == "asset.compose":
        approved_strategy(acme)
        produce(acme, "content.plan")
        produce(acme, "copy.write")
        produce(acme, "creative.brief")
        api.put("/contracts/brand_kit", {"content": {}}, project="acme")
    args = {"source_id": upload(api)} if book == "asset.compose" else {"source_ids": [upload(api)]}
    before_save_write(monkeypatch, lambda: api.put("/contracts/naming_rules", {"content": {"separator": "-"}}, project="acme"))
    result = engine.start(book, "acme", args, CONTENT_AGENT)
    assert result["reason"]["kind"] == "check_failed" and "계약" in result["reason"]["message"]
    assert not any(v["type"] == "asset" for v in versions.list_versions(acme))
    fresh = engine.start(book, "acme", args, CONTENT_AGENT)
    for key in fresh["reason"]["artifact_ids"]:
        assert versions.read_data(acme, key, 1)["contract_versions"]["naming_rules"]["project"] == 1


def test_global_contract_change_during_asset_batch_rolls_back_every_item(acme, api, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from haven_marketing.contracts import changes, store

    # 전역 파일이 먼저 바뀌고 그 뒤 프로젝트 잠금을 기다리는 순간을 만든다.
    written = Event()
    write = changes._write
    save = versions.save_draft
    naming = store.default("naming_rules")
    updates = []

    def notify(*args, **kwargs):
        write(*args, **kwargs)
        written.set()

    def change_after_first_item(*args, **kwargs):
        saved = save(*args, **kwargs)
        if not updates:
            updates.append(pool.submit(changes.put, "naming_rules", {**naming, "separator": "-"}, USER))
            assert written.wait(10)
        return saved

    monkeypatch.setattr(changes, "_write", notify)
    monkeypatch.setattr(versions, "save_draft", change_after_first_item)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = import_batch(api)
    assert updates[0].result()["version"] == naming["version"] + 1
    assert result["reason"]["kind"] == "check_failed" and "계약" in result["reason"]["message"]
    assert not versions.list_versions(acme) and not cards.open_cards(acme)
