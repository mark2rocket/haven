"""설정 파일 쓰기·되돌리기: 원본 바이트 복원과 키 단위 되돌리기."""
from __future__ import annotations

import pytest

from haven_marketing.cli import install_record
from haven_marketing.cli.install_record import ConfigConflict, ConfigWrites
from conftest import ROOT_CONFIG

WRITES = ConfigWrites(
    list_adds={"plugins.enabled": ["haven-marketing"], "skills.external_dirs": ["/opt/haven/skills"]},
    sets={"kanban.dispatch_interval_seconds": 5},
)


def _state(profiles) -> dict:
    return install_record.new_state("0.1.0", profiles.root())


def test_writes_land_and_keep_the_users_comments(profiles):
    config = profiles.root() / "config.yaml"
    install_record.apply_writes(config, WRITES)
    text = config.read_text(encoding="utf-8")
    assert "# 사용자가 쓴 주석" in text
    assert '"anthropic/claude"   # 따옴표와 주석을 지킨다' in text
    data = install_record._load(config.read_bytes())
    assert data["plugins"]["enabled"] == ["google", "haven-marketing"]
    assert data["skills"]["external_dirs"] == ["/opt/haven/skills"]
    assert data["kanban"] == {"failure_limit": 2, "dispatch_interval_seconds": 5}


def test_uninstall_restores_the_exact_original_bytes(profiles):
    config = profiles.root() / "config.yaml"
    original = config.read_bytes()
    state = _state(profiles)
    install_record.write_root_config(state, config, WRITES)
    assert config.read_bytes() != original

    assert install_record.restore_root_config(state) == {"result": "restored", "kept": []}
    assert config.read_bytes() == original


def test_running_setup_twice_still_restores_the_first_original(profiles):
    config = profiles.root() / "config.yaml"
    original = config.read_bytes()
    state = _state(profiles)
    install_record.write_root_config(state, config, WRITES)
    after_first = config.read_bytes()
    install_record.write_root_config(state, config, WRITES)
    assert config.read_bytes() == after_first  # 두 번째 실행은 파일을 바꾸지 않는다

    install_record.restore_root_config(state)
    assert config.read_bytes() == original


def test_a_file_the_user_edited_afterwards_only_loses_havens_values(profiles):
    config = profiles.root() / "config.yaml"
    state = _state(profiles)
    install_record.write_root_config(state, config, WRITES)
    edited = config.read_text(encoding="utf-8").replace("failure_limit: 2", "failure_limit: 9") + "mine: kept\n"
    config.write_text(edited, encoding="utf-8")

    assert install_record.restore_root_config(state) == {"result": "merged", "kept": []}
    data = install_record._load(config.read_bytes())
    assert data["plugins"]["enabled"] == ["google"]
    assert "skills" not in data  # Haven이 만든 빈 그릇은 지운다
    assert data["kanban"] == {"failure_limit": 9}
    assert data["mine"] == "kept"
    assert "# 사용자가 쓴 주석" in config.read_text(encoding="utf-8")


def test_a_value_the_user_changed_after_setup_is_kept_and_reported(profiles):
    config = profiles.root() / "config.yaml"
    state = _state(profiles)
    install_record.write_root_config(state, config, WRITES)
    config.write_text(
        config.read_text(encoding="utf-8").replace("dispatch_interval_seconds: 5", "dispatch_interval_seconds: 30"),
        encoding="utf-8",
    )

    assert install_record.restore_root_config(state) == {
        "result": "merged",
        "kept": ["kanban.dispatch_interval_seconds"],
    }
    assert install_record._load(config.read_bytes())["kanban"]["dispatch_interval_seconds"] == 30


def test_a_previous_value_haven_overwrote_comes_back(profiles):
    config = profiles.root() / "config.yaml"
    state = _state(profiles)
    install_record.write_root_config(state, config, ConfigWrites(sets={"kanban.failure_limit": 7}))
    config.write_text(config.read_text(encoding="utf-8") + "mine: kept\n", encoding="utf-8")

    install_record.restore_root_config(state)
    assert install_record._load(config.read_bytes())["kanban"]["failure_limit"] == 2


def test_a_config_file_haven_created_is_removed_again(home):
    config = home / "fresh" / "config.yaml"
    state = install_record.new_state("0.1.0", config.parent)
    install_record.write_root_config(state, config, WRITES)
    assert config.exists()

    assert install_record.restore_root_config(state)["result"] == "restored"
    assert not config.exists()


def test_boolean_looking_strings_are_quoted_for_yaml_1_1(profiles):
    """Hermes는 YAML 1.1로 읽는다. 따옴표 없는 off 는 불리언 False 가 된다."""
    config = profiles.root() / "config.yaml"
    install_record.apply_writes(config, ConfigWrites(sets={"tools.tool_search.enabled": "off"}))
    assert 'enabled: "off"' in config.read_text(encoding="utf-8")
    assert "toggle: off" in config.read_text(encoding="utf-8")  # 사용자의 기존 값은 그대로


def test_a_scalar_where_a_list_is_expected_is_refused_without_writing(profiles):
    config = profiles.root() / "config.yaml"
    config.write_text("plugins:\n  enabled: google\n", encoding="utf-8")
    before = config.read_bytes()
    with pytest.raises(ConfigConflict):
        install_record.apply_writes(config, WRITES)
    assert config.read_bytes() == before


def test_file_permissions_survive_a_write(profiles):
    config = profiles.root() / "config.yaml"
    config.chmod(0o600)
    install_record.apply_writes(config, WRITES)
    assert config.stat().st_mode & 0o777 == 0o600


def test_state_file_round_trips(profiles):
    state = _state(profiles)
    install_record.write_root_config(state, profiles.root() / "config.yaml", WRITES)
    install_record.save_state(state)
    assert install_record.load_state() == state
    install_record.clear_state()
    assert install_record.load_state() is None
