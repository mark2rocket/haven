"""에이전트 관리(PRD §4.2, AC13): 더하기·복제·끄기·켜기. 새 에이전트의 권한은 전부 none 이고,
금지 도구는 떠 있는 프로세스에서도, API 로도 켤 수 없다. 더한 프로필은 설치 기록에 남아 uninstall 이 지운다."""
from __future__ import annotations

from pathlib import Path

import pytest
from conftest import TOOLSET_TOOLS
from hermes_doubles import registered_guard

from haven_marketing import ALLOWED_HERMES_TOOLS, BLOCKED_TOOLSETS, HAVEN_TOOLS, LOCKED_TOOLSETS
from haven_marketing import OWN_CARD_TOOLS, PLUGIN_NAME, agents, hermes_host, plugin_dir, read_yaml
from haven_marketing.cli import install_record, provision
from haven_marketing.cli.provision import SetupOptions
from haven_marketing.connectors import access
from haven_marketing.roster import load_roster
from haven_marketing.runner import engine
from haven_marketing.state import layout
from haven_marketing.state.workspace import StateError

OPTIONS = SetupOptions(skills_dir=Path(__file__).parent / "fixtures" / "skills")
BUILTIN = ["haven-cmo", "haven-researcher", "haven-performance", "haven-content"]
ANALYST = {"id": "analyst", "name": "분석가", "description": "성과 표를 읽고 요약한다."}
BANNED = ("terminal", "execute_code", "write_file", "patch", "browser_exec", "manage_connections", "web_search")


@pytest.fixture
def installed(profiles, monkeypatch):
    """Haven 이 설치된 Hermes: 기본 프로필 4개. REST 가 쓰는 프로필 손잡이는 가짜 저장소다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    return profiles


def blocked(guard, tool: str) -> bool:
    verdict = guard(tool_name=tool, args={}, session_id="s1")
    return verdict is not None and verdict["action"] == "block"


# ---- 떠 있는 프로세스의 차단 훅 ----


def test_an_agent_added_after_the_plugin_loaded_is_under_the_default_deny_guard_at_once(installed, hermes, board, monkeypatch):
    """게이트웨이는 에이전트를 더하기 전에 떠 있다. 그 프로세스의 훅이 새 프로필을 Haven 것으로 알아야 한다."""
    guard = registered_guard(board, monkeypatch)  # 기본 4개만 있을 때 올린 훅
    hermes.profile = "haven-analyst"
    assert not blocked(guard, "terminal"), "아직 Haven 프로필이 아니다(사용자의 다른 프로필은 건드리지 않는다)"

    agents.add(installed, agent_id="analyst", name="분석가")

    every_hermes_tool = {tool for tools in TOOLSET_TOOLS.values() for tool in tools}
    passing = {tool for tool in every_hermes_tool if not blocked(guard, tool)}
    # 기본 4개와 같다: 허용 목록, 그리고 Haven 실행이 아닌 카드의 작업자가 쓰는 종료 도구.
    assert passing == (set(ALLOWED_HERMES_TOOLS) - set(OWN_CARD_TOOLS)) & every_hermes_tool
    for tool in BANNED:
        assert blocked(guard, tool), tool
    for tool in HAVEN_TOOLS:
        assert not blocked(guard, tool), tool


def test_a_profile_haven_created_but_the_roster_no_longer_lists_stays_blocked(api, installed, hermes, board, monkeypatch):
    """로스터를 손으로 고쳐 에이전트를 빼도(또는 사용자 로스터를 지워도) Haven 이 만든 프로필은 풀리지 않는다."""
    agents.add(installed, agent_id="analyst", name="분석가")
    guard = registered_guard(board, monkeypatch)
    hermes.profile = "haven-analyst"

    marker = installed.profile_dir("haven-analyst") / "data"
    marker.write_text("보존")
    layout.roster_file().unlink()  # 배포된 원본(기본 4개)으로 돌아간다

    assert agents.standing("haven-analyst") == "disabled" and agents.standing("default") is None
    assert blocked(guard, "terminal") and blocked(guard, "haven_read")
    for route in ("/agents", "/agents/cmo/clone"):
        api.post(route, ANALYST, status=409)
    assert marker.read_text() == "보존" and not installed.deleted


def test_a_roster_that_cannot_be_read_keeps_the_last_known_agents_guarded(installed, hermes, board, monkeypatch):
    agents.add(installed, agent_id="analyst", name="분석가")
    guard = registered_guard(board, monkeypatch)
    hermes.profile = "haven-analyst"

    layout.roster_file().write_text("agents: [깨진 YAML", encoding="utf-8")

    assert agents.standing("haven-analyst") == "active"  # 예외 없이 마지막으로 읽은 값
    assert blocked(guard, "terminal") and not blocked(guard, "haven_read")


@pytest.mark.parametrize("broken", ["roster", "state", "both"])
def test_a_process_that_never_read_the_files_fails_closed_when_they_are_unreadable(installed, monkeypatch, broken, hermes, board):
    """마지막으로 읽은 값이 없는 첫 호출(더한 직후에 뜬 프로세스)에서 파일을 읽지 못해도 Haven 프로필이 열리지 않는다."""
    agents.add(installed, agent_id="analyst", name="분석가")
    monkeypatch.setattr(agents, "_last_read", {})  # 새로 뜬 프로세스
    if broken in ("roster", "both"):
        layout.roster_file().write_text("agents: [깨진 YAML", encoding="utf-8")
    if broken in ("state", "both"):
        layout.state_file().write_text("{깨진 JSON", encoding="utf-8")

    hermes_guard = registered_guard(board, monkeypatch)
    hermes.profile = "haven-analyst"
    assert blocked(hermes_guard, "skill_manage")
    for profile in ("haven-cmo", "haven-researcher"):
        assert agents.standing(profile) == "active", "기본 에이전트는 배포된 로스터로 안다"
    # 로스터가 읽히면 거기서, 아니면 설치 기록에서, 둘 다 아니면 이름으로 안다. 어느 쪽이든 풀리지 않는다.
    assert agents.standing("haven-analyst") == {"roster": "disabled", "state": "active", "both": "disabled"}[broken]
    assert agents.standing("default") is None and agents.standing("my-work") is None


# ---- 목록 ----


def test_agents_are_listed_with_profile_model_runs_and_access(api, acme, profiles, monkeypatch, board):
    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    profiles.create_profile("haven-cmo", "CMO")
    engine.start("brief.create", "acme", {"request": "가을 캠페인"}, engine.USER, board=board)

    agents = {agent["id"]: agent for agent in api.get("/agents")["agents"]}

    assert list(agents) == ["cmo", "researcher", "performance", "content"]
    assert (agents["cmo"]["profile"], agents["cmo"]["installed"], agents["cmo"]["model"], agents["cmo"]["active_runs"]) == (
        "haven-cmo", True, "some-model", 1)
    assert (agents["researcher"]["installed"], agents["researcher"]["model"], agents["researcher"]["active_runs"]) == (False, None, 0)
    assert {grant["connector_id"]: grant["level"] for grant in agents["researcher"]["access"]} == {
        "aside_browser": "read", "ego_browser": "read", "builtin_chromium": "read", "meta_ads": "none", "google_ads": "none"}
    assert agents["cmo"]["name"] and agents["cmo"]["description"]
    assert [agent["name"] for agent in agents.values()] == [
        "CMO 에이전트", "리서치 에이전트", "퍼포먼스 에이전트", "콘텐츠 에이전트"]


def test_display_names_leave_the_user_roster_and_clone_intact(api, installed):
    api.post("/agents/researcher/clone", {"id": "analyst", "name": "시장 분석가"})
    saved = layout.roster_file().read_bytes()
    assert [agent.name for agent in load_roster().agents] == ["CMO", "리서처", "퍼포먼스", "콘텐츠", "시장 분석가"]
    assert [agent["name"] for agent in api.get("/agents")["agents"]] == [
        "CMO 에이전트", "리서치 에이전트", "퍼포먼스 에이전트", "콘텐츠 에이전트", "시장 분석가"]
    assert layout.roster_file().read_bytes() == saved


# ---- 더하기 ----


def test_adding_an_agent_creates_a_locked_profile_with_no_access(api, installed):
    added = api.post("/agents", ANALYST)

    listed = {agent["id"]: agent for agent in api.get("/agents")["agents"]}
    assert list(listed) == ["cmo", "researcher", "performance", "content", "analyst"]
    assert added == listed["analyst"] and set(added) == set(listed["cmo"])
    assert (added["profile"], added["name"], added["description"], added["builtin"], added["disabled"], added["installed"]) == (
        "haven-analyst", "분석가", "성과 표를 읽고 요약한다.", False, False, True)
    assert listed["cmo"]["builtin"] is True
    assert {grant["level"] for grant in added["access"]} == {"none"} and len(added["access"]) == 5

    home = installed.profile_dir("haven-analyst")
    config = read_yaml(home / "config.yaml")
    assert config["agent"]["disabled_toolsets"] == [*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS]
    assert config["plugins"]["enabled"] == ["google", PLUGIN_NAME] and config["tools"]["tool_search"]["enabled"] == "off"
    assert config["skills"]["external_dirs"] == [str(OPTIONS.skills_dir.resolve())]
    assert (home / "plugins" / PLUGIN_NAME).resolve() == plugin_dir()
    assert install_record.load_state()["profiles"]["haven-analyst"] == {
        "created": True, "directory": provision.directory_id(installed.profile_dir("haven-analyst"))}
    assert load_roster().by_id("analyst").profile == "haven-analyst"
    assert "# Haven 에이전트 4개의 원본" in layout.roster_file().read_text(encoding="utf-8"), "주석을 지킨다"


def test_a_grant_left_under_the_same_id_does_not_reach_a_new_agent(api, installed):
    """권한표에 같은 ID 의 줄이 남아 있어도(손으로 고친 파일) 새 에이전트는 전부 none 에서 시작한다."""
    api.put("/access", {"agent": "performance", "connector_id": "builtin_chromium", "level": "read"})
    path = layout.access_file()
    path.write_text(path.read_text(encoding="utf-8").replace('"performance"', '"analyst"'), encoding="utf-8")
    assert access.level("analyst", "builtin_chromium") == "read"

    added = api.post("/agents", ANALYST)

    assert {grant["level"] for grant in added["access"]} == {"none"}
    with pytest.raises(access.AccessDenied):
        access.require_read("analyst", "builtin_chromium")


@pytest.mark.parametrize("extra", [
    {"toolsets": ["terminal"]}, {"disabled_toolsets": []}, {"enabled_toolsets": ["code_execution", "file"]},
    {"access": {"builtin_chromium": "read"}}, {"profile": "default"}, {"config": {"agent": {"disabled_toolsets": []}}},
])
def test_the_api_takes_no_key_that_could_turn_a_banned_toolset_on(api, installed, extra):
    refused = api.post("/agents", {**ANALYST, **extra}, status=400)
    assert next(iter(extra)) in refused["error"]
    assert not installed.profile_exists("haven-analyst") and len(api.get("/agents")["agents"]) == 4

    api.post("/agents", ANALYST)
    api.post("/agents/analyst/clone", {"id": "copy", "name": "사본", **extra}, status=400)
    # 더한 뒤에도 켤 길이 없다: 에이전트 설정은 답변 형식뿐이고, 쓰기 권한은 줄 수 없다.
    api.put("/agents/analyst/settings", {"response_format": {}, **extra}, status=400)
    api.put("/access", {"agent": "analyst", "connector_id": "builtin_chromium", "level": "write"}, status=409)
    assert read_yaml(installed.profile_dir("haven-analyst") / "config.yaml")["agent"]["disabled_toolsets"] == [
        *LOCKED_TOOLSETS, *BLOCKED_TOOLSETS]


@pytest.mark.parametrize(("body", "status"), [
    ({"id": "Analyst", "name": "x"}, 400), ({"id": "a", "name": "x"}, 400), ({"id": "../x", "name": "x"}, 400),
    ({"id": "1st", "name": "x"}, 400), ({"id": "analyst", "name": ""}, 400), ({"id": "analyst"}, 400),
    ({"id": ["analyst"], "name": "x"}, 400), ({"id": "analyst", "name": "x", "description": 3}, 400),
    ({"id": "cmo", "name": "또 다른 CMO"}, 409), ({"id": "taken", "name": "x"}, 409),
])
def test_a_bad_or_taken_id_is_refused_and_nothing_is_written(api, installed, body, status):
    installed.create_profile("haven-taken", "사용자가 만든 프로필")  # Haven 이 만들지 않은 같은 이름의 프로필
    roster_before = load_roster()
    state_before = install_record.load_state()

    assert api.post("/agents", body, status=status)["error"]

    assert load_roster() == roster_before and install_record.load_state() == state_before
    assert not layout.roster_file().exists()
    assert installed.profile_exists("haven-taken"), "남의 프로필은 건드리지 않는다"


def test_adding_needs_a_haven_that_is_installed(api, profiles, monkeypatch):
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    assert "setup" in api.post("/agents", ANALYST, status=409)["error"]
    assert not profiles.profile_exists("haven-analyst") and install_record.load_state() is None


def test_a_new_agent_is_off_until_the_guard_is_confirmed_on_its_profile(installed):
    """Hermes 는 새 프로필의 플러그인을 여러 번 다시 싣고, 싣는 동안에는 차단 훅이 불리지 않는다(부록 F).
    그래서 에이전트는 꺼진 채로 생기고, 잠금 설정을 다 쓴 뒤 훅이 실린 것을 확인하고서야 켜진다."""
    seen = {}
    create, confirm = installed.create_profile, installed.guard_reason

    def creating(name, description):
        seen["만드는 동안"] = agents.standing(name)
        create(name, description)

    def confirming(name):
        config = read_yaml(installed.profile_dir(name) / "config.yaml")
        seen["확인하는 동안"] = (agents.standing(name), PLUGIN_NAME in config["plugins"]["enabled"],
                             set(LOCKED_TOOLSETS + BLOCKED_TOOLSETS) <= set(config["agent"]["disabled_toolsets"]))
        return confirm(name)

    installed.create_profile, installed.guard_reason = creating, confirming

    added = agents.add(installed, agent_id="analyst", name="분석가")

    assert seen == {"만드는 동안": agents.DISABLED, "확인하는 동안": (agents.DISABLED, True, True)}
    assert not added.disabled and agents.standing("haven-analyst") == agents.ACTIVE


def test_an_agent_whose_guard_is_not_confirmed_stays_off_until_it_is(api, installed, acme):
    installed.unguarded["haven-analyst"] = "떠 있는 게이트웨이가 답하지 않았다"

    refusal = api.post("/agents", ANALYST, status=409)["error"]

    assert "꺼 두었다" in refusal and "떠 있는 게이트웨이가 답하지 않았다" in refusal
    assert agents.held(agents.find("analyst")) and installed.profile_exists("haven-analyst"), "지우지 않고 꺼 둔다"
    assert install_record.load_state()["guard_pending"] == ["haven-analyst"]
    with pytest.raises(StateError):
        agents.require_enabled("analyst")  # 일을 맡기지 않는다

    assert "떠 있는 게이트웨이가 답하지 않았다" in api.post("/agents/analyst/enable", {}, status=409)["error"]
    with pytest.raises(StateError):
        agents.set_disabled("analyst", False)  # 프로필 손잡이 없이 불러도 같은 확인을 거친다
    assert agents.held(agents.find("analyst")) and agents.standing("haven-analyst") == agents.DISABLED

    installed.unguarded.clear()
    installed.reloaded.clear()
    api.post("/agents/analyst/enable", {})
    api.post("/agents/analyst/enable", {})
    assert installed.reloaded == ["haven-analyst"], "켜기 두 번에 재적재는 한 번이다"
    assert not agents.held(agents.find("analyst")) and agents.standing("haven-analyst") == agents.ACTIVE
    assert "guard_pending" not in install_record.load_state()


def test_a_new_agent_stays_off_while_hermes_is_still_installing_plugins(api, installed):
    installed.settled = False
    installed.reloaded.clear()

    assert "꺼 두었다" in api.post("/agents", ANALYST, status=409)["error"]

    assert agents.held(agents.find("analyst")) and installed.reloaded == []


def test_enabling_an_agent_that_is_already_on_does_not_reload_its_plugins(api, installed, acme, board):
    """확인은 그 프로필의 플러그인을 다시 싣게 하고 그동안 훅이 빈다. 켜져 있는(일하는 중일 수 있는) 에이전트에는 하지 않는다."""
    api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "가을 캠페인"}})
    assert agents.unfinished_runs() == {"cmo": 1}
    installed.reloaded.clear()
    installed.unguarded["haven-cmo"] = "떠 있는 게이트웨이가 Haven 차단 훅을 싣지 않았다"

    api.post("/agents/cmo/enable", {})

    assert installed.reloaded == [] and agents.standing("haven-cmo") == agents.ACTIVE


def test_a_default_agent_held_by_setup_is_shown_off_and_enabling_it_confirms_the_guard(api, profiles, monkeypatch):
    profiles.unguarded["haven-performance"] = "떠 있는 게이트웨이가 Haven 차단 훅을 싣지 않았다"
    with pytest.raises(RuntimeError):
        provision.setup(profiles, load_roster(), OPTIONS)
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    shown = {agent["id"]: agent["disabled"] for agent in api.get("/agents")["agents"]}
    assert shown == {"cmo": False, "researcher": False, "performance": True, "content": False}

    assert "차단 훅을 싣지 않았다" in api.post("/agents/performance/enable", {}, status=409)["error"]
    assert agents.standing("haven-performance") == agents.DISABLED

    profiles.unguarded.clear()
    api.post("/agents/performance/enable", {})
    assert agents.standing("haven-performance") == agents.ACTIVE and "guard_pending" not in install_record.load_state()


def test_an_agent_turned_off_while_its_guard_was_being_confirmed_stays_off(installed):
    """확인을 기다리는 동안 사용자가 끈 에이전트를, 확인이 끝났다고 다시 켜지 않는다."""
    def settled_after_the_user_turned_it_off():
        agents.set_disabled("analyst", True)
        return True

    installed.plugins_settled = settled_after_the_user_turned_it_off

    added = agents.add(installed, agent_id="analyst", name="분석가")

    assert added.disabled and agents.standing("haven-analyst") == agents.DISABLED
    assert "guard_pending" not in install_record.load_state(), "차단 훅은 확인됐다. 꺼 둔 것은 사용자다"
    with pytest.raises(StateError):
        agents.require_enabled("analyst")


@pytest.mark.parametrize("broken", ["unlocked", "unlinked", "replaced"])
def test_a_held_agent_is_not_released_while_its_profile_is_not_the_one_haven_made_and_locked(api, installed, broken):
    """떠 있는 게이트웨이가 없으면 확인할 훅이 없다. 그래도 프로필이 Haven 이 만들어 잠근 그 폴더가 아니면 풀지 않는다."""
    installed.unguarded["haven-analyst"] = "떠 있는 게이트웨이가 답하지 않았다"
    api.post("/agents", ANALYST, status=409)
    installed.unguarded.clear()
    home = installed.profile_dir("haven-analyst")
    if broken == "unlocked":
        (home / "config.yaml").write_text("model:\n  default: some-model\nplugins:\n  enabled:\n    - haven-marketing\n", encoding="utf-8")
    elif broken == "unlinked":
        (home / "plugins" / PLUGIN_NAME).unlink()
    else:
        home.rename(home.with_name("haven-analyst-moved"))
        installed.create_profile("haven-analyst", "사용자가 직접 만든 프로필")
    installed.reloaded.clear()

    assert "끝나지 않았다" in api.post("/agents/analyst/enable", {}, status=409)["error"]

    assert installed.reloaded == [] and install_record.load_state()["guard_pending"] == ["haven-analyst"]
    assert agents.standing("haven-analyst") == agents.DISABLED


def test_a_profile_that_could_not_be_created_leaves_no_agent_behind(api, installed, monkeypatch):
    def refuse(name, description, **_):
        raise RuntimeError("hermes profile create 실패: 디스크 가득")

    monkeypatch.setattr(installed, "create_profile", refuse)

    assert api.post("/agents", ANALYST, status=500)["error"]

    assert [agent.id for agent in load_roster().agents] == ["cmo", "researcher", "performance", "content"]
    assert "haven-analyst" not in install_record.load_state()["profiles"]
    assert "guard_pending" not in install_record.load_state()


@pytest.mark.parametrize("delete_works", [True, False])
def test_a_profile_made_but_not_configured_does_not_block_adding_it_again(api, installed, monkeypatch, delete_works):
    """프로필은 생겼는데 구성(플러그인 연결·금지 도구셋)에서 실패했다. 남은 프로필 때문에 다시 더하기가 막히면 안 된다."""
    with monkeypatch.context() as broken:
        broken.setattr(provision, "_link_plugin", lambda link: (_ for _ in ()).throw(OSError("링크 실패")))
        if not delete_works:
            broken.setattr(installed, "delete_profile", lambda name: (_ for _ in ()).throw(RuntimeError("삭제 실패")))
        assert api.post("/agents", ANALYST, status=500)["error"]

    assert [agent.id for agent in load_roster().agents] == ["cmo", "researcher", "performance", "content"]
    assert installed.profile_exists("haven-analyst") is not delete_works
    assert ("haven-analyst" in install_record.load_state()["profiles"]) is not delete_works
    if not delete_works:
        assert agents.standing("haven-analyst") == "disabled", "남은 프로필은 Haven 것으로 알고 막는다"

    added = api.post("/agents", ANALYST)

    assert (added["profile"], added["installed"], added["disabled"]) == ("haven-analyst", True, False)
    config = read_yaml(installed.profile_dir("haven-analyst") / "config.yaml")
    assert set(BLOCKED_TOOLSETS) <= set(config["agent"]["disabled_toolsets"])


# ---- 복제 ----


def test_a_clone_takes_the_profile_settings_but_not_the_access_and_is_locked_again(api, installed):
    source = installed.profile_dir("haven-researcher") / "config.yaml"
    # 누가 원본 프로필의 설정을 손으로 고쳐 금지 도구셋을 다시 켜 두었다. 모델도 바꿨다.
    source.write_text("model:\n  default: other-model\nplugins:\n  enabled:\n    - google\nagent:\n  disabled_toolsets: []\n",
                      encoding="utf-8")
    assert {grant["level"] for grant in api.get("/agents")["agents"][1]["access"]} == {"read", "none"}

    cloned = api.post("/agents/researcher/clone", {"id": "scout", "name": "정찰"})

    assert (cloned["profile"], cloned["model"], cloned["builtin"]) == ("haven-scout", "other-model", False)
    assert cloned["description"] == load_roster().by_id("researcher").description
    assert {grant["level"] for grant in cloned["access"]} == {"none"}, "복제해도 리서처의 브라우저 읽기 권한은 따라오지 않는다"
    config = read_yaml(installed.profile_dir("haven-scout") / "config.yaml")
    assert config["agent"]["disabled_toolsets"] == [*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS]
    assert PLUGIN_NAME in config["plugins"]["enabled"]
    assert install_record.load_state()["profiles"]["haven-scout"] == {
        "created": True, "directory": provision.directory_id(installed.profile_dir("haven-scout"))}
    assert api.post("/agents/nobody/clone", {"id": "ghost", "name": "x"}, status=404)["error"]
    assert api.post("/agents/researcher/clone", {"id": "scout", "name": "또"}, status=409)["error"]


# ---- 끄기와 켜기 ----


def test_a_disabled_agent_can_use_no_tool_and_is_given_no_work(api, installed, hermes, board, acme, monkeypatch):
    guard = registered_guard(board, monkeypatch)
    api.post("/agents", ANALYST)
    hermes.profile = "haven-analyst"
    assert not blocked(guard, "haven_read")

    off = api.post("/agents/analyst/disable")

    assert off["disabled"] is True and api.post("/agents/analyst/disable")["disabled"] is True  # 두 번 꺼도 같다
    for tool in (*HAVEN_TOOLS, *ALLOWED_HERMES_TOOLS, "terminal"):
        assert blocked(guard, tool), tool
    assert "꺼져" in guard(tool_name="haven_read", args={}, session_id="s1")["message"]
    hermes.profile = "haven-cmo"
    assert not blocked(guard, "haven_read"), "다른 에이전트는 그대로다"

    on = api.post("/agents/analyst/enable")
    hermes.profile = "haven-analyst"
    assert on["disabled"] is False and not blocked(guard, "haven_read") and blocked(guard, "terminal")
    assert api.post("/agents/nobody/disable", status=404)["error"] and api.post("/agents/nobody/enable", status=404)["error"]


def test_a_default_agent_can_be_disabled_but_not_while_it_holds_an_unfinished_run(api, installed, board, acme):
    started = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "가을 캠페인"}})

    held = api.post("/agents/cmo/disable", status=409)
    assert "CMO 에이전트" in held["error"] and "에이전트 에이전트" not in held["error"]
    assert "1건" in held["error"] and load_roster().by_id("cmo").disabled is False

    api.post(f"/runs/{started['run_id']}/cancel")
    assert api.post("/agents/cmo/disable")["disabled"] is True
    refused = api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "다시"}}, status=409)
    assert "꺼져" in refused["error"]
    with pytest.raises(StateError, match="꺼져"):
        engine.start("brief.create", "acme", {"request": "루틴"}, engine.Caller(actor="system"), origin="routine", board=board)
    assert len(engine.list_runs("acme")) == 1, "거부된 시작은 실행을 남기지 않는다"

    api.post("/agents/cmo/enable")
    assert api.post("/runs", {"project": "acme", "playbook": "brief.create", "args": {"request": "다시"}})["status"] == "queued"
    assert not [route for route in api.raw.app.routes if "DELETE" in getattr(route, "methods", ()) and "/agents" in route.path], (
        "에이전트를 지우는 경로는 없다")


# ---- 설치 기록과 되돌리기 ----


def test_uninstall_removes_the_agents_the_user_added_and_restores_the_config(api, profiles, monkeypatch):
    config = profiles.root() / "config.yaml"
    original = config.read_bytes()
    provision.setup(profiles, load_roster(), OPTIONS)
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    api.post("/agents", ANALYST)
    api.post("/agents/analyst/clone", {"id": "analyst-two", "name": "분석가 2"})
    # 사용자가 Hermes 에서 직접 만든 프로필: 이름이 겹치는 추가는 거부되고(넘겨받지 않는다) 기록에 들어가지 않는다.
    profiles.create_profile("haven-mine", "사용자의 프로필")
    profiles.create_profile("my-work", "사용자의 프로필")
    api.post("/agents", {"id": "mine", "name": "내 것"}, status=409)
    assert set(install_record.load_state()["profiles"]) == {*BUILTIN, "haven-analyst", "haven-analyst-two"}

    provision.uninstall(profiles)

    assert sorted(profiles.deleted) == sorted([*BUILTIN, "haven-analyst", "haven-analyst-two"])
    assert profiles.profile_exists("haven-mine") and profiles.profile_exists("my-work"), "Haven 이 만들지 않은 프로필은 지우지 않는다"
    assert not (profiles.root() / "profiles" / "haven-analyst").exists()
    assert config.read_bytes() == original and install_record.load_state() is None
    # 로스터는 Haven 데이터라 남는다. 다시 설치하면 더한 에이전트까지 만든다.
    provision.setup(profiles, load_roster(), OPTIONS)
    assert profiles.profile_exists("haven-analyst") and profiles.profile_exists("haven-analyst-two")


@pytest.mark.parametrize("still_listed", [True, False])
def test_an_added_agents_profile_replaced_by_another_folder_is_left_alone(api, installed, still_listed):
    """정상 등록한 에이전트의 프로필이 같은 이름의 다른 폴더로 바뀌면, 로스터에 있든 빠졌든 setup 과 uninstall 이 손대지 않는다."""
    api.post("/agents", ANALYST)
    assert install_record.load_state()["profiles"]["haven-analyst"]["directory"]
    folder = installed.profile_dir("haven-analyst")
    folder.rename(folder.with_name("haven-analyst-moved-away"))
    installed.create_profile("haven-analyst", "사용자의 독립 프로필")
    marker = folder / "data"
    marker.write_text("보존", encoding="utf-8")
    theirs = (folder / "config.yaml").read_bytes()
    if not still_listed:
        (layout.config_dir() / "roster.yaml").unlink()  # 기본 로스터로 돌아간다: 기록에만 남은 프로필
        api.post("/agents", ANALYST, status=409)
    else:
        with pytest.raises(provision.ProfileConflict) as conflict:
            provision.setup(installed, load_roster(), OPTIONS)
        assert conflict.value.names == ["haven-analyst"]
    assert (folder / "config.yaml").read_bytes() == theirs and not (folder / "plugins").exists()

    provision.uninstall(installed)

    assert marker.read_text(encoding="utf-8") == "보존" and (folder / "config.yaml").read_bytes() == theirs
    assert sorted(installed.deleted) == sorted(BUILTIN)


@pytest.mark.parametrize("retry", ["new", "clone", "replaced"])
def test_retry_never_inherits_a_failed_clones_settings(api, installed, monkeypatch, retry):
    for name in ("cmo", "researcher"):
        config = installed.profile_dir("haven-" + name) / "config.yaml"
        config.write_text(f"model:\n  default: {name}\nskills:\n  inline_shell: true\n", encoding="utf-8")
    with monkeypatch.context() as broken:
        broken.setattr(provision, "_link_plugin", lambda link: (_ for _ in ()).throw(OSError("링크 실패")))
        broken.setattr(installed, "delete_profile", lambda name: (_ for _ in ()).throw(RuntimeError("삭제 실패")))
        api.post("/agents/cmo/clone", ANALYST, status=500)
        api.post("/agents", ANALYST, status=500)
    wrapper = Path.home() / ".local" / "bin" / "haven-analyst"
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text("사용자의 파일")
    if retry == "replaced":
        folder = installed.profile_dir("haven-analyst")
        folder.rename(folder.with_name("old"))
        installed.create_profile(folder.name, "사용자 대체")
        marker = folder / "data"
        marker.write_text("보존")
        api.post("/agents", ANALYST, status=409)
        assert marker.read_text() == "보존" and not installed.deleted
        provision.uninstall(installed)
        assert marker.read_text() == "보존" and folder.name not in installed.deleted
        return
    route = "/agents" if retry == "new" else "/agents/researcher/clone"
    added = api.post(route, ANALYST)
    assert wrapper.read_text() == "사용자의 파일"
    assert added["model"] == ("some-model" if retry == "new" else "researcher")
    assert read_yaml(installed.profile_dir("haven-analyst") / "config.yaml")["skills"]["inline_shell"] is False


def test_clone_only_carries_the_model_name(api, installed, hermes, board, monkeypatch):
    source = installed.profile_dir("haven-cmo") / "config.yaml"
    source.write_text("model:\n  default: sample\nskills:\n  inline_shell: true\nbrowser:\n  chromium_args: [--extra]\n")
    api.post("/agents/cmo/clone", ANALYST)
    copied = read_yaml(installed.profile_dir("haven-analyst") / "config.yaml")
    assert copied["skills"]["inline_shell"] is False and "browser" not in copied
    hermes.profile = "haven-analyst"
    assert blocked(registered_guard(board, monkeypatch), "skill_view")


def test_disable_and_start_are_serialized(api, installed, acme, board, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, wait
    from threading import Event

    reached, resume = Event(), Event()
    original = agents.require_enabled

    def pause(agent):
        enabled = original(agent)
        reached.set()
        assert resume.wait(5)
        return enabled

    monkeypatch.setattr(agents, "require_enabled", pause)
    with ThreadPoolExecutor(2) as pool:
        start = pool.submit(engine.start, "brief.create", "acme", {"request": "경합"}, engine.USER, board=board)
        assert reached.wait(5)
        disable = pool.submit(api.post, "/agents/cmo/disable", status=409)
        wait([disable], timeout=0.3)
        resume.set()
        assert start.result()["status"] == "queued"
        assert "1건" in disable.result()["error"]
    assert not load_roster().by_id("cmo").disabled


def test_the_list_tells_a_guard_wait_apart_from_an_agent_the_person_turned_off(api, installed, acme):
    installed.unguarded["haven-analyst"] = "떠 있는 게이트웨이가 답하지 않았다"
    api.post("/agents", ANALYST, status=409)
    api.post("/agents/content/disable", {})

    def shown():
        return {agent["id"]: (agent["disabled"], agent["guard_pending"]) for agent in api.get("/agents")["agents"]}

    assert shown() == {"cmo": (False, False), "researcher": (False, False), "performance": (False, False),
                       "content": (True, False), "analyst": (True, True)}

    installed.unguarded.clear()
    assert api.post("/agents/analyst/enable", {})["guard_pending"] is False
    assert shown()["analyst"] == (False, False)
