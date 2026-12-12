"""Hermes 프로필 만들기·지우기 어댑터: Hermes CLI의 인자와 종료 코드에 맞춘다."""
from __future__ import annotations

import shutil
import subprocess

import pytest

from haven_marketing import hermes_host


class FakeHermesCli:
    """`hermes profile …` 흉내. 세션 저장소가 있는 프로필은 지우고도 실패로 끝난다(Hermes 1.0.2)."""

    def __init__(self, root, purge_works: bool = True) -> None:
        self.root = root
        self.purge_works = purge_works
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, root, *args: str) -> subprocess.CompletedProcess:
        assert root == self.root
        self.calls.append(args)
        _profile, verb, name, *_rest = args
        home = self.root / "profiles" / name
        if verb == "create":
            home.mkdir(parents=True)
            return self._done(0)
        if verb == "delete":
            had_store = (home / "state.db").exists()
            shutil.rmtree(home)
            if had_store:
                return self._done(1, f"Error: Profile '{name}' was deleted, but its session/routing identity "
                                     f"settlement is still pending — run: hermes profile purge-identity {name}")
            return self._done(0)
        if verb == "purge-identity":
            return self._done(0) if self.purge_works else self._done(1, "Error: store is locked")
        raise AssertionError(args)

    @staticmethod
    def _done(code: int, stderr: str = "") -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(args=[], returncode=code, stdout="", stderr=stderr)


@pytest.fixture
def cli(home, monkeypatch) -> FakeHermesCli:
    fake = FakeHermesCli(home / ".hermes")
    monkeypatch.setattr(hermes_host, "_hermes_cli", fake)
    return fake


def test_create_never_asks_hermes_for_a_command_alias(cli):
    host = hermes_host.ProfileHost(cli.root)
    host.create_profile("haven-cmo", "CMO")
    assert cli.calls == [("profile", "create", "haven-cmo", "--no-alias", "--description", "CMO")]
    assert host.profile_exists("haven-cmo")


def test_deleting_a_profile_without_sessions_is_one_command(cli):
    host = hermes_host.ProfileHost(cli.root)
    host.create_profile("haven-cmo", "CMO")
    host.delete_profile("haven-cmo")
    assert [call[1] for call in cli.calls] == ["create", "delete"]
    assert not host.profile_exists("haven-cmo")


def test_deleting_a_profile_with_sessions_settles_its_identity(cli):
    host = hermes_host.ProfileHost(cli.root)
    host.create_profile("haven-cmo", "CMO")
    (host.profile_dir("haven-cmo") / "state.db").write_bytes(b"")

    host.delete_profile("haven-cmo")

    assert cli.calls[-2:] == [("profile", "delete", "haven-cmo", "--yes"), ("profile", "purge-identity", "haven-cmo")]
    assert not host.profile_exists("haven-cmo")


def test_a_failed_settlement_is_reported(cli):
    cli.purge_works = False
    host = hermes_host.ProfileHost(cli.root)
    host.create_profile("haven-cmo", "CMO")
    (host.profile_dir("haven-cmo") / "state.db").write_bytes(b"")
    with pytest.raises(RuntimeError, match="purge-identity haven-cmo 실패: Error: store is locked"):
        host.delete_profile("haven-cmo")


def test_a_delete_that_left_the_profile_in_place_is_an_error(cli, monkeypatch):
    host = hermes_host.ProfileHost(cli.root)
    host.create_profile("haven-cmo", "CMO")
    monkeypatch.setattr(
        hermes_host, "_hermes_cli",
        lambda root, *args: subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="Error: busy"),
    )
    with pytest.raises(RuntimeError, match="delete haven-cmo --yes 실패: Error: busy"):
        host.delete_profile("haven-cmo")
    assert host.profile_exists("haven-cmo")


# ---- 새 프로필에 차단 훅이 실렸는지 ----

HOOKED = {"reloaded": True, "plugins": ["haven-marketing"],
          "activations": [{"name": "haven-marketing", "key": "haven-marketing", "activated_now": {"hooks": ["pre_tool_call"]}}]}


@pytest.mark.parametrize("settled, answer, reached, ready", [
    (True, HOOKED, True, True),
    (True, None, False, True),  # 떠 있는 게이트웨이가 없다: 다음에 뜰 때 프로필 설정대로 싣는다
    (False, HOOKED, True, False),  # Hermes 가 기본 플러그인을 아직 깔고 있다(깔 때마다 다시 싣는다)
    (True, None, True, False),  # 게이트웨이는 있는데 답이 없다
    (True, {"reloaded": False, "error": "home is not served by this gateway"}, True, False),
    (True, {"reloaded": True, "plugins": ["haven-marketing"], "activations": []}, True, False),
    (True, {**HOOKED, "activations": [{"name": "haven-marketing", "activated_now": {"hooks": ["on_session_start"]}}]}, True, False),
    (True, {**HOOKED, "activations": [{"name": "another", "activated_now": {"hooks": ["pre_tool_call"]}}]}, True, False),
])
def test_the_guard_is_confirmed_only_by_a_gateway_that_loaded_the_haven_hook(settled, answer, reached, ready):
    assert (hermes_host.guard_verdict(settled, answer, reached) is None) is ready


def test_the_profile_host_waits_out_hermes_installer_and_asks_the_gateway_to_reload_that_profile(tmp_path, monkeypatch):
    calls = []
    answers = [({"reloaded": False, "error": "home is not served by this gateway"}, True), (HOOKED, True)]

    def wait_out_other_pass(wait):
        calls.append(("wait", wait))
        return True

    def query_gateway_control_checked(home, verb, *, params, timeout):
        calls.append((verb, home, params))
        return answers.pop(0)

    monkeypatch.setattr(hermes_host, "guard_surface", lambda: (wait_out_other_pass, query_gateway_control_checked))
    monkeypatch.setattr(hermes_host.time, "sleep", lambda seconds: None)

    host = hermes_host.ProfileHost(tmp_path)
    assert host.plugins_settled() is True
    assert host.guard_reason("haven-analyst") is None

    home = {"home": str(tmp_path / "profiles" / "haven-analyst")}
    # 훅 확인은 Haven 잠금 안에서 하므로 설치를 기다리지 않는다(기다리기는 plugins_settled 가 따로 한다).
    assert calls == [("wait", hermes_host.GUARD_SETTLE_SECONDS), ("wait", 0),
                     ("reload-plugins", tmp_path, home), ("reload-plugins", tmp_path, home)]
