"""`hermes haven doctor` 점검."""
from __future__ import annotations

from haven_marketing import hermes_host
from haven_marketing.cli import doctor, provision
from haven_marketing.cli.provision import SetupOptions
from haven_marketing.roster import load_roster


def _failed(checks) -> list[str]:
    return [check.name for check in checks if not check.ok]


def test_everything_passes_after_setup(profiles, hermes):
    provision.setup(profiles, load_roster(), SetupOptions())
    assert _failed(doctor.run_checks(profiles, load_roster())) == []


def test_before_setup_it_points_at_setup(profiles, hermes):
    checks = doctor.run_checks(profiles, load_roster())
    assert _failed(checks) == [
        "플러그인 활성화",
        "설치 기록",
        "프로필 haven-cmo",
        "프로필 haven-researcher",
        "프로필 haven-planner",
        "프로필 haven-producer",
    ]
    assert all("hermes haven setup" in check.detail for check in checks if check.name.startswith("프로필"))


def test_a_reenabled_locked_toolset_is_reported(profiles, hermes):
    provision.setup(profiles, load_roster(), SetupOptions())
    config = profiles.profile_dir("haven-producer") / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("    - terminal\n", ""), encoding="utf-8")

    checks = {check.name: check for check in doctor.run_checks(profiles, load_roster())}
    assert not checks["프로필 haven-producer"].ok
    assert "terminal" in checks["프로필 haven-producer"].detail
    assert checks["프로필 haven-cmo"].ok


def test_deferred_tool_loading_turned_back_on_is_reported(profiles, hermes):
    """꺼 두지 않으면 Hermes가 Haven 도구를 모델의 도구 목록에서 빼서 작업자가 단계를 진행하지 못한다."""
    provision.setup(profiles, load_roster(), SetupOptions())
    config = profiles.profile_dir("haven-planner") / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace('enabled: "off"', "enabled: auto"), encoding="utf-8")

    checks = {check.name: check for check in doctor.run_checks(profiles, load_roster())}
    assert not checks["프로필 haven-planner"].ok
    assert "tools.tool_search.enabled" in checks["프로필 haven-planner"].detail


def test_an_old_hermes_fails_the_version_check(profiles, hermes):
    hermes.version = hermes_host.HermesVersion(version="1.0.1", commit="abc")
    checks = {check.name: check for check in doctor.run_checks(profiles, load_roster())}
    assert not checks["Hermes 버전"].ok
    assert "1.0.2 이상" in checks["Hermes 버전"].detail


def test_a_record_from_another_hermes_home_fails_the_check(profiles, hermes, home):
    from conftest import FakeProfiles

    provision.setup(profiles, load_roster(), SetupOptions())
    other = FakeProfiles(home / "other-hermes")
    (other.root() / "config.yaml").write_text("plugins:\n  enabled:\n    - haven-marketing\n", encoding="utf-8")

    checks = {check.name: check for check in doctor.run_checks(other, load_roster())}
    assert not checks["설치 기록"].ok
    assert str(profiles.root()) in checks["설치 기록"].detail


def test_blocked_toolsets_and_plugin_isolation_are_checked_per_profile(profiles, hermes):
    from ruamel.yaml import YAML

    provision.setup(profiles, load_roster(), SetupOptions())
    config_path = profiles.profile_dir("haven-cmo") / "config.yaml"
    config = YAML(typ="safe").load(config_path.read_text(encoding="utf-8"))
    assert {"terminal", "code_execution", "file", "delegation", "cronjob", "memory"} <= set(config["agent"]["disabled_toolsets"])
    config["agent"]["disabled_toolsets"].remove("delegation")
    config["plugins"]["isolation"] = "host"
    with config_path.open("w", encoding="utf-8") as file:
        YAML(typ="safe").dump(config, file)

    (failed,) = [check for check in doctor.run_checks(profiles, load_roster()) if not check.ok]
    assert failed.name == "프로필 haven-cmo" and "delegation" in failed.detail and "plugins.isolation" in failed.detail


def test_project_state_and_unfinished_global_contract_changes_are_checked(profiles, hermes, acme):
    import json

    from conftest import approved_brief

    from haven_marketing.state import layout

    provision.setup(profiles, load_roster(), SetupOptions())
    brief = approved_brief(acme)
    checks = {check.name: check for check in doctor.run_checks(profiles, load_roster())}
    assert checks["프로젝트 acme"].ok and checks["전역 계약 변경"].ok

    data_file = layout.version_dir("acme", "brief", brief, 1) / "data.json"
    data = json.loads(data_file.read_text(encoding="utf-8"))
    data["budget"]["amount"] = 1
    data_file.write_text(json.dumps(data), encoding="utf-8")  # 승인된 버전의 파일을 누가 고쳤다
    broken = {check.name: check for check in doctor.run_checks(profiles, load_roster())}["프로젝트 acme"]
    assert not broken.ok and "content_hash 와 다르다" in broken.detail
