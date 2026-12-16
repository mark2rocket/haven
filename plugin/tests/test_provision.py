"""`hermes haven setup · update · uninstall` (완료선 c3의 단위 층)."""
from __future__ import annotations

from pathlib import Path

import pytest

from haven_marketing import BLOCKED_TOOLSETS, LOCKED_TOOLSETS, PLUGIN_NAME, agents, plugin_dir, read_yaml
from haven_marketing.cli import install_record, provision
from haven_marketing.cli.provision import ProfileConflict, SetupOptions, WrongHermesHome
from haven_marketing.roster import load_roster
from haven_marketing.state import layout
from haven_marketing.state.workspace import StateError
from conftest import FakeProfiles

PROFILES = ["haven-cmo", "haven-researcher", "haven-performance", "haven-content"]
OPTIONS = SetupOptions(skills_dir=Path(__file__).parent / "fixtures" / "skills", dispatch_interval=5)


def _config(path: Path) -> dict:
    return read_yaml(path)


def test_setup_creates_the_four_profiles_with_plugin_and_locked_toolsets(profiles):
    provision.setup(profiles, load_roster(), OPTIONS)

    assert profiles.created == PROFILES
    for name in PROFILES:
        home = profiles.profile_dir(name)
        config = _config(home / "config.yaml")
        assert config["plugins"]["enabled"] == ["google", PLUGIN_NAME]
        assert config["agent"]["disabled_toolsets"] == [*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS]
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
    link = profiles.profile_dir("haven-performance") / "plugins" / PLUGIN_NAME
    link.unlink()
    link.symlink_to(tmp_path / "Haven.app" / "Contents" / "Resources" / "haven" / "plugin")
    assert not (link / "plugin.yaml").is_file()

    provision.setup(profiles, load_roster(), OPTIONS)

    assert link.resolve() == plugin_dir()
    assert (link / "plugin.yaml").is_file()


def test_setup_leaves_a_real_plugin_folder_in_a_profile_alone(profiles):
    provision.setup(profiles, load_roster(), OPTIONS)
    link = profiles.profile_dir("haven-performance") / "plugins" / PLUGIN_NAME
    link.unlink()
    link.mkdir()
    (link / "mine.txt").write_text("사용자가 둔 폴더", encoding="utf-8")

    provision.setup(profiles, load_roster(), OPTIONS)

    assert not link.is_symlink()
    assert (link / "mine.txt").is_file()


def test_a_foreign_profile_with_the_same_name_stops_setup_before_any_write(profiles):
    profiles.create_profile("haven-performance", "사용자가 직접 만든 프로필")
    profiles.created.clear()
    original = (profiles.root() / "config.yaml").read_bytes()

    with pytest.raises(ProfileConflict) as conflict:
        provision.setup(profiles, load_roster(), OPTIONS)

    assert conflict.value.names == ["haven-performance"]
    assert profiles.created == []
    assert (profiles.root() / "config.yaml").read_bytes() == original
    assert install_record.load_state() is None


def _replace_with_another_profile(profiles, name: str) -> Path:
    """Haven 이 만든 폴더를 치우고 같은 이름으로 사용자의 프로필을 둔다. 표식 파일의 경로를 돌려준다."""
    folder = profiles.profile_dir(name)
    folder.rename(folder.with_name(name + "-moved-away"))
    profiles.create_profile(name, "사용자가 같은 이름으로 만든 프로필")
    marker = folder / "data"
    marker.write_text("보존", encoding="utf-8")
    return marker


def test_a_profile_replaced_after_setup_is_neither_configured_nor_deleted(profiles):
    """정상 등록 뒤 같은 이름의 다른 폴더로 바뀐 프로필은 Haven 것이 아니다: setup 은 쓰기 전에 멈추고 uninstall 은 보존한다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    marker = _replace_with_another_profile(profiles, "haven-cmo")
    theirs = (marker.parent / "config.yaml").read_bytes()
    root_config = (profiles.root() / "config.yaml").read_bytes()
    recorded = install_record.load_state()

    with pytest.raises(ProfileConflict) as conflict:
        provision.setup(profiles, load_roster(), OPTIONS)

    assert conflict.value.names == ["haven-cmo"] and "다른 폴더로 바뀌었다" in str(conflict.value)
    assert (marker.parent / "config.yaml").read_bytes() == theirs and not (marker.parent / "plugins").exists()
    assert (profiles.root() / "config.yaml").read_bytes() == root_config and install_record.load_state() == recorded

    report = provision.uninstall(profiles)

    assert marker.read_text(encoding="utf-8") == "보존" and (marker.parent / "config.yaml").read_bytes() == theirs
    assert sorted(profiles.deleted) == sorted(name for name in PROFILES if name != "haven-cmo")
    assert any("haven-cmo" in line and "보존" in line for line in report.lines)
    assert install_record.load_state() is None


def _forget_the_folders(names: list[str]) -> dict:
    """식별자를 남기기 전 버전이 쓴 기록의 모양으로 되돌린다: `created` 만 있다."""
    old = install_record.load_state()
    for name in names:
        assert old["profiles"][name].pop("directory")
    install_record.save_state(old)
    return old


@pytest.mark.parametrize("replaced", [True, False])
def test_a_profile_whose_record_has_no_folder_identity_is_neither_adopted_nor_deleted(profiles, replaced):
    """기록에 폴더 식별자가 없으면(예전 형식) 그 폴더가 Haven 이 만든 것인지 입증할 수 없다. 바뀌었든 아니든 손대지 않는다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    recorded = _forget_the_folders(["haven-performance"])
    folder = profiles.profile_dir("haven-performance")
    marker = _replace_with_another_profile(profiles, "haven-performance") if replaced else folder / "config.yaml"
    kept = marker.read_bytes()
    theirs = (folder / "config.yaml").read_bytes()

    with pytest.raises(ProfileConflict) as conflict:
        provision.setup(profiles, load_roster(), OPTIONS)

    assert conflict.value.names == ["haven-performance"]
    assert (folder / "config.yaml").read_bytes() == theirs and install_record.load_state() == recorded, "인수하지 않는다"

    report = provision.uninstall(profiles)

    assert marker.read_bytes() == kept and "haven-performance" not in profiles.deleted
    assert sorted(profiles.deleted) == sorted(name for name in PROFILES if name != "haven-performance")
    assert any("haven-performance" in line and "보존" in line for line in report.lines)


@pytest.mark.parametrize("retry_setup", [True, False])
def test_a_profile_made_by_someone_else_after_a_failed_creation_is_not_haven_s(profiles, monkeypatch, retry_setup):
    """만들기 전에 남긴 기록은 "만드는 중"일 뿐이다. 폴더가 생기지도 않고 실패한 뒤 같은 이름으로 생긴 프로필은 남의 것이다."""
    with monkeypatch.context() as broken:
        broken.setattr(profiles, "create_profile", lambda name, description: (_ for _ in ()).throw(OSError("만들지 못했다")))
        with pytest.raises(OSError):
            provision.setup(profiles, load_roster(), OPTIONS)
    assert install_record.load_state()["profiles"] == {"haven-cmo": {"created": True}} and not profiles.profile_exists("haven-cmo")
    profiles.create_profile("haven-cmo", "사용자가 직접 만든 프로필")
    marker = profiles.profile_dir("haven-cmo") / "data"
    marker.write_text("보존", encoding="utf-8")
    theirs = (marker.parent / "config.yaml").read_bytes()

    if retry_setup:
        with pytest.raises(ProfileConflict) as conflict:
            provision.setup(profiles, load_roster(), OPTIONS)
        assert conflict.value.names == ["haven-cmo"]
        assert install_record.load_state()["profiles"] == {"haven-cmo": {"created": True}}
    provision.uninstall(profiles)

    assert marker.read_text(encoding="utf-8") == "보존" and (marker.parent / "config.yaml").read_bytes() == theirs
    assert "haven-cmo" not in profiles.deleted and not (marker.parent / "plugins").exists()


def test_a_profile_setup_makes_is_held_off_until_its_guard_is_confirmed(profiles):
    """setup 이 만드는 프로필도 꺼진 것으로 다루다가, 차단 훅이 실린 것을 확인하고서야 푼다(부록 F)."""
    seen = {}
    create = profiles.create_profile

    def creating(name, description):
        seen[name] = agents.standing(name)
        create(name, description)

    profiles.create_profile = creating

    provision.setup(profiles, load_roster(), OPTIONS)

    assert seen == dict.fromkeys(PROFILES, agents.DISABLED)
    assert profiles.reloaded == PROFILES
    assert {name: agents.standing(name) for name in PROFILES} == dict.fromkeys(PROFILES, agents.ACTIVE)
    assert "guard_pending" not in install_record.load_state()


def test_a_profile_whose_guard_was_not_confirmed_stays_held_across_setups_until_it_is(profiles):
    """확인하지 못한 프로필은 기록에 남는다. 다시 돌린 setup 이 그 프로필만 다시 확인하고, 그때까지 일을 맡기지 않는다."""
    profiles.unguarded["haven-performance"] = "떠 있는 게이트웨이가 Haven 차단 훅을 싣지 않았다"

    with pytest.raises(RuntimeError) as failure:
        provision.setup(profiles, load_roster(), OPTIONS)

    assert "haven-performance" in str(failure.value) and "차단 훅을 싣지 않았다" in str(failure.value)
    assert "haven-cmo" not in str(failure.value) and profiles.created == PROFILES, "설정은 끝까지 썼다"
    assert install_record.load_state()["guard_pending"] == ["haven-performance"]
    assert agents.standing("haven-performance") == agents.DISABLED and agents.standing("haven-cmo") == agents.ACTIVE
    with pytest.raises(StateError):
        agents.require_enabled("performance")
    agents.require_enabled("cmo")

    profiles.reloaded.clear()
    with pytest.raises(RuntimeError):
        provision.setup(profiles, load_roster(), OPTIONS)
    assert profiles.reloaded == ["haven-performance"], "다른 프로필의 플러그인은 다시 싣지 않는다"
    assert agents.standing("haven-performance") == agents.DISABLED

    profiles.unguarded.clear()
    provision.setup(profiles, load_roster(), OPTIONS)

    assert agents.standing("haven-performance") == agents.ACTIVE and "guard_pending" not in install_record.load_state()
    agents.require_enabled("performance")


def test_setup_confirming_the_guard_does_not_turn_on_an_agent_the_user_turned_off(profiles):
    profiles.unguarded["haven-performance"] = "떠 있는 게이트웨이가 Haven 차단 훅을 싣지 않았다"
    with pytest.raises(RuntimeError):
        provision.setup(profiles, load_roster(), OPTIONS)
    agents.set_disabled("performance", True)
    profiles.unguarded.clear()

    provision.setup(profiles, load_roster(), OPTIONS)

    assert "guard_pending" not in install_record.load_state()
    assert load_roster().by_id("performance").disabled and agents.standing("haven-performance") == agents.DISABLED


def test_setup_does_not_reload_the_plugins_of_profiles_that_were_already_there(profiles):
    """확인은 그 프로필의 플러그인을 다시 싣게 하고 그동안 훅이 빈다. 일하는 중일 수 있는 기존 프로필에는 하지 않는다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    profiles.reloaded.clear()

    provision.setup(profiles, load_roster(), OPTIONS)

    assert profiles.reloaded == []


def test_setup_holds_new_profiles_while_hermes_is_still_installing_plugins(profiles):
    profiles.settled = False

    with pytest.raises(RuntimeError) as failure:
        provision.setup(profiles, load_roster(), OPTIONS)

    assert "설치" in str(failure.value) and profiles.reloaded == [], "설치가 끝나기 전에는 다시 싣게 하지 않는다"
    assert install_record.load_state()["guard_pending"] == sorted(PROFILES)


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
    other = FakeProfiles(home / "other-hermes")
    with pytest.raises(WrongHermesHome, match="다른 Hermes 홈"):
        provision.setup(other, load_roster(), OPTIONS)


def test_uninstall_from_another_hermes_home_deletes_and_restores_nothing(profiles, home):
    """설치 기록은 계정에 하나다. 다른 Hermes 홈에서 uninstall 하면 그 홈의 같은 이름 프로필은 남의 것이다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    config_after_setup = (profiles.root() / "config.yaml").read_bytes()
    state_after_setup = install_record.load_state()
    other = FakeProfiles(home / "other-hermes")
    other.create_profile("haven-performance", "사용자가 직접 만든 프로필")

    with pytest.raises(WrongHermesHome) as refused:
        provision.uninstall(other)

    assert other.profile_exists("haven-performance") and other.deleted == []
    assert (profiles.root() / "config.yaml").read_bytes() == config_after_setup
    assert install_record.load_state() == state_after_setup
    assert str(profiles.root()) in str(refused.value)  # 어느 홈에서 실행해야 하는지 알려 준다

    provision.uninstall(profiles)  # 기록한 홈에서는 정상으로 되돌린다
    assert profiles.deleted == PROFILES
    assert install_record.load_state() is None


def test_a_setup_interrupted_while_creating_profiles_is_finished_by_the_next_run(profiles):
    original = (profiles.root() / "config.yaml").read_bytes()
    create = profiles.create_profile

    def fails_on_the_second(name, description):
        if len(profiles.created) == 1:
            raise RuntimeError("hermes profile create 실패")
        create(name, description)

    profiles.create_profile = fails_on_the_second
    with pytest.raises(RuntimeError):
        provision.setup(profiles, load_roster(), OPTIONS)
    assert profiles.created == ["haven-cmo"]

    profiles.create_profile = create
    provision.setup(profiles, load_roster(), OPTIONS)
    assert profiles.created == PROFILES

    provision.uninstall(profiles)
    assert profiles.deleted == PROFILES
    assert (profiles.root() / "config.yaml").read_bytes() == original


def test_the_same_home_reached_through_a_symlink_is_not_another_home(profiles, home):
    """macOS의 /tmp 와 /private/tmp 처럼 같은 폴더를 다른 경로로 불러도 정상으로 되돌린다."""
    provision.setup(profiles, load_roster(), OPTIONS)
    alias = home / "hermes-alias"
    alias.symlink_to(profiles.root(), target_is_directory=True)
    through_alias = FakeProfiles(alias)

    provision.setup(through_alias, load_roster(), OPTIONS)  # 거부하지 않는다
    provision.uninstall(through_alias)

    assert not profiles.profile_exists("haven-cmo")
    assert install_record.load_state() is None


def test_a_record_whose_hermes_home_was_deleted_can_be_cleared(profiles, home):
    """사용자가 런타임 폴더를 통째로 지운 뒤에도 다시 설치할 수 있어야 한다."""
    import shutil

    original_root = profiles.root()
    provision.setup(profiles, load_roster(), OPTIONS)
    shutil.rmtree(original_root)
    other = FakeProfiles(home / "other-hermes")
    (other.root() / "config.yaml").write_text("plugins:\n  enabled: []\n", encoding="utf-8")
    other.create_profile("haven-performance", "사용자가 직접 만든 프로필")
    other.created.clear()

    with pytest.raises(WrongHermesHome, match="기록만 치운다"):
        provision.setup(other, load_roster(), OPTIONS)

    report = provision.uninstall(other)

    assert install_record.load_state() is None
    assert other.profile_exists("haven-performance") and other.deleted == []
    assert "설치 기록만 지웠다. 지금 Hermes 홈은 건드리지 않았다." in report.lines
