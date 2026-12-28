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
