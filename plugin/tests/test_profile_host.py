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
