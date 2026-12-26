"""내 파이프라인은 작업 이름이 바뀌거나 한 정의를 잃어도 같은 구성원을 가리킨다."""
import pytest
from test_custom_run import START
from test_custom_tasks import CREATE, TASK

from haven_marketing.state import layout


def pipeline(api, members, **kwargs):
    return api.post("/pipelines", {"name": "보고 준비", "request_key": "weekly",
                                   "description": "", "playbooks": members}, **kwargs)


def test_member_selection_and_snapshot(api, acme, tools, hermes):
    hermes.profile = "haven-cmo"
    task = api.post("/custom-tasks", CREATE)
    member = "custom.run:" + task["id"]
    assert api.get("/custom-tasks")["tasks"][0]["member"] == member
    for bad in ("custom.run", "custom.run:../없는 작업", "custom.run:task-" + "b" * 56):
        pipeline(api, [bad], status=400)
    pipeline(api, [member, member], status=400)
    pipe = pipeline(api, [member])
    path = "/pipelines/" + pipe["id"]
    assert pipe["editable"] and TASK["name"] in pipe["request"]
    first, = pipe["playbooks"]
    assert first["id"] == member and first["agent"] == TASK["agent"] and first["available"]
    assert first["unavailable_reason"] is None and first["basic_checks_only"]
    api.put(path + "/instructions", {"text": "지침 첫 판"})
    api.post("/custom-tasks", {**CREATE, "name": "다른 작업", "request_key": "other"})
    assert "error" in tools("haven_start", {**START, "args": {"task": "다른 작업"}, "pipeline": pipe["name"]})
    assert pipe["name"] in tools("haven_start", {**START, "pipeline": "기획"})["error"]
    api.put("/custom-tasks/" + task["id"], {**TASK, "base_revision": 1, "name": "새 이름"})
    reply = tools("haven_start", {**START, "args": {"task": "새 이름"}, "pipeline": pipe["name"]})
    assert reply["recommended_order"] == ["새 이름"] and reply["pipeline_name"] == pipe["name"]
    run = api.get("/runs/" + reply["run_id"])
    assert run["instruction_revision"] == run["definition_revision"] == 1
    api.put(path + "/instructions", {"text": "지침 다음 판"})
    api.put(path, {"base_revision": 1, "name": "다른 이름", "description": "", "playbooks": ["brief.create"]})
    assert api.get(path + "/definitions/1")["playbooks"] == [member]
    tools.as_worker(reply["assignee"], reply["kanban_task_id"])
    text = tools("haven_next")["instruction"]
    assert text.index(TASK["instruction"]) < text.index("지침 첫 판") and "지침 다음 판" not in text


@pytest.mark.parametrize("damage", ["archive", "broken", "missing"])
def test_unavailable_does_not_disable_others(api, acme, tools, hermes, damage):
    hermes.profile = "haven-cmo"
    task = api.post("/custom-tasks", CREATE)
    member = "custom.run:" + task["id"]
    members = [member, "brief.create"]
    path = "/pipelines/" + pipeline(api, members)["id"]
    file = layout.custom_tasks_dir() / (task["id"] + ".json")
    if damage == "archive":
        api.post("/custom-tasks/" + task["id"] + "/archive", {"base_revision": 1})
    elif damage == "broken":
        file.write_text("{")
    else:
        file.unlink()
    pipe = api.get(path)
    first, second = pipe["playbooks"]
    assert first["available"] is False and first["id"] == member
    assert first["unavailable_reason"] == ("보관됨" if damage == "archive" else "읽을 수 없음")
    assert member not in first["title"] and second["title"] in pipe["request"]
    copy = {"copy_from": pipe["id"], "request_key": "second", "name": "보고 준비 복사본"}
    error = api.post("/pipelines", copy, status=400)["error"]
    assert "쓸 수 없는 내 작업을 뺀 뒤 복사해 주세요" in error and task["id"] not in error
    assert "error" in tools("haven_start", {**START, "pipeline": pipe["name"]})
    other = tools("haven_start", {"playbook": "brief.create", "project": "acme",
                                  "args": {"request": "기획"}, "pipeline": pipe["name"]})
    assert other["recommended_order"] == ["브리프 만들기"] and other["status"] == "queued"
    update = {"name": pipe["name"], "description": "수정", "playbooks": members}
    assert api.put(path, {**update, "base_revision": 1})["definition_revision"] == 2
    api.put(path, {**update, "base_revision": 1}, status=409)
    api.put(path, {**update, "base_revision": 2, "playbooks": ["brief.create"]})
    assert [item["id"] for item in api.post("/pipelines", copy)["playbooks"]] == ["brief.create"]
    api.put(path, {**update, "base_revision": 3}, status=400)
    assert api.get(path + "/definitions/1")["playbooks"] == members


def test_existing_pipeline_bytes(api, acme, tools, hermes):
    hermes.profile = "haven-cmo"
    key = pipeline(api, ["brief.create"])["id"]
    file = layout.custom_pipelines_dir() / (key + ".json")
    original = file.read_bytes() + b"  "
    file.write_bytes(original)
    api.post("/custom-tasks", CREATE)
    assert api.get("/pipelines/" + key)["definition_revision"] == 1
    assert tools("haven_start", START)["pipeline_name"] is None
    assert file.read_bytes() == original


def test_recent_and_approval_use_the_run_name(api, acme, tools, hermes):
    from test_custom_run import DRAFT

    hermes.profile = "haven-cmo"
    task = api.post("/custom-tasks", CREATE)
    pipe = pipeline(api, ["custom.run:" + task["id"]])
    path = "/pipelines/" + pipe["id"]
    reply = tools("haven_start", {**START, "pipeline": pipe["name"]})
    tools.as_worker(reply["assignee"], reply["kanban_task_id"])
    tools("haven_next")
    assert tools("haven_submit", {"result": DRAFT})["status"] == "reviewing"
    api.put("/custom-tasks/" + task["id"], {**TASK, "name": "새 이름", "base_revision": 1})
    approval = tools.review(reply["run_id"])["reason"]["approval_ids"][0]
    recent, = api.get(path, project="acme")["recent"]
    for item in (recent, api.get("/approvals/" + approval)):
        assert item["task_name"] == TASK["name"] and item["basic_checks_only"]
        assert item["task_id"] == task["id"] and item["task_revision"] == 1
