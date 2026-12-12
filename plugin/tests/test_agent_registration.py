"""추가·복제 저장이 끊겼을 때의 차단과 재시도(부록 F)."""
import errno

import pytest
from hermes_doubles import registered_guard

from haven_marketing import agents, hermes_host, roster
from haven_marketing.cli import install_record, provision
from haven_marketing.state.workspace import StateError

PROFILE = "haven-studio"
BODY = {"id": "studio", "name": "제작팀"}


@pytest.fixture
def installed(profiles, monkeypatch):
    provision.setup(profiles, None, provision.SetupOptions())
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    return profiles


@pytest.mark.parametrize("route", ["/agents", "/agents/cmo/clone"])
@pytest.mark.parametrize("failure", ["보류", "로스터", "생성 시작", "폴더 식별자"])
def test_failed_registration_is_never_active_and_can_be_retried(api, installed, monkeypatch, route, failure):
    before = install_record.load_state()
    save = install_record.save_state
    write = roster.atomic_write
    seen = []

    def interrupt(step):
        if step == failure and not seen:
            seen.append(agents.standing(PROFILE))
            raise OSError(errno.ENOSPC, "저장 공간 부족")

    def save_state(state):
        entry = state["profiles"].get(PROFILE)
        if entry is None:
            interrupt("보류")
        else:
            interrupt("폴더 식별자" if "directory" in entry else "생성 시작")
        save(state)

    def write_roster(path, data):
        interrupt("로스터")
        write(path, data)

    with monkeypatch.context() as broken:
        broken.setattr(install_record, "save_state", save_state)
        broken.setattr(roster, "atomic_write", write_roster)
        api.post(route, BODY, status=500)

    assert seen == [None if failure == "보류" else agents.DISABLED]
    assert all(row["id"] != "studio" for row in api.get("/agents")["agents"])
    assert not installed.profile_exists(PROFILE)
    assert install_record.load_state() == before
    with pytest.raises(StateError):
        agents.require_enabled("studio")
    assert api.post(route, BODY)["disabled"] is False


def test_persistent_write_failure_leaves_a_visible_agent_blocked(api, installed, monkeypatch, hermes, board):
    save = install_record.save_state

    guard = registered_guard(board, monkeypatch)
    hermes.profile = PROFILE

    def full(*args):
        raise OSError(errno.ENOSPC, "저장 공간 부족")

    with monkeypatch.context() as broken:
        def create_then_fail(state):
            if PROFILE in state["profiles"]:
                broken.setattr(roster, "atomic_write", full)
                full()
            save(state)

        broken.setattr(install_record, "save_state", create_then_fail)
        api.post("/agents", BODY, status=500)
    assert guard(tool_name="haven_read", args={}, session_id="s1")["action"] == "block"
    assert agents.standing(PROFILE) == agents.DISABLED
    assert next(a for a in api.get("/agents")["agents"] if a["id"] == "studio")["disabled"]
    with pytest.raises(StateError):
        agents.require_enabled("studio")
    provision.setup(installed, None, provision.SetupOptions())
    assert agents.standing(PROFILE) == agents.ACTIVE
