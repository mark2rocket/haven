"""`hermes haven …` 의 종료 코드와 오류 출력."""
from __future__ import annotations

import argparse

import pytest

from haven_marketing import cli, hermes_host
from haven_marketing.cli import install_record, provision
from haven_marketing.cli.provision import SetupOptions
from haven_marketing.roster import load_roster
from conftest import FakeProfiles


def _run(command: str, **extra) -> int:
    args = argparse.Namespace(**{"haven_command": command, "skills_dir": None, "dispatch_interval": None, "json": False, "reindex": False, **extra})
    try:
        cli.dispatch(args)
    except SystemExit as exit_:
        return exit_.code
    return 0


@pytest.fixture
def use(monkeypatch, hermes):
    """CLI가 쓰는 Hermes 프로필 저장소를 가짜로 바꾼다."""

    def choose(profiles) -> None:
        monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)

    return choose


def test_setup_then_uninstall_exit_zero(profiles, use, capsys):
    use(profiles)
    assert _run("setup") == 0
    assert "프로필 생성: haven-cmo" in capsys.readouterr().out
    assert _run("uninstall") == 0


def test_a_foreign_profile_is_exit_3_with_one_line(profiles, use, capsys):
    use(profiles)
    profiles.create_profile("haven-planner", "사용자 프로필")
    assert _run("setup") == 3
    assert capsys.readouterr().err.startswith("✗ 같은 이름의 프로필이 이미 있고")


def test_uninstall_in_another_hermes_home_is_exit_4_and_changes_nothing(profiles, use, home, capsys):
    provision.setup(profiles, load_roster(), SetupOptions())
    other = FakeProfiles(home / "other-hermes")
    other.create_profile("haven-planner", "사용자 프로필")
    use(other)

    assert _run("uninstall") == 4

    error = capsys.readouterr().err
    assert "다른 Hermes 홈의 것" in error and "Traceback" not in error
    assert other.profile_exists("haven-planner")
    assert install_record.load_state() is not None


def test_a_config_that_cannot_be_edited_safely_is_exit_5(profiles, use, capsys):
    use(profiles)
    (profiles.root() / "config.yaml").write_text("plugins:\n  enabled: google\n", encoding="utf-8")
    assert _run("setup") == 5
    assert "목록이 아니다" in capsys.readouterr().err


def test_a_failing_hermes_command_is_exit_1_with_its_reason(profiles, use, capsys):
    use(profiles)

    def refuse(name, description):
        raise RuntimeError("hermes profile create haven-cmo 실패: disk full")

    profiles.create_profile = refuse
    assert _run("setup") == 1
    assert capsys.readouterr().err.strip() == "✗ hermes profile create haven-cmo 실패: disk full"


def test_update_without_a_record_points_at_setup(profiles, use, capsys):
    use(profiles)
    assert _run("update") == 1
    assert "hermes haven setup" in capsys.readouterr().out


def test_doctor_reindex_rebuilds_the_index_from_the_log(profiles, use, capsys):
    from conftest import delete_index, dump_index
    from haven_marketing.state import layout, projects
    from haven_marketing.state.workspace import Ctx

    use(profiles)
    projects.create("acme", "Acme", Ctx(actor="user"))
    live = dump_index()
    delete_index()
    stray = layout.version_dir("acme", "brief", "art_x", 1)
    stray.mkdir(parents=True)

    assert _run("doctor", reindex=True) == 0

    output = capsys.readouterr().out
    assert "acme: 로그 1줄" in output and "artifacts/brief/art_x/v1" in output
    assert dump_index() == live and stray.is_dir()


def test_doctor_reindex_reports_a_damaged_log_as_exit_1(profiles, use, capsys):
    from haven_marketing.state import layout, projects
    from haven_marketing.state.workspace import Ctx

    use(profiles)
    projects.create("acme", "Acme", Ctx(actor="user"))
    layout.state_log_file("acme").write_text("{broken}\n", encoding="utf-8")
    assert _run("doctor", reindex=True) == 1
    assert "읽을 수 없다" in capsys.readouterr().err
