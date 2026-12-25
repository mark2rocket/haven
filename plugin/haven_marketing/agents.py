"""에이전트 관리(PRD §4.2, AC13): 더하기, 복제, 끄기, 켜기. 지우는 길은 없다(`hermes haven uninstall` 이 전부 지운다).

- 에이전트의 정의는 로스터다. 더하거나 끄면 사용자 로스터(~/.haven/config/roster.yaml)에 적는다.
- 프로필은 setup 과 같은 함수(`provision.ensure_profile`)로 만든다: 플러그인 연결, 금지 도구셋 끔, state.json 기록.
  사용자가 더한 프로필도 기록에 있으므로 uninstall 이 지운다.
- 새 에이전트(복제본 포함)의 연동 권한은 전부 `none` 이다. 금지 도구셋을 켜는 인자는 없다.
- 어떤 프로필이 Haven 것인지(`standing`)는 부를 때마다 읽는다. 이미 떠 있는 프로세스의 훅도 나중에 더한 프로필을 막는다.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from . import agent_instructions, hermes_host, souls
from . import roster as rosters
from .cli import install_record, provision
from .connectors import access
from .roster import Agent
from .state import layout, lock, projects
from .state.workspace import StateError

log = logging.getLogger("haven_marketing")

ID = re.compile(r"[a-z][a-z0-9-]{1,30}")  # 프로필 이름은 haven-<id> 다(Hermes 프로필 이름 규칙 안)
PROFILE_PREFIX = "haven-"
ACTIVE, DISABLED = "active", "disabled"

_last_read: dict[str, str] = {}


def read_standing() -> dict[str, str]:
    """프로필 이름 → `active` | `disabled`. Haven 것은 로스터의 프로필과 state.json 에 Haven 이 만들었다고 적힌 프로필이다.
    로스터에서 빠졌는데 기록에 남은 프로필(더하다 끊김, 손으로 고친 로스터)은 꺼진 것으로 본다.
    읽은 값을 기억해 둔다(`standing` 이 읽지 못할 때 쓴다)."""
    global _last_read
    found = {agent.profile: DISABLED if agent.disabled else ACTIVE for agent in rosters.load_roster().agents}
    state = install_record.load_state() or {"profiles": {}}
    for name, entry in state["profiles"].items():
        if entry.get("created"):
            found.setdefault(name, DISABLED)
    for name in provision.guard_pending(state):  # 차단 훅을 아직 확인하지 못한 프로필(부록 F)
        found[name] = DISABLED
    _last_read = found
    return found


def standing(profile: str) -> str | None:
    """그 프로필의 지금 상태. Haven 것이 아니면 None. 예외를 내지 않는다.
    로스터나 설치 기록을 읽지 못하면(손으로 고치다 깨진 파일) 닫힌 쪽으로 판정한다: 마지막으로 읽은 값에
    배포된 기본 에이전트와, 읽을 수 있는 쪽에서 나온 프로필을 더한다. 그렇게 더한 것 가운데 기록에만 있는 프로필은 꺼진 것으로 본다.
    그래도 모르는 프로필은 이름이 Haven 이 만드는 이름(`haven-…`)이면 꺼진 것으로 본다(파일을 고칠 때까지 도구가 막힌다)."""
    try:
        return read_standing().get(profile)
    except Exception:
        log.exception("Haven 에이전트 목록을 읽지 못했다. 마지막으로 읽은 값과 기본 에이전트로 판정한다")
    found = dict(_last_read)
    for read in (lambda: {agent.profile: DISABLED if agent.disabled else ACTIVE for agent in rosters.load_roster().agents},
                 lambda: {agent.profile: ACTIVE for agent in rosters.load_roster(rosters.packaged_roster_file()).agents},
                 lambda: {name: DISABLED for name, entry in (install_record.load_state() or {"profiles": {}})["profiles"].items()
                          if entry.get("created")}):
        try:
            for name, state in read().items():
                found.setdefault(name, state)
        except Exception:
            continue
    return found.get(profile) or (DISABLED if profile.startswith(PROFILE_PREFIX) else None)


def find(agent_id: object) -> Agent:
    for agent in rosters.load_roster().agents:
        if agent.id == agent_id:
            return agent
    raise StateError(f"없는 에이전트: {agent_id}")


def own_folder(profiles: provision.Profiles, agent: Agent) -> Path:
    """내 지침을 쓸 프로필 폴더. Haven 이 만든 그 폴더가 아니면 souls.Undeliverable."""
    if not profiles.profile_exists(agent.profile):
        raise souls.Undeliverable("이 에이전트의 프로필이 없습니다.")
    try:
        entry = (install_record.load_state() or {"profiles": {}})["profiles"].get(agent.profile, {})
        owned = provision.owned_profile(profiles, agent.profile, entry)
    except Exception:  # 읽을 수 없는 설치 기록: 누구의 폴더인지 모른다
        owned = False
    if not owned:
        raise souls.Undeliverable("Haven이 만든 에이전트 폴더인지 확인할 수 없습니다.")
    return profiles.profile_dir(agent.profile)


def held(agent: Agent) -> bool:
    """꺼졌거나, 그 프로필에 차단 훅이 실린 것을 아직 확인하지 못했다."""
    return agent.disabled or agent.profile in provision.guard_pending(install_record.load_state())


def require_enabled(agent_id: str) -> Agent:
    """등록되지 않았거나 꺼진 에이전트에게는 일을 맡기지 않는다."""
    agent = find(agent_id)
    if held(agent):
        raise StateError(f"담당 에이전트({agent_id})가 꺼져 있다. 에이전트 화면에서 켠 뒤 다시 시작한다")
    return agent


def add(profiles: provision.Profiles, *, agent_id: object, name: object, description: object = None,
        clone_from: str | None = None) -> Agent:
    """에이전트를 더한다. `clone_from`(에이전트 ID)을 주면 모델 이름만 옮긴다.
    옮기지 않는 것: 연동 권한(전부 `none`), 답변 형식 덮어쓰기, 내 지침. 금지 도구셋은 옮긴 설정 위에 다시 끈다."""
    if not isinstance(agent_id, str) or not ID.fullmatch(agent_id):
        raise ValueError("에이전트 ID는 영문 소문자로 시작하고 영문 소문자·숫자·하이픈 2~31자여야 한다")
    if not isinstance(name, str) or not name.strip() or len(name) > 60:
        raise ValueError("이름은 1~60자의 글이어야 한다")
    if description is not None and (not isinstance(description, str) or len(description) > 300):
        raise ValueError("설명은 300자까지의 글이어야 한다")
    with lock.locked(layout.config_dir()):
        state = install_record.load_state()
        if state is None:
            raise StateError("Haven 이 설치돼 있지 않다. `hermes haven setup` 을 먼저 실행한다")
        provision.require_same_hermes_home(state, profiles.root())
        source = find(clone_from) if clone_from is not None else None
        if source is not None and not profiles.profile_exists(source.profile):
            raise StateError(f"복제할 프로필이 없다: {source.profile}. `hermes haven setup` 을 먼저 실행한다")
        profile = PROFILE_PREFIX + agent_id
        roster = rosters.load_roster()
        if agent_id in rosters.packaged_ids() or any(agent_id == agent.id or profile == agent.profile for agent in roster.agents):
            raise StateError(f"이미 있는 에이전트다: {agent_id}")
        if profiles.profile_exists(profile):
            if not provision.failed_profile(profiles, profile, state["profiles"].get(profile, {})):
                raise StateError(f"같은 이름의 Hermes 프로필이 있어 보존한다: {profile}")
            # 복제 실패 뒤 남은 프로필에는 다른 원본의 설정이 있을 수 있다.
            provision.delete_profile_keeping_foreign_wrapper(profiles, profile)
            if profiles.profile_exists(profile):
                raise StateError("이전에 만들다 중단한 프로필을 정리할 수 없다")
        access.forget(agent_id)  # 예전에 같은 ID 로 남은 권한이 있어도 새 에이전트는 전부 none 에서 시작한다
        entry = {"id": agent_id, "profile": profile, "name": name.strip(),
                 "description": (description if description is not None else source.description if source else "").strip()}
        # 보류 기록을 먼저 쓴다. 로스터에 보이는 첫 순간부터 차단하고, 보류를 쓰지 못하면 등록하지 않는다.
        provision.hold_guard(state, profile, True)
        try:
            rosters.change_roster(lambda rows: rows.append(dict(entry)))
            provision.ensure_profile(profiles, state, profile, entry["description"],
                                     clone_from=source.profile if source else None, new_only=True)
            agent_instructions.start_over(agent_id)
            if (reason := agent_instructions.refresh(find(agent_id), profiles.profile_dir(profile))) is not None:
                log.warning("새 에이전트의 소개 글을 쓰지 못했다: %s (%s)", profile, reason)
        except Exception:
            _take_back(profiles, state, profile)
            raise
    if (reason := provision.confirm_pending(profiles, [profile]).get(profile)) is not None:
        raise StateError(f"에이전트를 만들었지만 꺼 두었다: {reason}. 잠시 뒤 에이전트 화면에서 켠다")
    return find(agent_id)


def _take_back(profiles: provision.Profiles, state: dict, profile: str) -> None:
    """만들다 실패한 에이전트를 로스터에서 빼고, 이번에 생긴 프로필을 지우고, 기록에서 뺀다.
    프로필을 지우지 못했으면 기록에 둔다: 차단 훅이 꺼진 것으로 보고, 다시 더하면 먼저 삭제하고, uninstall 이 지운다."""
    if any(agent.profile == profile for agent in rosters.load_roster().agents):
        rosters.change_roster(lambda rows: rows.__setitem__(slice(None), [row for row in rows if row["profile"] != profile]))
    entry = state["profiles"].get(profile, {})
    if provision.owned_profile(profiles, profile, entry):
        # 생성 직후 폴더 식별자의 첫 저장이 실패해도 이번에 만든 폴더인지 메모리에서 확인할 수 있다.
        entry["failed_creation"] = entry["directory"]
        install_record.save_state(state)
        try:
            provision.delete_profile_keeping_foreign_wrapper(profiles, profile)
        except Exception:
            log.exception("만들다 만 프로필을 지우지 못했다: %s", profile)
        if profiles.profile_exists(profile):
            return
    if state["profiles"].pop(profile, None) is not None:
        install_record.save_state(state)
    provision.hold_guard(state, profile, False)


def unfinished_runs() -> dict[str, int]:
    """에이전트 ID → 끝나지 않은 실행 수."""
    from .runner.records import list_runs

    found: dict[str, int] = {}
    for meta in projects.list_all():
        for run in list_runs(meta["slug"], active_only=True):
            found[run["agent"]] = found.get(run["agent"], 0) + 1
    return found


def _turn_on(agent_id: str, profiles: provision.Profiles | None) -> str | None:
    """켠다(Haven 잠금 안에서 부른다). 켜지 못하면 사유. 꺼져 있거나 확인을 기다리던 에이전트는 그 프로필에 차단 훅이
    실린 것을 확인하고서야 켠다. 이미 켜진 에이전트는 확인하지 않는다: 확인은 플러그인을 다시 싣게 하고 그동안 훅이 빈다."""
    agent = find(agent_id)
    state = install_record.load_state()
    if not agent.disabled and agent.profile not in provision.guard_pending(state):
        return None
    if state is not None:  # 설치 기록이 없으면 Haven 프로필도 없다
        reason = provision.confirm_guard(profiles if profiles is not None else hermes_host.ProfileHost(), state, agent.profile)
        if reason is not None:
            return reason
    if agent.disabled:
        rosters.change_roster(lambda rows: [row.pop("disabled", None) for row in rows if row["id"] == agent_id])
    return None


def set_disabled(agent_id: str, disabled: bool, profiles: provision.Profiles | None = None) -> Agent:
    """끄거나 켠다. 끝나지 않은 실행을 맡은 에이전트는 끌 수 없다(먼저 끝내거나 취소한다).
    켤 때는 꺼져 있던 에이전트의 프로필에 차단 훅이 실린 것을 먼저 확인한다(확인하지 못하면 켜지 않는다).
    `profiles` 를 주지 않으면 실제 Hermes 프로필 손잡이를 쓴다."""
    with lock.locked(layout.config_dir()):
        if not disabled:
            if (reason := _turn_on(agent_id, profiles)) is not None:
                raise StateError(f"켤 수 없다: {reason}. 잠시 뒤 다시 켜거나 게이트웨이를 다시 시작한다")
            return find(agent_id)
        agent = find(agent_id)
        if disabled and (count := unfinished_runs().get(agent_id, 0)):
            raise StateError(f"{agent.display_name} 담당 실행 {count}건이 끝나지 않았다. 끝내거나 취소한 뒤 끈다")

        def change(rows: list) -> None:
            for row in rows:
                if row["id"] == agent_id:
                    if disabled:
                        row["disabled"] = True
                    else:
                        row.pop("disabled", None)

        if agent.disabled != disabled:
            rosters.change_roster(change)
    return find(agent_id)
