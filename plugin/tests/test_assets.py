"""이미지 규격과 파일 신뢰 경계, 실제 프로듀서 실행과 묶음 승인."""
import base64
import io
import struct
import zlib

import pytest
from PIL import Image
from planning import approved_strategy
from test_content import PRODUCER, produce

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
                assert out["qa"]["ok"] and not out["qa"]["manual_review"]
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
        engine.start("asset.import", "acme", {"source_ids": ["../photo.jpg"]}, PRODUCER)
    path = layout.workspace_dir("acme") / "sources" / (source + ".png")
    path.rename(path.with_suffix(".original"))
    path.symlink_to(path.with_suffix(".original"))
    reply = engine.start("asset.import", "acme", {"source_ids": [source]}, PRODUCER)
    assert reply["reason"]["kind"] == "check_failed" and not versions.list_versions(acme)


def test_image_qa_format_capacity_and_import_atomicity(acme, api):
    small = encoded((100, 20))
    for raw, expected in [(small, {"ratio", "size"}), ("PHN2Zy8+", {"format"}),
                          (base64.b64encode(base64.b64decode(encoded()) + bytes(5 * 1024 * 1024)).decode(), {"capacity"})]:
        out = api.post("/calc/image.qa", {"input": {"content_base64": raw}})["output"]
        assert not out["ok"] and {v["kind"] for v in out["violations"]} == expected
    bad = upload(api, size=(100, 20))
    reply = engine.start("asset.import", "acme", {"source_ids": [upload(api), bad]}, PRODUCER)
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
    blocked = engine.start("asset.compose", "acme", args, PRODUCER)
    assert blocked["reason"]["kind"] == "check_failed" and "브랜드 키트" in blocked["reason"]["message"]
    api.put("/contracts/brand_kit", {"content": {"logo": {"file": upload(api, size=(100, 40))}}}, project="acme")
    reply = engine.start("asset.compose", "acme", args, PRODUCER)
    assert reply["reason"]["kind"] == "approval", reply
    items = api.get("/projects/acme/assets")["assets"]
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
        return engine.start("tracking.build", "acme", args, PRODUCER)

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
