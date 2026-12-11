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
