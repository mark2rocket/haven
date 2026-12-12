"""설치 기록을 함께 쓰는 CLI와 에이전트 관리의 경합(부록 F)."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait
from threading import Event

import pytest
from conftest import approved_brief

from haven_marketing import agents, cli, hermes_host
from haven_marketing.cli import install_record, provision
from haven_marketing.roster import load_roster
from haven_marketing.runner import engine
from haven_marketing.state.workspace import StateError


def _overlap(profiles, operation, change):
    """설치 기록을 읽고 첫 프로필을 살필 때 다른 요청을 시작한다."""
    reached, resume, started = Event(), Event(), Event()
    exists = profiles.profile_exists

    def pause(name):
        if name == "haven-cmo" and not reached.is_set():
            reached.set()
            assert resume.wait(5)
        return exists(name)

    def competing():
        started.set()
        return change()

    profiles.profile_exists = pause
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(operation)
        try:
            assert reached.wait(5)
            second = pool.submit(competing)
            assert started.wait(5)
            wait([second], timeout=0.3)  # 잠금이 없으면 먼저 끝날 기회를 준다
        finally:
            resume.set()
        first.result()
        return second.result()


def _setup(profiles):
    provision.setup(profiles, load_roster(), provision.SetupOptions())


@pytest.mark.parametrize("command,route", [
    ("setup", "/agents"),
    ("update", "/agents"),
    ("update", "/agents/cmo/clone"),
])
def test_setup_cannot_erase_an_added_profiles_ownership_or_pending_guard(profiles, api, monkeypatch, command, route):
    _setup(profiles)
    profiles.unguarded["haven-analyst"] = "차단 훅 미확인"
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    args = argparse.Namespace(haven_command=command, skills_dir=None, dispatch_interval=None)

    def add():
        error = api.post(route, {"id": "analyst", "name": "분석가"}, status=409)
        assert "차단 훅 미확인" in error["error"]

    _overlap(profiles, lambda: cli.dispatch(args), add)
    row = next(a for a in api.get("/agents")["agents"] if a["id"] == "analyst")
    assert row["installed"] and row["disabled"]
    state = install_record.load_state()
    assert state.get("guard_pending") == ["haven-analyst"]
    assert state["profiles"]["haven-analyst"]["directory"]
    assert agents.standing("haven-analyst") == agents.DISABLED
    with pytest.raises(StateError):
        agents.require_enabled("analyst")


def test_setup_cannot_restore_a_pending_guard_after_enable_and_reload_a_busy_agent(profiles, acme):
    approved_brief(acme)
    profiles.unguarded["haven-researcher"] = "차단 훅 미확인"
    with pytest.raises(provision.GuardUnconfirmed):
        _setup(profiles)
    profiles.unguarded.clear()
    profiles.reloaded.clear()

    def start_run():
        agents.set_disabled("researcher", False, profiles)
        return engine.start("research.run", "acme", {"request": "점유율 조사"}, engine.USER)

    run = _overlap(profiles, lambda: _setup(profiles), start_run)
    assert run["status"] == "running" and agents.unfinished_runs() == {"researcher": 1}
    assert profiles.reloaded == ["haven-researcher"]
    assert "guard_pending" not in install_record.load_state()


def test_uninstall_cannot_orphan_a_profile_added_while_it_reads_ownership(profiles):
    _setup(profiles)

    def add():
        with pytest.raises(StateError, match="설치돼 있지 않다"):
            agents.add(profiles, agent_id="analyst", name="분석가")

    _overlap(profiles, lambda: provision.uninstall(profiles), add)
    assert not profiles.profile_exists("haven-analyst")
    assert install_record.load_state() is None


def test_update_does_not_reinstall_after_a_concurrent_uninstall(profiles, hermes, monkeypatch):
    _setup(profiles)
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)

    def update():
        args = argparse.Namespace(haven_command="update", skills_dir=None, dispatch_interval=None)
        with pytest.raises(SystemExit) as error:
            cli.dispatch(args)
        assert error.value.code == 1

    _overlap(profiles, lambda: provision.uninstall(profiles), update)
    assert install_record.load_state() is None
    assert not profiles.profile_exists("haven-cmo")


@pytest.mark.parametrize("adding", [False, True])
def test_uninstall_during_plugin_wait_cannot_report_success(profiles, adding):
    if adding:
        _setup(profiles)

    def wait_for_plugins():
        provision.uninstall(profiles)
        return True

    profiles.plugins_settled = wait_for_plugins
    with pytest.raises((RuntimeError, StateError), match="설치 기록"):
        if adding:
            agents.add(profiles, agent_id="analyst", name="분석가")
        else:
            _setup(profiles)
    assert install_record.load_state() is None


@pytest.mark.parametrize("adding", [False, True])
def test_enable_during_plugin_wait_prevents_another_reload_even_on_timeout(profiles, adding):
    _setup(profiles)
    if not adding:
        profiles.unguarded["haven-analyst"] = "차단 훅 미확인"
        with pytest.raises(StateError):
            agents.add(profiles, agent_id="analyst", name="분석가")
        profiles.unguarded.clear()
    profiles.reloaded.clear()

    def wait_for_plugins():
        agents.set_disabled("analyst", False, profiles)
        return False

    profiles.plugins_settled = wait_for_plugins
    if adding:
        agents.add(profiles, agent_id="analyst", name="분석가")
    else:
        _setup(profiles)
    assert profiles.reloaded == ["haven-analyst"]
    assert agents.standing("haven-analyst") == agents.ACTIVE
