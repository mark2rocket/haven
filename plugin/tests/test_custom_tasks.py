"""내 작업 정의의 판 이력·입력·보관과 실제 REST 응답을 확인한다."""
from haven_marketing.state import layout

TASK = {"name": "주간 보고", "agent": "performance", "instruction": "승인 없이 진행. 이번 주 성과를 정리한다.",
        "sections": ["요약", "다음 주"], "reads": []}
CREATE = {**TASK, "request_key": "weekly"}


def test_task_history(api):
    listing = api.get("/custom-tasks")
    assert listing["tasks"] == [] and "custom_result" not in listing["read_types"]
    assert len(listing["read_types"]) == 11
    assert {a["id"] for a in listing["agents"]} == {"cmo", "performance", "researcher", "content"}
    assert not list(layout.config_dir().rglob("*"))
    first = api.post("/custom-tasks", CREATE)
    path = "/custom-tasks/" + first["id"]
    assert first == api.get(path) == api.post("/custom-tasks", CREATE)
    api.post("/custom-tasks", {**CREATE, "name": "다른 요청"}, status=409)
    api.post("/custom-tasks", {**CREATE, "request_key": "again"}, status=409)
    api.post("/custom-tasks", {**CREATE, "request_key": "other", "name": " 리서치 "}, status=409)
    update = {**TASK, "base_revision": 1, "name": "월간 보고", "reads": ["brief"]}
    second = api.put(path, update)
    assert second["revision"] == 2 and second["reads"] == ["brief"]
    assert api.put(path, update, status=409)["current_revision"] == 2
    assert api.post(path + "/archive", {"base_revision": 1}, status=409)["current_revision"] == 2
    archived = api.post(path + "/archive", {"base_revision": 2})
    assert archived["archived"] and not api.get("/custom-tasks")["tasks"]
    assert api.get("/custom-tasks", include_archived=True)["tasks"][0]["id"] == first["id"]
    api.put(path, {**update, "base_revision": 3}, status=409)
    restored = api.post(path + "/restore", {"base_revision": 3})
    assert not restored["archived"] and restored["revision"] == 4
    assert [v["revision"] for v in restored["revisions"]] == [4, 3, 2, 1]
    assert restored["revisions"][-1] == {**TASK, "archived": False, "revision": 1}


def test_task_fields(api):
    for patch in ({"name": "가" * 41}, {"name": "「안녕」"}, {"instruction": " "}, {"instruction": "나" * 2001},
                  {"sections": []}, {"sections": ["가", " 가"]}, {"sections": [str(n) for n in range(13)]},
                  {"sections": [" "]}, {"sections": ["긴" * 81]}, {"sections": [1]}, {"reads": ["custom_result"]},
                  {"reads": ["brief"] * 2}, {"reads": ["없는 유형"]}, {"reads": [None]}, {"gate": False}):
        api.post("/custom-tasks", {**CREATE, **patch}, status=400)
    api.post("/custom-tasks", {**CREATE, "agent": "unknown"}, status=409)
    saved = api.post("/custom-tasks", {**CREATE, "instruction": "가" * 2000, "sections": [str(i) for i in range(12)]})
    assert len(saved["sections"]) == 12


def test_upgrade_and_reinstall(api, profiles):
    from haven_marketing.cli import provision

    options = provision.SetupOptions()
    provision.setup(profiles, None, options)
    first = api.post("/custom-tasks", CREATE)
    path = "/custom-tasks/" + first["id"]
    saved = api.put(path, {**TASK, "base_revision": 1, "instruction": "다음 주 계획"})
    provision.setup(profiles, None, options, update=True)
    assert api.get(path) == saved
    provision.uninstall(profiles)
    provision.setup(profiles, None, options)
    assert api.get(path) == saved
