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
    assert defaults[-1]["view"] == "performance" and defaults[-1]["playbooks"] == []
    refused = api.post("/pipelines", {**copied, "copy_from": "dashboard"}, status=409)
    assert refused["error"] == "작업이 없는 파이프라인은 복사할 수 없습니다."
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
    assert api.get("/pipelines")["limits"] == {"name": 40, "description": 200, "playbooks": 12}
    for name in ("", " ", "가" * 41, "「요청」", "가\n나", "<가>", "가\u2028나", "가\u202e"):
        api.post("/pipelines", {**CREATE, "name": name}, status=400)
    api.post("/pipelines", {**CREATE, "name": " 기획 "}, status=409)
    for patch in ({"request_key": ""}, {"description": "가" * 201}, {"description": "줄\n바꿈"}, {"id": "foo"},
                  *({"playbooks": value} for value in ([], ["unknown"], [None], ["custom.run"], ["brief.create"] * 2, playbooks.ids() + ["x"]))):
        api.post("/pipelines", {**CREATE, **patch}, status=400)
    row = api.post("/pipelines", {**CREATE, "name": "가" * 40, "description": "나" * 200,
                                  "playbooks": ["lift.design", "tracking.build"]})
    assert row["request"] is None and row["playbooks"][0]["start"] == "form" and not row["uses_instructions"]
    for bad in (None, True, "1"):
        api.put("/pipelines/" + row["id"], {**EDIT, "base_revision": bad}, status=400)
    api.put("/pipelines/" + row["id"], {**EDIT, "playbooks": ["custom.run"]}, status=400)
    members = [key for key in playbooks.ids() if key != "custom.run"]
    assert len(api.put("/pipelines/" + row["id"], {**EDIT, "playbooks": members})["playbooks"]) == 12


def test_instructions_need_a_judge_task(api, home):
    """판단 작업이 없으면 어디에도 붙지 않는 지침이라 저장을 거절하고, 이미 저장된 판은 남긴다."""
    key = api.post("/pipelines", CREATE)["id"]
    path = "/pipelines/" + key
    saved = api.put(path + "/instructions", {"text": "영문명 병기"})
    plain = api.put(path, {**EDIT, "playbooks": ["lift.design", "tracking.build"]})
    assert not plain["uses_instructions"] and not plain["editable"] and plain["current"] == saved
    refusal = api.put(path + "/instructions", {"text": "붙지 않는 지침"}, status=409)
    assert refusal["error"] == "이 파이프라인에는 내 지침이 적용되는 작업이 없습니다."
    with pytest.raises(StateError, match="적용되는 작업이 없습니다"):
        pipelines.save(key, "거절")
    assert api.get(path + "/instructions/1") == saved and api.get(path)["revisions"] == [1]
    again = api.put(path, {**EDIT, "base_revision": 2})
    assert again["editable"] and again["current"] == saved
    assert api.put(path + "/instructions", {"text": "다시"})["revision"] == 2


@pytest.mark.parametrize("which", ["research", "custom"])
def test_instruction_base_revision_never_replaces_other_text(api, home, which):
    """두 화면이 같은 판에서 서로 다른 글을 저장하면 뒤 요청은 409다. 같은 글이거나 base 없는 옛 요청은 지금처럼 새 판이다."""
    key = which if which == "research" else api.post("/pipelines", CREATE)["id"]
    path = "/pipelines/" + key + "/instructions"
    assert api.put(path, {"text": "국내 위주", "base_revision": 0})["revision"] == 1
    assert api.put(path, {"text": "해외 포함", "base_revision": 1})["revision"] == 2
    stale = api.put(path, {"text": "다른 화면의 글", "base_revision": 1}, status=409)
    assert stale["current_revision"] == 2 and "2판" in stale["error"]
    assert api.get("/pipelines/" + key)["revisions"] == [2, 1]
    assert api.put(path, {"text": "해외 포함", "base_revision": 1})["revision"] == 3
    assert api.put(path, {"text": "옛 요청"})["revision"] == 4
    for bad in (-1, True, "4", 1.5, None):
        api.put(path, {"text": "형식", "base_revision": bad}, status=400)
    with pytest.raises(pipelines.Conflict):
        pipelines.save(key, "직접", base_revision=0)
    assert [api.get(path + "/" + str(n))["text"] for n in range(1, 5)] == ["국내 위주", "해외 포함", "해외 포함", "옛 요청"]
    from appendix import section
    row = next(line for line in section("## F. 인터페이스").splitlines() if line.startswith("| `PUT /pipelines/{id}/instructions`"))
    assert "`{ text, base_revision? }`" in row and "409 `{ error, current_revision }`" in row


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


def test_start_by_name_and_follow_frozen_run(api, acme, tools, hermes):
    from conftest import brief_data, delete_index
    from haven_marketing.runner import engine

    hermes.profile = "haven-cmo"
    schema = tools.ctx.tools["haven_start"]["schema"]["parameters"]
    assert "pipeline" not in schema["required"] and "enum" not in schema["properties"]["pipeline"]
    key = definitions.create(CREATE)
    other = definitions.create({**CREATE, "name": "다른 출시", "request_key": "another"})
    pipelines.save("planning", "기본 지침")
    pipelines.save(key, "원래 지침")
    pipelines.save(other, "다른 지침")
    args = {"playbook": "brief.create", "project": "acme", "args": {"request": "출시"}}
    for name in ("리서치", "미등록", key, ""):
        refusal = tools("haven_start", {**args, "pipeline": name})
        assert "기획" in refusal["error"] and "다른 출시" in refusal["error"] and key not in str(refusal)
    assert not engine.list_runs("acme") and not tools.board.cards
    reply = tools("haven_start", {**args, "pipeline": CREATE["name"]})
    assert reply["pipeline_name"] == CREATE["name"] and key not in str(reply)
    assert reply["recommended_order"] == ["브리프 만들기", "리서치"]
    run_id = reply["run_id"]
    pipelines.save(key, "다음 지침")
    definitions.change(key, {**EDIT, "playbooks": ["research.run"]})
    definitions.change(key, {"base_revision": 2}, archive=True)
    delete_index()
    opened = engine.next_step("acme", run_id, engine.USER)
    assert opened["instruction"].endswith("원래 지침")
    draft = {k: v for k, v in brief_data().items() if k not in ("schema_version", "playbook_version")}
    waiting = engine.submit("acme", run_id, draft, engine.USER)
    assert waiting["status"] == "waiting_human"
    run = api.get(f"/runs/{run_id}")
    assert (run["pipeline_id"], run["definition_revision"], run["instruction_revision"]) == (key, 1, 1)
    card, = api.get("/projects/acme/board")["cards"]
    recent, = api.get("/pipelines/" + key, project="acme")["recent"]
    for item in (card, recent, run, api.get("/projects/acme/runs")["runs"][0]):
        assert item["pipeline_name"] == "봄 출시" and item["pipeline_archived"]
    assert not api.get("/pipelines/planning", project="acme")["recent"]
    assert not api.get("/pipelines/" + other, project="acme")["recent"]
    detail = tools("haven_read", {"project": "acme", "artifact_id": recent["artifact_id"], "version": 1})
    assert detail["pipeline_name"] == "봄 출시" and key not in str(detail)
    assert "보관" in tools("haven_start", {**args, "pipeline": "봄 출시"})["error"]
    assert len(engine.list_runs("acme")) == 1
    second = engine.start("brief.create", "acme", args["args"], engine.USER, pipeline="다른 출시")
    assert second["instruction"].endswith("다른 지침")
    default = tools("haven_start", args)
    assert default["pipeline_name"] == "기획"
    assert engine.next_step("acme", default["run_id"], engine.USER)["instruction"].endswith("기본 지침")
    (layout.custom_pipelines_dir() / f"{other}.json").write_bytes(b"[")
    assert "기획" in tools("haven_start", {**args, "pipeline": "다른 출시"})["error"]
    unreadable = [engine.get("acme", second["run_id"]), next(r for r in engine.list_runs("acme") if r["id"] == second["run_id"]),
                  next(c for c in api.get("/projects/acme/board")["cards"] if c["run_id"] == second["run_id"])]
    for item in unreadable:
        assert item["pipeline_name"] is item["pipeline_archived"] is None and item["pipeline_unreadable"] is True
    for item in (card, recent, run, reply, default):
        assert item["pipeline_unreadable"] is False
    assert engine.next_step("acme", second["run_id"], engine.USER)["instruction"].endswith("다른 지침")
    assert len(engine.list_runs("acme")) == 3


def test_recommended_order_does_not_replace_requirements(acme):
    from haven_marketing.runner import engine

    definitions.create({**CREATE, "playbooks": ["research.run", "brief.create"]})
    with pytest.raises(engine.RunError, match="brief"):
        engine.start("research.run", "acme", {"request": "조사"}, engine.USER, pipeline=CREATE["name"])
    assert engine.start("brief.create", "acme", {"request": "출시"}, engine.USER, pipeline=CREATE["name"])["type"] == "judge"


def test_custom_ui_responses(api, acme, profiles, monkeypatch):
    """HAVEN_WRITE_UI_FIXTURES=1로 다시 만든다. 동적 값은 보드 자료와 같은 방식으로 고정한다."""
    import json
    import os
    from pathlib import Path

    from conftest import brief_data, read_log
    from test_board_lanes import _fixed
    from haven_marketing.runner import engine

    # 기록 없는 옛 실행: 10판 색인의 생성 줄에는 파이프라인 필드가 없다.
    legacy = engine.start("brief.create", "acme", {"request": "옛 브리프"}, engine.USER)
    with acme.read() as db:
        db.execute("PRAGMA user_version=10")
    lines = read_log()
    for line in lines:
        if line["action"] == "run.updated" and line["detail"]["cause"] == "created":
            for field in ("pipeline_id", "instruction_revision", "definition_revision"):
                del line["detail"][field]
    layout.state_log_file("acme").write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
                                             encoding="utf-8")
    key = api.post("/pipelines", CREATE)["id"]
    path = "/pipelines/" + key
    api.put(path + "/instructions", {"text": "신제품 영문명 병기"})
    run = engine.start("brief.create", "acme", {"request": "신제품 출시"}, engine.USER, pipeline=CREATE["name"])
    draft = {k: v for k, v in brief_data().items() if k not in ("schema_version", "playbook_version")}
    reason = engine.submit("acme", run["run_id"], draft, engine.USER)["reason"]
    api.put(path, EDIT)
    api.post(path + "/archive", {"base_revision": 2})
    form = api.post("/pipelines", {**CREATE, "request_key": "form", "name": "실험 설계", "playbooks": ["lift.design"]})
    api.post("/pipelines", {"request_key": "copy", "name": "여름 기획", "copy_from": "planning"})
    # 정의 파일이 망가진 묶음: 목록에는 그 항목만 오류로, 그 묶음으로 시작한 실행은 읽지 못함으로 나온다.
    broken = api.post("/pipelines", {**CREATE, "request_key": "broken", "name": "망가진 묶음"})["id"]
    lost = engine.start("brief.create", "acme", {"request": "망가지기 전"}, engine.USER, pipeline="망가진 묶음")
    (layout.custom_pipelines_dir() / f"{broken}.json").write_bytes(b"[")
    data = _fixed({
        "list": api.get("/pipelines", project="acme", include_archived=True),
        "board": api.get("/projects/acme/board"),
        "run": api.get("/runs/" + run["run_id"]),
        "first": api.get(path + "/definitions/1"),
        "conflict": api.put(path, EDIT, status=409),
        "duplicate": api.post("/pipelines", {**CREATE, "request_key": "again", "name": "여름 기획"}, status=409),
        "no_judge": api.put(f"/pipelines/{form['id']}/instructions", {"text": "붙지 않음"}, status=409),
    }, {run["run_id"]: "r-launch", reason["artifact_ids"][0]: "brief-launch", reason["approval_ids"][0]: "a-launch",
        legacy["run_id"]: "r-legacy", lost["run_id"]: "r-broken",
        engine.get("acme", run["run_id"])["reviews"][0]["id"]: "rev-launch"})
    cards = {card["run_id"]: card for card in data["board"]["cards"]}
    assert cards["r-legacy"]["pipeline_name"] is None and cards["r-legacy"]["pipeline_unreadable"] is False
    assert cards["r-broken"]["pipeline_name"] is None and cards["r-broken"]["pipeline_unreadable"] is True
    assert [p["definition_error"] for p in data["list"]["pipelines"] if "definition_error" in p] == [
        "파이프라인 정의를 읽지 못했습니다."]
    # 화면의 쓰기 흐름: 쓰기마다 화면이 프로젝트를 지정해 다시 읽는 응답을 남긴다.
    flow_path = "/pipelines/" + api.post("/pipelines", {"request_key": "flow", "name": "가을 기획",
                                                         "copy_from": "planning"})["id"]
    reread = lambda: api.get(flow_path, project="acme")  # noqa: E731
    flow = {"created": reread()}
    api.put(flow_path, {"base_revision": 1, "name": "가을 출시", "description": "가을 신제품을 알립니다.",
                        "playbooks": ["strategy.build", "brief.create", "research.run", "copy.write"]})
    flow["edited"] = reread()
    flow["conflict"] = api.put(flow_path, {"base_revision": 1, "name": "다른 화면", "description": "",
                                           "playbooks": ["brief.create"]}, status=409)
    api.post(flow_path + "/archive", {"base_revision": 2})
    flow["archived"] = reread()
    flow["archived_refusal"] = api.put(flow_path + "/instructions", {"text": "보관 중 저장", "base_revision": 0}, status=409)
    api.post(flow_path + "/restore", {"base_revision": 3})
    flow["restored"] = reread()
    picked = api.post("/pipelines", {"request_key": "pick", "name": "주간 콘텐츠", "description": "매주 콘텐츠를 기획하고 카피를 씁니다.",
                                     "playbooks": ["content.plan", "copy.write"]})
    flow["picked"] = api.get("/pipelines/" + picked["id"], project="acme")
    # 내 지침: 한 화면이 저장한 뒤 같은 판(0)을 본 다른 화면이 다른 글을 보내면 409다.
    api.put(flow_path + "/instructions", {"text": "영문명을 함께 적어 주세요.", "base_revision": 0})
    flow["instructed"] = reread()
    flow["instruction_conflict"] = api.put(flow_path + "/instructions", {"text": "다른 화면의 지침", "base_revision": 0},
                                           status=409)
    data["flow"] = flow
    from haven_marketing import hermes_host
    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    for role in ("cmo", "researcher", "performance", "content"):
        profiles.create_profile("haven-" + role, role)
    data["agents"] = api.get("/agents")
    data["settings"] = api.get("/settings")
    data["starters"] = api.get("/pipelines")
    data["catalog"] = api.get("/playbooks")
    # 읽기 전용 설정(Path B에서 쓰기 권한이 없을 때): 만들기를 막는다.
    directory = layout.custom_pipelines_dir()
    directory.chmod(0o555)
    try:
        data["readonly"] = api.get("/pipelines", project="acme")["can_create"]
    finally:
        directory.chmod(0o755)
    assert data["readonly"] is False
    fixture = Path(__file__).resolve().parents[2] / "ui/test/custom-pipelines.json"
    if os.getenv("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == data


def test_normalized_text_stays_readable_and_name_resolves(api, acme):
    import unicodedata

    from haven_marketing.runner import engine

    # 한 글자가 정규화 뒤 둘로 풀리면 저장한 정의가 곧바로 상한을 넘을 수 있다.
    api.post("/pipelines", {**CREATE, "name": "\u0344" * 40}, status=400)
    name = unicodedata.normalize("NFD", CREATE["name"])
    assert api.post("/pipelines", {**CREATE, "name": name})["name"] == CREATE["name"]
    opened = engine.start("brief.create", "acme", {"request": "기획"}, engine.USER, pipeline=name)
    assert opened["pipeline_name"] == CREATE["name"]


def test_wrong_pipeline_suggests_names_even_when_inputs_are_missing(acme):
    from haven_marketing.runner import engine

    with pytest.raises(StateError, match="쓸 수 있는 이름.*리서치"):
        engine.start("research.run", "acme", {"request": "조사"}, engine.USER, pipeline="기획")
    assert not engine.list_runs("acme")


def test_attribution_fields_equal_the_appendix(api, acme, tools, hermes):
    """실행·실행 응답·최근 결과·보드 카드가 부록 F에 적힌 필드를 모두 준다."""
    import re

    from appendix import section

    hermes.profile = "haven-cmo"
    interface = section("## F. 인터페이스")
    reply = tools("haven_start", {"playbook": "brief.create", "project": "acme", "args": {"request": "출시"}})
    from conftest import brief_data
    from haven_marketing.runner import engine
    draft = {k: v for k, v in brief_data().items() if k not in ("schema_version", "playbook_version")}
    engine.next_step("acme", reply["run_id"], engine.USER)
    engine.submit("acme", reply["run_id"], draft, engine.USER)
    rows = {"Run": api.get("/runs/" + reply["run_id"]), "RunReply": reply,
            "PipelineResult": api.get("/pipelines/planning", project="acme")["recent"][0]}
    for entity, row in rows.items():
        line = re.search(rf"\*\*[^*]+\*\*\(`{entity}`\): `\{{ ([^}}]+) \}}`", interface).group(1)
        assert {f.strip() for f in line.split(",")} <= set(row), entity
    board = re.search(r"`GET /projects/\{id\}/board` \| — \| `\{ cards\[\{ ([^`]+?) \}\] \}`", interface).group(1)
    documented = {re.match(r"\s*(\w+)", f).group(1) for f in re.sub(r"\[[^\]]*\]", "", board).split(",")}
    assert "pipeline_unreadable" in documented
    assert documented <= set(api.get("/projects/acme/board")["cards"][0])
