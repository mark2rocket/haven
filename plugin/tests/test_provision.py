"""`hermes haven setup · update · uninstall` (완료선 c3의 단위 층)."""
from __future__ import annotations

from pathlib import Path

import pytest

from haven_marketing import LOCKED_TOOLSETS, PLUGIN_NAME, plugin_dir
from haven_marketing.cli import install_record, provision
from haven_marketing.cli.provision import ProfileConflict, SetupOptions
from haven_marketing.roster import load_roster
from haven_marketing.state import layout

PROFILES = ["haven-cmo", "haven-researcher", "haven-planner", "haven-producer"]
OPTIONS = SetupOptions(skills_dir=Path(__file__).parent / "fixtures" / "skills", dispatch_interval=5)


def _config(path: Path) -> dict:
    return install_record._load(path.read_bytes())


def test_setup_creates_the_four_profiles_with_plugin_and_locked_toolsets(profiles):
    provision.setup(profiles, load_roster(), OPTIONS)

    assert profiles.created == PROFILES
    for name in PROFILES:
        home = profiles.profile_dir(name)
        config = _config(home / "config.yaml")
        assert config["plugins"]["enabled"] == ["google", PLUGIN_NAME]
        assert config["agent"]["disabled_toolsets"] == list(LOCKED_TOOLSETS)
        assert config["tools"]["tool_search"]["enabled"] == "off"
        assert config["skills"]["external_dirs"] == [str(OPTIONS.skills_dir.resolve())]
        assert (home / "plugins" / PLUGIN_NAME).resolve() == plugin_dir()
        assert (home / "plugins" / PLUGIN_NAME / "plugin.yaml").is_file()

    root = _config(profiles.root() / "config.yaml")
    assert PLUGIN_NAME in root["plugins"]["enabled"]
    assert root["kanban"]["dispatch_interval_seconds"] == 5
    assert layout.state_file() == Path.home() / ".haven" / "state.json"
    assert set(install_record.load_state()["profiles"]) == set(PROFILES)


def test_uninstall_removes_the_profiles_and_restores_the_config_file(profiles):
    config = profiles.root() / "config.yaml"
    original = config.read_bytes()
    provision.setup(profiles, load_roster(), OPTIONS)
    assert config.read_bytes() != original

    report = provision.uninstall(profiles)

    assert profiles.deleted == PROFILES
    assert not (profiles.root() / "profiles" / "haven-cmo").exists()
    assert config.read_bytes() == original
    assert install_record.load_state() is None
    assert "설정 파일을 설치 전 내용 그대로 복원했다." in report.lines


def test_setup_is_idempotent(profiles):
    provision.setup(profiles, load_roster(), OPTIONS)
    root_after_first = (profiles.root() / "config.yaml").read_bytes()
    profile_after_first = (profiles.profile_dir("haven-cmo") / "config.yaml").read_bytes()

    provision.setup(profiles, load_roster(), OPTIONS)

    assert profiles.created == PROFILES  # 다시 만들지 않는다
    assert (profiles.root() / "config.yaml").read_bytes() == root_after_first
    assert (profiles.profile_dir("haven-cmo") / "config.yaml").read_bytes() == profile_after_first


def test_setup_repairs_a_plugin_link_left_pointing_at_an_old_location(profiles, tmp_path):
    """앱을 옮기거나 다른 경로로 다시 설치하면 프로필의 예전 연결은 끊긴 채 남는다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    link = profiles.profile_dir("haven-planner") / "plugins" / PLUGIN_NAME
    link.unlink()
    link.symlink_to(tmp_path / "Haven.app" / "Contents" / "Resources" / "haven" / "plugin")
    assert not (link / "plugin.yaml").is_file()

    provision.setup(profiles, load_roster(), OPTIONS)

    assert link.resolve() == plugin_dir()
    assert (link / "plugin.yaml").is_file()


def test_setup_leaves_a_real_plugin_folder_in_a_profile_alone(profiles):
    provision.setup(profiles, load_roster(), OPTIONS)
    link = profiles.profile_dir("haven-planner") / "plugins" / PLUGIN_NAME
    link.unlink()
    link.mkdir()
    (link / "mine.txt").write_text("사용자가 둔 폴더", encoding="utf-8")

    provision.setup(profiles, load_roster(), OPTIONS)

    assert not link.is_symlink()
    assert (link / "mine.txt").is_file()


def test_a_foreign_profile_with_the_same_name_stops_setup_before_any_write(profiles):
    profiles.create_profile("haven-planner", "사용자가 직접 만든 프로필")
    profiles.created.clear()
    original = (profiles.root() / "config.yaml").read_bytes()

    with pytest.raises(ProfileConflict) as conflict:
        provision.setup(profiles, load_roster(), OPTIONS)

    assert conflict.value.names == ["haven-planner"]
    assert profiles.created == []
    assert (profiles.root() / "config.yaml").read_bytes() == original
    assert install_record.load_state() is None


def test_uninstall_leaves_profiles_haven_did_not_create(profiles):
    provision.setup(profiles, load_roster(), OPTIONS)
    profiles.create_profile("my-own", "사용자 프로필")

    provision.uninstall(profiles)

    assert profiles.profile_exists("my-own")


def test_uninstall_without_a_record_changes_nothing(profiles):
    original = (profiles.root() / "config.yaml").read_bytes()
    report = provision.uninstall(profiles)
    assert (profiles.root() / "config.yaml").read_bytes() == original
    assert report.lines == ["되돌릴 기록이 없다 (state.json 없음)."]


def test_uninstall_keeps_a_wrapper_script_haven_did_not_create(profiles):
    """Hermes의 프로필 삭제는 ~/.local/bin/<이름> 을 지운다. Haven은 래퍼를 만들지 않으니 남의 것이다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    wrapper = Path.home() / ".local" / "bin" / "haven-cmo"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text("#!/bin/sh\nexec hermes -p haven-cmo \"$@\"\n", encoding="utf-8")
    wrapper.chmod(0o755)

    provision.uninstall(profiles)

    assert wrapper.read_text(encoding="utf-8").startswith("#!/bin/sh")
    assert wrapper.stat().st_mode & 0o777 == 0o755


def test_a_managed_runtime_marks_every_haven_profile_as_managed(profiles):
    """루트에만 표식이 있으면 `hermes -p <프로필> update` 가 막히지 않는다."""
    (profiles.root() / ".managed").write_text("haven\n", encoding="utf-8")
    provision.setup(profiles, load_roster(), OPTIONS)
    for name in PROFILES:
        assert (profiles.profile_dir(name) / ".managed").read_text(encoding="utf-8") == "haven\n"


def test_an_unmanaged_hermes_gets_no_marker(profiles):
    provision.setup(profiles, load_roster(), OPTIONS)
    assert not (profiles.profile_dir("haven-cmo") / ".managed").exists()


def test_a_record_from_another_hermes_home_is_refused(profiles, home):
    provision.setup(profiles, load_roster(), OPTIONS)
    from conftest import FakeProfiles

    other = FakeProfiles(home / "other-hermes")
    with pytest.raises(RuntimeError, match="다른 Hermes 홈"):
        provision.setup(other, load_roster(), OPTIONS)
