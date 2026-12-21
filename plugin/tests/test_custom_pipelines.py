"""사용자 정의의 REST, 동시 저장과 실행 귀속."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from haven_marketing import pipeline_definitions as definitions, pipelines, playbooks
from haven_marketing.cli import provision
from haven_marketing.state import layout
from haven_marketing.state.workspace import StateError

CREATE = {"request_key": "launch", "name": "신제품 출시", "description": "첫 출시",
          "playbooks": ["brief.create", "research.run"]}
EDIT = {"base_revision": 1, "name": "봄 출시", "description": "새 설명",
        "playbooks": ["research.run", "brief.create"]}


def test_create_edit_copy_and_restore(api, home):
    defaults = api.get("/pipelines")["pipelines"]
    assert len(defaults) == 6 and not any(p["custom"] or p["id"].startswith("custom-") for p in defaults)
    for pipe in defaults:
        api.put("/pipelines/" + pipe["id"], EDIT, status=409)
        for action in ("archive", "restore"):
            api.post(f"/pipelines/{pipe['id']}/{action}", {"base_revision": 1}, status=409)
    assert api.get("/pipelines")["pipelines"] == defaults
    copied = {"request_key": "copy", "name": "여름", "copy_from": "planning"}
    api.post("/pipelines", {**copied, "copy_from": "dashboard"}, status=409)
    assert api.post("/pipelines", copied)["playbooks"] == defaults[0]["playbooks"]
    first = api.post("/pipelines", CREATE)
    key = first["id"]
    assert key.startswith("custom-") and first["definition_revision"] == 1
    assert first["request"] == "「신제품 출시」 파이프라인으로 브리프 만들기부터 시작해 주세요."
    assert first["uses_instructions"] and first["definition_editable"]
    path = f"/pipelines/{key}"
    assert first == api.post("/pipelines", CREATE) == api.get(path)
    api.post("/pipelines", {**CREATE, "name": "다른 이름"}, status=409)
    api.post("/pipelines", {**CREATE, "request_key": "duplicate"}, status=409)
    inst = api.put(path + "/instructions", {"text": "첫 지침"})
    second = api.put(path, EDIT)
    assert second["definition_revision"] == 2 and second["current"] == inst
    assert second["playbooks"][0]["requires"] == [{"type": "brief", "state": "approved", "optional": False}]
    assert second["playbooks"][1]["produces"] == ["brief"]
    assert api.get(path + "/definitions/1") == {
        "name": CREATE["name"], "description": CREATE["description"], "playbooks": CREATE["playbooks"],
        "archived": False, "definition_revision": 1}
    api.get(path + "/definitions/3", status=404)
    assert api.put(path, EDIT, status=409)["current_revision"] == 2
    assert api.post(path + "/archive", {"base_revision": 1}, status=409)["current_revision"] == 2
    clone = api.post("/pipelines", {**copied, "request_key": "clone", "copy_from": key, "name": "가을"})
    assert clone["playbooks"] == second["playbooks"] and clone["current"] is None
    archived = api.post(path + "/archive", {"base_revision": 2})
    assert archived["archived"] and not archived["editable"] and not archived["request"]
    assert archived not in api.get("/pipelines")["pipelines"]
    assert archived in api.get("/pipelines", include_archived=True)["pipelines"]
    assert api.get("/pipelines/" + clone["id"]) == clone
    assert api.post("/pipelines", CREATE) == archived
    assert api.get(path + "/instructions/1") == inst
    api.put(path + "/instructions", {"text": "바꿈"}, status=409)
    api.put(path, {**EDIT, "base_revision": 3}, status=409)
    other = api.post("/pipelines", {**CREATE, "request_key": "other", "name": EDIT["name"]})
    assert other["id"] != key
    assert "이미" in api.post(path + "/restore", {"base_revision": 3}, status=409)["error"]
    api.post(f"/pipelines/{other['id']}/archive", {"base_revision": 1})
    assert api.post(path + "/restore", {"base_revision": 2}, status=409)["current_revision"] == 3
    assert api.post(path + "/restore", {"base_revision": 3}) == {**second, "definition_revision": 4}


def test_validation_and_form(api, home):
    for name in ("", " ", "가" * 41, "「요청」", "가\n나", "<가>", "가\u2028나", "가\u202e"):
        api.post("/pipelines", {**CREATE, "name": name}, status=400)
    api.post("/pipelines", {**CREATE, "name": " 기획 "}, status=409)
    for patch in ({"request_key": ""}, {"description": "가" * 201}, {"description": "줄\n바꿈"}, {"id": "foo"},
                  *({"playbooks": value} for value in ([], ["unknown"], [None], ["brief.create"] * 2, playbooks.ids() + ["x"]))):
        api.post("/pipelines", {**CREATE, **patch}, status=400)
    row = api.post("/pipelines", {**CREATE, "name": "가" * 40, "description": "나" * 200,
                                  "playbooks": ["lift.design", "tracking.build"]})
    assert row["request"] is None and row["playbooks"][0]["start"] == "form" and not row["uses_instructions"]
    for bad in (None, True, "1"):
        api.put("/pipelines/" + row["id"], {**EDIT, "base_revision": bad}, status=400)
    assert len(api.put("/pipelines/" + row["id"], {**EDIT, "playbooks": playbooks.ids()})["playbooks"]) == 12


def test_concurrent_requests(home):
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(definitions.create, [CREATE, CREATE])
        assert a == b
        futures = [pool.submit(definitions.change, a, {**EDIT, "name": n}) for n in ("봄", "여름")]
    errors = [f.exception() for f in futures if f.exception()]
    assert len(errors) == 1 and isinstance(errors[0], definitions.Conflict) and errors[0].revision == 2


def test_path_b_preserved_and_read_only(api, profiles):
    options = provision.SetupOptions()
    provision.setup(profiles, None, options)
    config = profiles.root() / "config.yaml"
    before = config.read_bytes()
    key = definitions.create(CREATE)
    pipelines.save(key, "유지")
    definitions.change(key, EDIT)
    provision.setup(profiles, None, options, update=True)
    provision.uninstall(profiles)
    provision.setup(profiles, None, options)
    assert pipelines.history(key) == ["유지"] and definitions.definition(key).revision == 2
    directory = layout.custom_pipelines_dir()
    directory.chmod(0o555)
    try:
        assert not api.get("/pipelines")["can_create"]
        assert not api.get("/pipelines/" + key)["definition_editable"]
        api.post("/pipelines", {**CREATE, "request_key": "new"}, status=409)
        api.post(f"/pipelines/{key}/archive", {"base_revision": 2}, status=409)
        assert config.read_bytes() == before
    finally:
        directory.chmod(0o755)


@pytest.mark.parametrize("bad", [b"[", b"{}", b'{"versions":[{}]}', b"\xff", None])
def test_corrupt_definition_is_isolated(api, home, bad):
    key = definitions.create(CREATE)
    file = layout.custom_pipelines_dir() / f"{key}.json"
    if bad is None:
        file.unlink()
        file.symlink_to(home / "outside")
    else:
        file.write_bytes(bad)
    others = api.get("/pipelines")["pipelines"]
    assert len(others) == 7 and others[-1]["definition_error"] and not others[-1]["editable"]
    assert others[-1] == api.get("/pipelines/" + key)
    api.put("/pipelines/" + key, EDIT, status=409)
    api.post("/pipelines", CREATE, status=409)
    with pytest.raises(StateError):
        pipelines.save(key, "거절")
    assert file.is_symlink() if bad is None else file.read_bytes() == bad
    assert not (home / "outside").exists()
