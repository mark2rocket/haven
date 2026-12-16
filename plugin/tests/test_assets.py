"""이미지 규격과 파일 신뢰 경계, 실제 콘텐츠 실행과 묶음 승인."""
import base64
import io
import json
import struct
import zlib

import pytest
from PIL import Image
from planning import approved_strategy
from test_content import CONTENT_AGENT, produce
from test_runner_engine import PERFORMANCE_AGENT

from haven_marketing import calc
from haven_marketing.contracts import changes, store
from haven_marketing.runner import engine
from haven_marketing.state import images, layout, versions
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")


def encoded(size=(1080, 1080), fmt="PNG", **kwargs):
    stream = io.BytesIO()
    Image.new("RGB", size, "teal").save(stream, fmt, **kwargs)
    return base64.b64encode(stream.getvalue()).decode()


def upload(api, project="acme", **kwargs):
    return api.post(f"/projects/{project}/assets/sources", {"content_base64": encoded(**kwargs)})["source_id"]


def import_batch(api, project="acme", count=2):
    source = upload(api, project)
    return api.post("/runs", {"project": project, "playbook": "asset.import", "origin": "routine",
                              "args": {"source_ids": [source] * count}})


def test_four_templates_repeat_pixels_and_verify_geometry(acme):
    changes.put("brand_kit", {}, USER, project="acme")
    contracts = store.load("acme")
    results = []
    for aspect, h in (("1x1", 1080), ("4x5", 1350)):
        for suffix in ("a", "b"):
            payload = dict(content_base64=encoded((80, 40)), template_id=f"t_{aspect}_{suffix}", hook="Go", body="Run")
            def render():
                out = calc.run("image.compose", payload, contracts)
                assert out["qa"]["ok"] and out["qa"]["manual_review"]
                img = Image.open(io.BytesIO(base64.b64decode(out["content_base64"])))
                assert img.size == (1080, h)
                return img.tobytes()
            pixels = render()
            assert pixels == render() and pixels not in results
            results.append(pixels)
    payload.update(content_base64=encoded((1080, 1350)), hook="W" * 40)
    assert "overflow" in {v["kind"] for v in calc.run("image.qa", payload, contracts)["violations"]}
    changes.put("brand_kit", {"safe_zone": {"left_pct": 20}}, USER, project="acme")
    assert "safe_zone" in {v["kind"] for v in calc.run("image.qa", payload, store.load("acme"))["violations"]}


def test_import_rejects_bombs_active_content_bad_paths_and_strips_exif(acme, api):
    url = "/projects/acme/assets/sources"
    api.post(url, {"file_name": "../x.png", "content_base64": encoded()}, status=400)
    original = base64.b64decode(encoded((1, 1)))
    header = original[12:16] + struct.pack(">II", 4096, 4096) + original[24:29]
    bomb = original[:12] + header + struct.pack(">I", zlib.crc32(header)) + original[33:]
    for bad in (b"<svg/>", b"GIF89a", original[:20], bomb, b"x" * (8 * 1024 * 1024 + 1)):
        api.post(url, {"content_base64": base64.b64encode(bad).decode()}, status=422)
    exif = Image.Exif()
    exif[270] = "secret-location"
    source = upload(api, fmt="JPEG", exif=exif)
    raw = images.read_source("acme", source)
    assert b"secret-location" not in raw and not Image.open(io.BytesIO(raw)).getexif()
    assert b"secret-location" not in layout.state_log_file("acme").read_bytes()
    with pytest.raises(engine.RunError):
        engine.start("asset.import", "acme", {"source_ids": ["../photo.jpg"]}, CONTENT_AGENT)
    path = layout.workspace_dir("acme") / "sources" / (source + ".png")
    path.rename(path.with_suffix(".original"))
    path.symlink_to(path.with_suffix(".original"))
    reply = engine.start("asset.import", "acme", {"source_ids": [source]}, CONTENT_AGENT)
    assert reply["reason"]["kind"] == "check_failed" and not versions.list_versions(acme)


def test_image_qa_format_capacity_and_import_atomicity(acme, api):
    small = encoded((100, 20))
    for raw, expected in [(small, {"ratio", "size"}), ("PHN2Zy8+", {"format"}),
                          (base64.b64encode(base64.b64decode(encoded()) + bytes(5 * 1024 * 1024)).decode(), {"capacity"})]:
        out = api.post("/calc/image.qa", {"input": {"content_base64": raw}})["output"]
        assert not out["ok"] and {v["kind"] for v in out["violations"]} == expected
    bad = upload(api, size=(100, 20))
    reply = engine.start("asset.import", "acme", {"source_ids": [upload(api), bad]}, CONTENT_AGENT)
    assert reply["reason"]["kind"] == "check_failed" and not versions.list_versions(acme)


def test_partial_batch_pending_and_secure_response(acme, api, board):
    reply = import_batch(api)
    assert reply["reason"]["kind"] == "approval", reply
    a, b = reply["reason"]["approval_ids"]
    first, second = [api.get(f"/approvals/{i}") for i in (a, b)]
    batch = first["batch_id"]
    assert batch and second["batch_id"] == batch and first["warnings"][0]["kind"] == "manual_review"
    path = f"/approvals/batch/{batch}/approve"
    api.post(path, {"approval_ids": [a]})
    assert api.get(f"/approvals/{b}")["status"] == "pending"
    api.post(path, {"approval_ids": [b]})
    assert api.get("/runs/" + reply["run_id"])["status"] == "succeeded"
    items = api.get("/projects/acme/assets")["assets"]
    assert [i["data"]["creative_code"] for i in items] == ["cr0001", "cr0002"]
    assert all(i["origin_kind"] == "imported" and i["data"]["brief_id"] is None for i in items)
    url = items[0]["image_url"]
    result = api.get(url)
    assert result.headers["content-type"] == "image/png" and result.headers["x-content-type-options"] == "nosniff"
    assert result.content == images.read_source("acme", items[0]["data"]["source_id"])
    api.get(url.replace("cr0001", "cr0001%0A"), status=400)
    api.get(url.replace("cr0001", "absent"), status=404)
    file = layout.version_dir("acme", "asset", "cr0001", 1) / "image.png"
    file.rename(file.with_suffix(".raw"))
    file.symlink_to(file.with_suffix(".raw"))
    api.get(url, status=409)


def test_asset_compose_requires_project_kit_and_effective_brief(acme, api):
    approved_strategy(acme)
    produce(acme, "content.plan")
    produce(acme, "copy.write")
    brief = produce(acme, "creative.brief")
    args = {"source_id": upload(api), "creative_brief_id": brief}
    blocked = engine.start("asset.compose", "acme", args, CONTENT_AGENT)
    assert blocked["reason"]["kind"] == "check_failed" and "브랜드 키트" in blocked["reason"]["message"]
    api.put("/contracts/brand_kit", {"content": {"logo": {"file": upload(api, size=(100, 40))}}}, project="acme")
    reply = engine.start("asset.compose", "acme", args, CONTENT_AGENT)
    assert reply["reason"]["kind"] == "approval", reply
    items = api.get("/projects/acme/assets")["assets"]
    for card in reply["reason"]["approval_ids"]:
        warning = api.get(f"/approvals/{card}")["warnings"][0]
        assert warning["kind"] == "manual_review" and "사진" in warning["message"]
    assert len(items) == 2 and not versions.verify(acme)
    assert all(i["status"] == "in_review" and i["data"]["creative_brief_id"] == brief for i in items)


def test_same_code_in_two_projects_needs_project(acme, api, board):
    api.post("/projects", {"slug": "other", "name": "다른 프로젝트"})
    for slug in ("acme", "other"):
        import_batch(api, slug, 1)
    url = "/artifacts/cr0001/versions/1"
    api.get(url, status=409)
    assert api.get(url, project="other")["project_id"] == "other"
    api.post(url + "/read", project="acme")
    assert not api.get(url, project="other")["read_at"]


def test_approved_asset_code_survives_tracking_csv_and_html(acme, api, board):
    import csv
    from conftest import approved_brief

    approved_brief(acme)
    changes.put("naming_rules", {"creative_code": {"prefix": "ad", "digits": 3}}, USER, project="acme")
    batch = import_batch(api)
    codes = [item["data"]["creative_code"] for item in api.get("/projects/acme/assets")["assets"]]
    assert codes == ["ad001", "ad002"]
    args = {"items": [dict(level="ad", tokens={"format": "img", "date": "261215"}, creative_code=code,
                           landing_url="https://example.org", utm_source="meta", utm_medium="paid_social",
                           utm_campaign="fall") for code in codes]}
    args["items"][1]["tokens"]["creative_code"] = args["items"][1].pop("creative_code")

    def track():
        return engine.start("tracking.build", "acme", args, PERFORMANCE_AGENT)

    assert track()["reason"]["kind"] == "check_failed"
    ids = batch["reason"]["approval_ids"]
    batch_id = api.get(f"/approvals/{ids[0]}")["batch_id"]
    api.post(f"/approvals/batch/{batch_id}/approve", {"approval_ids": ids})
    tracking = track()
    assert tracking["reason"]["kind"] == "approval", tracking
    assert len(tracking["reason"]["artifact_ids"]) == 2
    for table in tracking["reason"]["artifact_ids"]:
        data = versions.read_data(acme, table, 1)
        assert [row["creative_code"] for row in data["rows"]] == codes
        assert all(code in row.get("name", row.get("final_url")) for code, row in zip(codes, data["rows"]))
        for fmt in ("csv", "html"):
            path = "/projects/acme/exports"
            out = api.post(path, {"artifact_id": table, "version": 1, "format": fmt})
            text = api.get(path + "/" + out["file"]).content.decode("utf-8-sig")
            if fmt == "csv":
                assert [row["creative_code"] for row in csv.DictReader(io.StringIO(text))] == codes
            else:
                assert all(f"<td>{code}</td>" in text for code in codes)
    table_ids = tracking["reason"]["approval_ids"]
    assert track()["reason"]["approval_ids"] == table_ids
    for key in table_ids:
        assert api.get(f"/approvals/{key}")["batch_id"] is None
        api.post(f"/approvals/{key}/approve")
    assert track()["status"] == "succeeded"
    args["items"][1]["creative_code"] = codes[0]
    assert track()["reason"]["kind"] == "check_failed"



def test_tampered_attachment_blocks_batch_and_rolls_back(acme, api, board):
    reply = import_batch(api)
    ids = reply["reason"]["approval_ids"]
    batch = api.get(f"/approvals/{ids[0]}")["batch_id"]
    path = layout.version_dir("acme", "asset", "cr0002", 1) / "image.png"
    path.write_bytes(b"changed")
    api.post(f"/approvals/batch/{batch}/approve", {"approval_ids": ids}, status=409)
    assert all(api.get(f"/approvals/{key}")["status"] == "pending" for key in ids)


def test_revision_preserves_approved_item_and_reuses_only_rejected_code(acme, api, board):
    reply = import_batch(api)
    a, b = reply["reason"]["approval_ids"]
    api.post(f"/approvals/{a}/approve")
    api.post(f"/approvals/{b}/request-changes", {"comment": "다른 사진"})
    args = {"source_ids": [upload(api), upload(api, size=(1080, 1350))]}
    new = api.post(f"/runs/{reply['run_id']}/resume", {"args": args})
    assert new["reason"]["artifact_ids"] == ["cr0002"]
    assert [(v["artifact_id"], v["version"], v["status"]) for v in versions.list_versions(acme)] == [
        ("cr0001", 1, "approved"), ("cr0002", 1, "checked"), ("cr0002", 2, "in_review")]
    assert not versions.verify(acme)


def test_concurrent_code_assignment_and_no_symlink_writes(acme, api):
    from conftest import run_workers
    source = upload(api)
    run_workers("""
import sys
from haven_marketing.runner import engine
reply = engine.start("asset.import", "acme", {"source_ids": [sys.argv[2]]}, engine.USER)
assert reply["reason"]["kind"] == "approval", reply
""", 3, source)
    assert [v["artifact_id"] for v in versions.list_versions(acme)] == ["cr0001", "cr0002", "cr0003"]
    folder = layout.artifact_dir("acme", "asset", "cr0004")
    folder.symlink_to(layout.workspace_dir("acme"), target_is_directory=True)
    blocked = engine.start("asset.import", "acme", {"source_ids": [source]}, engine.USER)
    assert blocked["reason"]["kind"] == "check_failed"
    assert not (layout.workspace_dir("acme") / "v1").exists()


def test_rest_catalog_composition_and_layer_mismatch(acme, api):
    from appendix import section

    catalog = api.get("/content/catalog")
    assert set(catalog) == {"angle_type", "copy_frame", "copy_format", "template_id"}
    doc = section("## E. 계약과 고정 목록").split("**고정 목록**")[1]
    for group, values in catalog.items():
        line = next(line for line in doc.splitlines() if line.startswith(f"- `{group}`"))
        assert all(value in line for value in values)
    data = dict(content_base64=encoded(), template_id="t_1x1_b", hook="Morning", body="Walk together")
    body = dict(project="acme", input=data)
    api.post("/calc/image.compose", body, status=422)
    api.put("/contracts/brand_kit", {"content": {"logo": {"placement": "bottom_left", "file": upload(api, size=(100, 60))}}},
            project="acme")
    out = api.post("/calc/image.compose", body)["output"]
    assert out["qa"]["ok"]
    data["content_base64"] = out["content_base64"]
    assert api.post("/calc/image.qa", body)["output"]["ok"]
    data["hook"] = "Different"
    assert api.post("/calc/image.qa", body)["output"]["violations"][0]["kind"] == "layout"


@pytest.mark.parametrize("link", [True, False])
def test_asset_metadata_integrity_for_all_readers(acme, api, board, tmp_path, link):
    from haven_marketing.runner import agent_tools
    from haven_marketing.state.workspace import StateError

    card = import_batch(api, count=1)["reason"]["approval_ids"][0]
    path = layout.version_dir("acme", "asset", "cr0001", 1) / "data.json"
    if link:
        outside = tmp_path / "outside.json"
        path.rename(outside)
        path.symlink_to(outside)  # 내용이 같아도 경로가 바뀌면 거부한다.
    else:
        path.write_text('{"outside": true}', encoding="utf-8")
    api.get("/artifacts/cr0001/versions/1", project="acme", status=409)
    api.get(f"/approvals/{card}", status=409)
    api.post("/projects/acme/exports", {"artifact_id": "cr0001", "version": 1, "format": "html"}, status=409)
    with pytest.raises(StateError):
        agent_tools.read("acme", "cr0001", 1)
    assert versions.verify(acme)


def test_campaign_code_fills_utm_content(acme, api, board):
    from conftest import approved_brief

    approved_brief(acme)
    changes.put("naming_rules", {"levels": {"campaign": ["creative_code", "date"]}}, USER, project="acme")
    card = import_batch(api, count=1)["reason"]["approval_ids"][0]
    api.post(f"/approvals/{card}/approve")
    item = dict(level="campaign", tokens={"date": "261215"}, creative_code="cr0001",
                landing_url="https://example.org", utm_source="meta", utm_medium="paid_social")
    result = engine.start("tracking.build", "acme", {"items": [item]}, PERFORMANCE_AGENT)
    assert result["reason"]["kind"] == "approval"
    table = next(v for v in versions.list_versions(acme) if v["type"] == "utm_table")
    row = versions.read_data(acme, table["artifact_id"], 1)["rows"][0]
    assert row["utm_content"] == "cr0001_261215" == row["utm_campaign"]
    assert "utm_content=cr0001_261215" in row["final_url"]


@pytest.mark.parametrize("term,hook", [
    ("sale", "S™ALE"), ("sale", "S™ⓐLE"), ("ⓢⓐⓛⓔ", "ⓢ™ⓐⓛⓔ"), ("한정", "한\u3164정"),
])
def test_composition_rechecks_new_brand_ban(acme, api, term, hook):
    from test_copy_qa import variant

    approved_strategy(acme)
    produce(acme, "content.plan")
    run = engine.start("copy.write", "acme", {"count": 1}, engine.USER)
    draft = dict(variants=[variant(hook, "New")], selected=0)
    assert engine.submit("acme", run["run_id"], draft, CONTENT_AGENT)["status"] == "succeeded"
    produce(acme, "creative.brief")
    changes.put("brand_kit", {"banned_words": [term]}, USER, project="acme")
    result = engine.start("asset.compose", "acme", {"source_id": upload(api)}, CONTENT_AGENT)
    assert result["reason"]["kind"] == "check_failed"
    assert "banned" in {v["kind"] for v in result["reason"]["violations"]}
    assert not api.get("/projects/acme/assets")["assets"]


def test_code_alias_export_and_reserved_token_conflicts(acme, api, board):
    import csv
    from conftest import approved_brief

    approved_brief(acme)
    bad = {"levels": {"ad": ["asset", "creative_code"]},
           "tokens": {"asset": {"kind": "creative_code"}, "creative_code": {"kind": "free"}}}
    url = "/contracts/naming_rules"
    api.put(url, {"content": bad}, project="acme", status=422)
    for key in ("level", "name"):
        api.put(url, {"content": {"tokens": {key: {"kind": "free"}}}}, project="acme", status=422)
    card = import_batch(api, count=1)["reason"]["approval_ids"][0]
    api.post(f"/approvals/{card}/approve")
    alias = {"levels": {"ad": ["asset", "date"]}, "tokens": {"asset": {"kind": "creative_code"}}}
    # 이전 스키마로 저장한 충돌 계약은 조회와 실행 시에도 닫히고 PUT으로 고칠 수 있다.
    path = store.path("naming_rules", store.PROJECT, "acme")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(bad, version=1)), encoding="utf-8")
    conflict = api.get(url, project="acme", status=422)
    assert conflict["project_layer"]["tokens"] == bad["tokens"] and "levels" in conflict["migration"]
    item = dict(level="ad", tokens={"date": "261215"}, creative_code="cr0001", landing_url="https://example.org",
                utm_source="meta", utm_medium="paid_social", utm_campaign="fall")
    collision = dict(item, tokens={"creative_code": "cr9999"})
    failed = engine.start("tracking.build", "acme", {"items": [collision]}, PERFORMANCE_AGENT)
    assert failed["reason"]["kind"] == "check_failed"
    api.put(url, {"content": alias, "expected_version": 1}, project="acme")
    result = engine.start("tracking.build", "acme", {"items": [item]}, PERFORMANCE_AGENT)
    assert result["reason"]["kind"] == "approval"
    for table in result["reason"]["artifact_ids"]:
        for fmt in ("csv", "html"):
            path = "/projects/acme/exports"
            out = api.post(path, {"artifact_id": table, "version": 1, "format": fmt})
            text = api.get(path + "/" + out["file"]).content.decode("utf-8-sig")
            if fmt == "csv":
                assert next(csv.DictReader(io.StringIO(text)))["creative_code"] == "cr0001"
            else:
                assert "<td>cr0001</td>" in text


def test_export_paths_reject_symlinks(acme, api, board, tmp_path):
    import_batch(api, count=1)
    route = "/projects/acme/exports"
    body = {"artifact_id": "cr0001", "version": 1, "format": "html"}
    filename = api.post(route, body)["file"]
    folder = layout.exports_dir("acme")
    path = folder / filename
    outside = tmp_path / "outside.html"
    outside.write_bytes(b"untouched")
    temporary = folder / f".{filename}.haven-tmp"
    temporary.symlink_to(outside)
    api.post(route, body, status=409)
    assert outside.read_bytes() == b"untouched"
    path.rename(outside)
    path.symlink_to(outside)
    api.get(f"{route}/{filename}", status=409)
    assert not api.get(route)["files"]
    api.post(route, body, status=409)
    folder.rename(folder.with_name("old"))
    folder.symlink_to(tmp_path, target_is_directory=True)
    api.post(route, body, status=409)
    assert not (tmp_path / filename).exists()


def test_legacy_code_collision_refused_when_exporting(acme, api):
    from conftest import naming_data

    row = dict(level="ad", tokens={"creative_code": "cr0001", "format": "img", "date": "261215"},
               name="cr0001_img_261215")
    item = versions.save_draft(acme, USER, artifact_type="naming_table", data=naming_data(row), title="이전 표")
    route = "/projects/acme/exports"
    body = dict(artifact_id=item["artifact_id"], version=1, format="csv")
    saved = api.post(route, body)
    assert "cr0001," in api.get(route + "/" + saved["file"]).content.decode("utf-8-sig")
    # 이전 버전에서 토큰과 연결 키가 다른 채로 저장된 표를 재현한다.
    path = layout.version_dir("acme", "naming_table", item["artifact_id"], 1) / "data.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["rows"][0].update(tokens={"asset": "cr0001", "creative_code": "cr9999"},
                           creative_code="cr0001", name="cr0001_cr9999")
    path.write_text(json.dumps(data), encoding="utf-8")
    for fmt in ("csv", "html"):
        api.post(route, dict(body, format=fmt), status=409)
    path.rename(path.with_suffix(".old"))
    path.symlink_to(path.with_suffix(".old"))
    api.get(f"/artifacts/{item['artifact_id']}/versions/1", project="acme", status=409)
