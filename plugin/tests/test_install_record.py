"""설정 파일 쓰기·되돌리기: 원본 바이트 복원과 키 단위 되돌리기."""
from __future__ import annotations

import pytest

from haven_marketing import read_yaml
from haven_marketing.cli import install_record
from haven_marketing.cli.install_record import ConfigConflict, ConfigWrites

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
    data = read_yaml(config)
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
    data = read_yaml(config)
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
    assert read_yaml(config)["kanban"]["dispatch_interval_seconds"] == 30


def test_a_previous_value_haven_overwrote_comes_back(profiles):
    config = profiles.root() / "config.yaml"
    state = _state(profiles)
    install_record.write_root_config(state, config, ConfigWrites(sets={"kanban.failure_limit": 7}))
    config.write_text(config.read_text(encoding="utf-8") + "mine: kept\n", encoding="utf-8")

    install_record.restore_root_config(state)
    assert read_yaml(config)["kanban"]["failure_limit"] == 2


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


def test_the_record_is_saved_before_the_config_file_is_touched(profiles, monkeypatch):
    """기록 저장이 실패하면 설정 파일은 바뀌지 않아야 한다. 반대 순서면 되돌릴 수 없는 변경이 남는다."""
    config = profiles.root() / "config.yaml"
    original = config.read_bytes()

    def disk_full(_state):
        raise OSError("state.json 을 쓸 수 없다")

    monkeypatch.setattr(install_record, "save_state", disk_full)
    with pytest.raises(OSError):
        install_record.write_root_config(_state(profiles), config, WRITES)

    assert config.read_bytes() == original


def test_an_interruption_after_the_record_but_before_the_write_loses_nothing(profiles, monkeypatch):
    config = profiles.root() / "config.yaml"
    original = config.read_bytes()
    real_write = install_record.atomic_write

    def power_cut(path, data):
        if path == config:
            raise OSError("쓰는 도중 끊김")
        real_write(path, data)

    monkeypatch.setattr(install_record, "atomic_write", power_cut)
    with pytest.raises(OSError):
        install_record.write_root_config(_state(profiles), config, WRITES)
    assert config.read_bytes() == original
    saved = install_record.load_state()
    assert saved is not None and saved["root_config"]["before_sha256"] == install_record.sha256(original)

    # 되돌리기: 파일이 원본 그대로이므로 그대로 둔다
    assert install_record.restore_root_config(saved) == {"result": "restored", "kept": []}
    assert config.read_bytes() == original

    # 다시 설치하면 처음 원본을 기준으로 이어 간다
    monkeypatch.setattr(install_record, "atomic_write", real_write)
    install_record.write_root_config(saved, config, WRITES)
    assert config.read_bytes() != original
    assert install_record.restore_root_config(install_record.load_state()) == {"result": "restored", "kept": []}
    assert config.read_bytes() == original


def test_a_failure_right_after_the_write_can_still_be_reverted(profiles, monkeypatch):
    config = profiles.root() / "config.yaml"
    original = config.read_bytes()

    def read_back_fails(_path, _writes):
        raise ConfigConflict("쓴 값을 다시 읽지 못했다")

    monkeypatch.setattr(install_record, "_verify_written", read_back_fails)
    with pytest.raises(ConfigConflict):
        install_record.write_root_config(_state(profiles), config, WRITES)
    assert config.read_bytes() != original  # 파일은 이미 바뀌었다

    assert install_record.restore_root_config(install_record.load_state()) == {"result": "restored", "kept": []}
    assert config.read_bytes() == original
