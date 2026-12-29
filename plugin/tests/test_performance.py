"""성과 자료 선택, 가져오기 기록, 대시보드 REST."""
import json

from conftest import delete_index, read_log
from test_imports import TWO_GROUP, body

from haven_marketing.evidence import store as evidence
from haven_marketing.state import layout

IMPORTS = "/projects/acme/imports"
DASHBOARD = "/projects/acme/performance"
HEADER = "date,channel,campaign,spend,impressions,clicks,conversions,revenue\n"
FIRST = HEADER + """2026-12-06,meta,겨울 신제품,100,1000,20,2,200
2026-12-06,meta,연말 행사,50,1200,20,1,180
2026-12-07,meta,겨울 신제품,200,4000,80,3,600
"""


def upload(api, text=FIRST, name="겨울.csv"):
    return api.post(IMPORTS, body(text, file_name=name))["evidence_id"]


def test_exclusion_survives_replay_and_preserves_evidence(api, acme):
    key = upload(api)
    folder = layout.evidence_dir("acme", key)
    original = {p.name: p.read_bytes() for p in folder.iterdir()}
    assert api.get(IMPORTS)["imports"][0]["excluded"] is False
    for action, excluded in [("exclude", True), ("restore", False)]:
        for _ in range(2):
            assert api.post(f"{IMPORTS}/{key}/{action}") == {"evidence_id": key, "excluded": excluded}
        delete_index()
        assert api.get(IMPORTS)["imports"][0]["excluded"] is excluded
        assert evidence.get("acme", key)["intact"]
        assert {p.name: p.read_bytes() for p in folder.iterdir()} == original
    events = read_log()[-2:]
    assert [e["action"] for e in events] == ["import.excluded", "import.restored"]
    for e in events:
        assert e["actor"] == "user" and e["ts"] and e["target"] == {"kind": "evidence", "id": key}
    assert "겨울 신제품" not in json.dumps(read_log(), ensure_ascii=False)


def test_only_performance_imports_can_be_excluded_or_restored(api, acme):
    key = api.post(IMPORTS, body(TWO_GROUP, "lift_two_group"))["evidence_id"]
    before = read_log()
    for action in ("exclude", "restore"):
        api.post(f"{IMPORTS}/{key}/{action}", status=409)
        api.post(f"{IMPORTS}/ev_unknown/{action}", status=404)
    assert read_log() == before


def test_overlap_is_by_distinct_file_and_consecutive_days(api, acme):
    first = upload(api, FIRST + "2026-12-09,meta,마지막,1,5,2,1,2\n")
    second = upload(api, FIRST + "2026-12-09,meta,마지막,1,5,2,1,2\n")
    both = api.get(DASHBOARD)
    assert both["state"] == "overlap" and both["output"] is None
    assert both["overlaps"] == [
        {"evidence_ids": [first, second], "channel": "meta", "date_from": "2026-12-06", "date_to": "2026-12-07"},
        {"evidence_ids": [first, second], "channel": "meta", "date_from": "2026-12-09", "date_to": "2026-12-09"}]
    api.post(f"{IMPORTS}/{second}/exclude")
    assert api.get(DASHBOARD)["output"]["total"]["spend"] == 351
    api.post(f"{IMPORTS}/{second}/restore")
    assert api.get(DASHBOARD) == both


def test_damage_does_not_hide_the_rest_or_trust_metadata(api, acme):
    for file in ("source.csv", "table.json", "meta.json"):
        key = upload(api)
        (layout.evidence_dir("acme", key) / file).write_text('{"import":{"kind":"other"}}')
    intact = upload(api)
    result = api.get(DASHBOARD)
    assert [r["evidence_id"] for r in result["files"]] == [intact]
    assert len(result["damaged"]) == 3 and result["output"]["total"]["spend"] == 350
    assert all(r["reason"] == "snapshot_changed" for r in result["damaged"])
    assert "겨울 신제품" not in json.dumps(read_log(), ensure_ascii=False)


def test_period_validation_and_empty_selection(api, acme):
    api.get(DASHBOARD, date_from="2026-11-31", status=422)
    api.get(DASHBOARD, date_from="2026-12-05", date_to="2026-12-01", status=422)
    api.get("/projects/unknown/performance", status=404)
    upload(api)
    empty = api.get(DASHBOARD, date_to="2026-12-05")
    assert empty["state"] == "empty" and empty["output"] is None and empty["files"] == []
    assert empty["period"] == {"date_from": "2026-12-05", "date_to": "2026-12-05"}
    assert empty["available"] == {"date_from": "2026-12-06", "date_to": "2026-12-07"}


def test_dashboard_responses(api, acme, monkeypatch):
    """실제 응답을 고정한다. HAVEN_WRITE_UI_FIXTURES=1로 갱신한다."""
    import os
    from pathlib import Path

    from test_board_lanes import _fixed
    from haven_marketing.state import log, projects
    from haven_marketing.state.workspace import Ctx

    ids = iter(range(1, 10))
    monkeypatch.setattr(evidence, "new_id", lambda prefix: f"{prefix}_{next(ids):012d}")
    monkeypatch.setattr(log, "now", lambda: "2026-12-01T00:00:00.725+00:00")
    states = {"empty": api.get(DASHBOARD)}
    first = upload(api)
    states["single"] = api.get(DASHBOARD)
    upload(api, HEADER + "2026-12-06,google,겨울 신제품,110,900,30,5,550\n", "검색.csv")
    states["merged"] = api.get(DASHBOARD)
    assert states["merged"]["output"]["total"]["spend"] == 460
    states["narrowed"] = api.get(DASHBOARD, date_from="2026-12-07")
    assert states["narrowed"]["output"]["total"]["spend"] == 200
    assert [f["evidence_id"] for f in states["narrowed"]["files"]] == [first]
    other = upload(api, HEADER + "2026-12-07,meta,다른 이름,55,100,10,2,80\n", "추가.csv")
    states["overlap"] = api.get(DASHBOARD)
    assert states["overlap"]["output"] is None
    states["overlap_imports"] = _fixed(api.get(IMPORTS), {})
    states["exclude"] = api.post(f"{IMPORTS}/{other}/exclude")
    states["excluded_imports"] = _fixed(api.get(IMPORTS), {})
    states["restore"] = api.post(f"{IMPORTS}/{other}/restore")
    assert api.get(DASHBOARD) == states["overlap"]
    api.post(f"{IMPORTS}/{other}/exclude")
    states["excluded"] = api.get(DASHBOARD)
    assert states["excluded"]["output"] == states["merged"]["output"]
    projects.update("acme", {"currency": "USD"}, Ctx(actor="user"))
    states["currency_mismatch"] = api.get(DASHBOARD)
    assert len(states["currency_mismatch"]["currency_mismatch"]) == 2 and states["currency_mismatch"]["output"] is None
    api.post(IMPORTS, body("date,channel,spend,impressions,clicks,conversions,revenue\n2026-12-08,meta,10,100,8,4,25\n",
                           file_name="매체.csv", currency="USD"))
    states["no_campaign"] = api.get(DASHBOARD)
    assert states["no_campaign"]["output"]["campaigns"] == []
    api.post(IMPORTS, body(HEADER + "2026-12-09,meta,겨울 신제품,45,,8,2,90\n", file_name="일부.csv", currency="USD"))
    states["missing_values"] = api.get(DASHBOARD)
    assert states["missing_values"]["output"]["total"]["impressions"] is None
    assert states["missing_values"]["output"]["total"]["spend"] == 55
    last = api.post(IMPORTS, body(HEADER + "2026-12-11,meta,예시,10,100,10,0,0\n",
                                  file_name="마지막.csv", currency="USD"))["evidence_id"]
    states["gap"] = api.get(DASHBOARD)
    states["zero_denominator"] = api.get(DASHBOARD, date_from="2026-12-11")
    states["empty_period"] = api.get(DASHBOARD, date_from="2026-12-10", date_to="2026-12-10")
    (layout.evidence_dir("acme", last) / "source.csv").write_text("바뀜")
    states["damaged"] = api.get(DASHBOARD)
    states["damaged_imports"] = _fixed(api.get(IMPORTS), {})
    api.post(IMPORTS, body(HEADER + "2026-12-12,meta,예시,1000000000000,1,1,1,1\n",
                           file_name="큰값.csv", currency="USD"))
    states["too_large"] = api.get(DASHBOARD, status=422)
    projects.update("acme", {"currency": "KRW"}, Ctx(actor="user"))
    experiment = api.post(IMPORTS, body(TWO_GROUP, "lift_two_group"))["evidence_id"]
    states["refused"] = api.post(f"{IMPORTS}/{experiment}/exclude", status=409)
    # 같은 초에 같은 이름으로 가져온 수정본을 구별해야 한다.
    monkeypatch.setattr(log, "now", lambda: "2026-12-01T00:00:00.730+00:00")
    revised = upload(api, FIRST.replace("100,1000", "105,1000"))
    states["same_name"] = api.get(DASHBOARD)
    states["same_name_imports"] = api.get(IMPORTS)
    states["same_name_exclude"] = api.post(f"{IMPORTS}/{revised}/exclude")
    assert states["same_name"]["overlaps"][0]["evidence_ids"] == [first, revised]
    fixture = Path(__file__).resolve().parents[2] / "ui/test/performance-states.json"
    if os.getenv("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(states, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == states


def test_excluded_import_still_supports_saved_plans_and_explicit_selection(acme, api):
    from planning import waiting_plan
    from test_mix_plan import AGENT, imported_performance, plan_of
    from haven_marketing.state import versions

    first, latest = imported_performance(), imported_performance()
    _, saved = plan_of(waiting_plan(acme))
    assert saved["channels"][0]["assumptions"]["cpm"]["evidence_id"] == latest
    api.post(f"/projects/acme/imports/{latest}/exclude")
    versions.save_draft(acme, AGENT, artifact_type="media_plan", title="저장 검사", data=saved)
    for args, expected in [({}, first), ({"import_evidence_id": latest}, latest)]:
        _, data = plan_of(waiting_plan(acme, strategy_id=saved["strategy_id"], **args))
        assert data["channels"][0]["assumptions"]["cpm"]["evidence_id"] == expected
