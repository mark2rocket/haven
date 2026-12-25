"""`hermes haven setup · update · uninstall` 의 본체.

setup 이 Hermes에 쓰는 것 (PRD §2.1)
- 루트 설정 파일: 플러그인 활성화, 스킬 경로, (지정하면) 칸반 디스패처 주기. state.json 에 기록한다.
- 로스터의 에이전트마다 프로필 하나(기본 4개와 사용자가 더한 것). 프로필마다 플러그인을 연결·활성화하고 금지 도구셋을 끈다.
  플러그인의 도구와 훅은 프로필 단위로 로드되므로 프로필마다 필요하다.
  사용자가 화면에서 더한 에이전트(haven_marketing.agents)도 같은 함수(`ensure_profile`)로 만들고 state.json 에 기록한다.

uninstall 은 state.json 에 적힌 것만 되돌린다. Haven 데이터(~/.haven/workspaces 등)는 건드리지 않는다.
"""
from __future__ import annotations

import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .. import BLOCKED_TOOLSETS, LOCKED_TOOLSETS, PLUGIN_NAME, agent_instructions, hermes_host, manifest, plugin_dir, read_yaml
from ..roster import Roster, load_roster
from ..state import layout, lock
from ..state.workspace import StateError
from . import install_record
from .install_record import ConfigWrites


class Profiles(Protocol):
    """setup 이 Hermes 프로필에 대해 쓰는 동작. 실제 구현은 hermes_host.ProfileHost."""

    def root(self) -> Path: ...
    def profile_dir(self, name: str) -> Path: ...
    def profile_exists(self, name: str) -> bool: ...
    def create_profile(self, name: str, description: str) -> None: ...

    def plugins_settled(self) -> bool: ...

    def guard_reason(self, name: str) -> str | None: ...
    def delete_profile(self, name: str) -> None: ...


class ProfileConflict(Exception):
    """Haven이 만들지 않은 같은 이름의 프로필이 이미 있다(PRD §2.2: 멈추고 묻는다)."""

    def __init__(self, names: list[str]):
        super().__init__(
            "같은 이름의 프로필이 이미 있고 Haven이 만든 그 폴더라고 확인할 수 없다(설치 기록에 없거나, 만들다 실패했거나, "
            "기록에 폴더 식별자가 없거나, Haven이 만든 뒤 다른 폴더로 바뀌었다): "
            + ", ".join(names)
            + ". 아무것도 바꾸지 않았다. 그 프로필을 지우거나 이름을 바꾼 뒤 다시 실행한다."
        )
        self.names = names


class WrongHermesHome(RuntimeError):
    """state.json 이 다른 Hermes 홈에 설치한 기록이다. 이 홈에서는 설치도 제거도 하지 않는다."""

    def __init__(self, recorded: str, current: Path):
        self.recorded = recorded
        if Path(recorded).is_dir():
            how = f"그 홈({recorded})을 쓰는 Hermes 에서 `hermes haven uninstall` 을 실행한다."
        else:
            how = "그 홈은 이제 없다. 여기서 `hermes haven uninstall` 을 실행하면 기록만 치운다(이 홈은 건드리지 않는다)."
        super().__init__(
            f"Haven 설치 기록({layout.state_file()})은 다른 Hermes 홈의 것이다: {recorded}\n"
            f"지금 Hermes 홈은 {current} 이다. 여기서는 아무것도 바꾸지 않았다.\n{how}"
        )


class MissingInstallation(StateError):
    """설치 기록이 필요한 작업인데 기록이 없다."""


class GuardUnconfirmed(RuntimeError):
    def __init__(self, profiles: list[str]):
        super().__init__(
            "설정은 썼지만 차단 훅이 실렸는지 확인하지 못한 프로필이 있다: " + ", ".join(profiles)
            + ". 게이트웨이를 다시 시작한 뒤 `hermes haven setup` 을 다시 실행하거나 에이전트 화면에서 켠다."
            " 그때까지 이 에이전트들은 꺼진 것으로 다룬다(일을 맡기지 않고 도구가 막힌다)."
        )


def guard_pending(state: dict | None) -> list[str]:
    """차단 훅이 실린 것을 아직 확인하지 못한 프로필(state.json 의 `guard_pending`). 여기 있는 프로필은 꺼진 것으로 다룬다."""
    return list((state or {}).get("guard_pending") or [])


def hold_guard(state: dict, name: str, held: bool) -> None:
    """프로필을 `guard_pending` 에 넣거나 뺀다. 비면 키를 지운다."""
    names = sorted({*guard_pending(state), name} if held else set(guard_pending(state)) - {name})
    if names:
        state["guard_pending"] = names
    else:
        state.pop("guard_pending", None)
    install_record.save_state(state)


def configured(profiles: Profiles, name: str) -> bool:
    """그 프로필에 Haven 잠금이 다 쓰였다: 플러그인 연결, 플러그인 켜짐, 금지 도구셋 꺼짐."""
    try:
        config = read_yaml(profiles.profile_dir(name) / "config.yaml") or {}
    except Exception:  # 없는 파일, 깨진 YAML
        return False
    enabled = (config.get("plugins") or {}).get("enabled") or []
    disabled = (config.get("agent") or {}).get("disabled_toolsets") or []
    return ((_profile_plugin_link(profiles, name) / "plugin.yaml").is_file() and PLUGIN_NAME in enabled
            and {*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS} <= set(disabled))


def confirm_guard(profiles: Profiles, state: dict, name: str) -> str | None:
    """그 프로필에 차단 훅이 실린 것을 확인하고 `guard_pending` 에서 뺀다. 못 하면 사유(그대로 남는다).
    Haven 잠금 안에서, 방금 읽은 `state` 로 부른다. 떠 있는 게이트웨이가 없으면 확인할 훅이 없으므로, 그 전에
    프로필이 Haven 이 만든 그 폴더이고 잠금이 다 쓰였는지를 먼저 본다(만들다 만 프로필은 풀지 않는다)."""
    entry = state["profiles"].get(name, {})
    if "failed_creation" in entry or not owned_profile(profiles, name, entry) or not configured(profiles, name):
        return "프로필을 만들고 구성하는 일이 끝나지 않았다(`hermes haven setup` 을 다시 실행한다)"
    if (reason := profiles.guard_reason(name)) is not None:
        return reason
    if name in guard_pending(state):
        hold_guard(state, name, False)
    return None


def same_hermes_home(recorded: str, root: Path) -> bool:
    """같은 폴더인지 본다. 심볼릭 링크(/tmp 와 /private/tmp)나 끝의 슬래시 차이는 같은 홈이다."""
    return Path(recorded).resolve() == root.resolve()


def require_same_hermes_home(state: dict, root: Path) -> None:
    if not same_hermes_home(state["hermes_root"], root):
        raise WrongHermesHome(state["hermes_root"], root)


@dataclass
class SetupOptions:
    skills_dir: Path | None = None  # skills.external_dirs 에 등록할 스킬 폴더
    dispatch_interval: int | None = None  # Path A: 칸반 디스패처 주기(초)를 줄인다


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)

    def add(self, line: str) -> None:
        self.lines.append(line)


def packaged_skills_dir() -> Path | None:
    """기본 스킬 팩 폴더. 배포 묶음은 플러그인 폴더 안, 저장소에서는 그 옆에 있다."""
    for candidate in (plugin_dir() / "skills", plugin_dir().parent / "skills"):
        if candidate.is_dir():
            return candidate
    return None


def _profile_plugin_link(profiles: Profiles, name: str) -> Path:
    return profiles.profile_dir(name) / "plugins" / PLUGIN_NAME


def _profile_writes(skills_dirs: list[str]) -> ConfigWrites:
    writes = ConfigWrites(
        list_adds={"plugins.enabled": [PLUGIN_NAME], "agent.disabled_toolsets": [*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS]},
        # Hermes는 플러그인 도구를 기본으로 "필요할 때 불러오는 도구"로 돌려 모델의 도구 목록에서 뺀다.
        # Haven 에이전트는 Haven 도구를 매번 써야 하므로 목록에 바로 보이게 한다.
        sets={"tools.tool_search.enabled": "off", "skills.inline_shell": False},
    )
    if skills_dirs:
        writes.list_adds["skills.external_dirs"] = list(skills_dirs)  # 스킬 경로는 프로필별 설정이다
    return writes


def directory_id(path: Path) -> list[int] | None:
    """이름이 같은 다른 폴더를 삭제하지 않도록 실제 디렉터리만 식별한다."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode):
        return None
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", 0)]


def failed_profile(profiles: Profiles, name: str, entry: dict) -> bool:
    identity = entry.get("failed_creation")
    return bool(entry.get("created") and identity and identity == directory_id(profiles.profile_dir(name)))


def owned_profile(profiles: Profiles, name: str, entry: dict) -> bool:
    """지금 폴더가 Haven 이 만든 그 폴더다: 만든 직후 기록에 남긴 식별자(`directory`)와 같다.
    `created` 는 만들기 전에 적으므로 "만드는 중"까지만 말한다. 식별자가 없는 기록(만들다 실패, 식별자를 남기기 전 버전)은
    소유를 입증하지 못한다: 같은 이름의 폴더가 있어도 구성하지도 지우지도 않는다."""
    identity = entry.get("directory")
    return bool(entry.get("created") and identity and identity == directory_id(profiles.profile_dir(name)))


def ensure_profile(profiles: Profiles, state: dict, name: str, description: str, *, clone_from: str | None = None,
                   new_only: bool = False) -> bool:
    """Haven 프로필 하나를 있게 하고 구성한다: 플러그인 연결, 금지 도구셋 끔, setup 이 등록한 스킬 경로.
    새로 만들었으면 True. `clone_from` 은 새로 만들 때만 쓰인다(그 프로필의 모델 이름만 옮긴다)."""
    created = not profiles.profile_exists(name)
    if new_only and not created:
        raise ProfileConflict([name])
    writes = _profile_writes(state.get("skills_dirs", []))
    if created:
        if clone_from:
            model = hermes_host.profile_model(profiles.profile_dir(clone_from))
            if model:
                writes.sets["model.default"] = model
        # 만들기 전에 기록한다. 도중에 끊겨도 다음 실행이 이 프로필을 Haven 것으로 안다(uninstall 이 지운다).
        state["profiles"][name] = {"created": True}
        install_record.save_state(state)
        profiles.create_profile(name, description)
        # 생성 명령이 성공해야 이번 요청의 폴더임을 안다. 그 폴더의 식별자를 남긴다: setup 과 uninstall 은 이 폴더만 건드린다.
        identity = directory_id(profiles.profile_dir(name))
        if not identity:
            raise ProfileConflict([name])
        state["profiles"][name]["directory"] = identity
        install_record.save_state(state)
    elif not owned_profile(profiles, name, state["profiles"].get(name, {})):
        raise ProfileConflict([name])
    _link_plugin(_profile_plugin_link(profiles, name))
    install_record.apply_writes(profiles.profile_dir(name) / "config.yaml", writes)
    _carry_managed_marker(profiles.root(), profiles.profile_dir(name))
    return created


def confirm_pending(profiles: Profiles, held: list[str]) -> dict[str, str]:
    """잠금 밖에서 설치를 기다린 뒤 여전히 보류 중인 프로필만 확인하고 실패 사유를 돌려준다."""
    if not held:
        return {}
    settled = profiles.plugins_settled()
    failures = {}
    with lock.locked(layout.config_dir()):
        current = install_record.load_state()
        if current is None:
            raise MissingInstallation("플러그인 설치를 기다리는 동안 Haven 설치 기록이 사라졌다")
        require_same_hermes_home(current, profiles.root())
        for name in held:
            if name not in guard_pending(current):
                continue  # 먼저 끝난 켜기가 확인한 프로필을 다시 실으면 차단 훅이 잠시 빈다.
            if not settled:
                failures[name] = "Hermes가 기본 플러그인을 설치하는 일이 끝나지 않았다"
            elif (reason := confirm_guard(profiles, current, name)) is not None:
                failures[name] = reason
    return failures


def setup(profiles: Profiles, roster: Roster | None, options: SetupOptions, *, update: bool = False) -> Report:
    """설치와 갱신이 같은 길을 탄다. CLI는 로스터도 잠금 안에서 읽는다."""
    # state.json 전체를 저장하므로 읽을 때부터 추가·켜기·제거와 같은 잠금을 잡는다.
    with lock.locked(layout.config_dir()):
        state = install_record.load_state()
        if state is None:
            if update:
                raise MissingInstallation("설치 기록이 없다. 먼저 `hermes haven setup` 을 실행한다.")
            state = install_record.new_state(str(manifest()["version"]), profiles.root())
        report, held = _configure(profiles, roster if roster is not None else load_roster(), options, state)

    failures = confirm_pending(profiles, held)
    if failures:
        raise GuardUnconfirmed([f"{name}({reason})" for name, reason in failures.items()])
    return report


def _configure(profiles: Profiles, roster: Roster, options: SetupOptions, state: dict) -> tuple[Report, list[str]]:
    """설정과 설치 기록을 함께 쓰고, 이번 로스터에서 아직 훅을 확인해야 할 프로필을 돌려준다."""
    report = Report()
    root = profiles.root()
    require_same_hermes_home(state, root)

    # 쓰기 전에 충돌을 먼저 본다. 충돌이 있으면 아무것도 쓰지 않는다.
    conflicts = [
        agent.profile
        for agent in roster.agents
        if profiles.profile_exists(agent.profile) and (
            "failed_creation" in state["profiles"].get(agent.profile, {})
            or not owned_profile(profiles, agent.profile, state["profiles"].get(agent.profile, {})))
    ]
    if conflicts:
        raise ProfileConflict(conflicts)

    root_writes = ConfigWrites(list_adds={"plugins.enabled": [PLUGIN_NAME]})
    skills_dir = options.skills_dir or packaged_skills_dir()
    # 프로필에도 같은 경로를 쓴다. 나중에 더하는 에이전트가 같은 값을 받도록 기록에 둔다.
    state["skills_dirs"] = [str(skills_dir.resolve())] if skills_dir is not None else []
    if state["skills_dirs"]:
        root_writes.list_adds["skills.external_dirs"] = list(state["skills_dirs"])
    if options.dispatch_interval is not None:
        root_writes.sets["kanban.dispatch_interval_seconds"] = options.dispatch_interval
    install_record.write_root_config(state, root / "config.yaml", root_writes)
    report.add(f"설정 기록: {root / 'config.yaml'}")

    for agent in roster.agents:
        if not profiles.profile_exists(agent.profile):
            hold_guard(state, agent.profile, True)  # 만들기 전에 적는다: 차단 훅을 확인할 때까지 꺼진 것으로 다룬다(부록 F)
        if ensure_profile(profiles, state, agent.profile, agent.description):
            report.add(f"프로필 생성: {agent.profile}")
        if (reason := agent_instructions.refresh(agent, profiles.profile_dir(agent.profile))) is not None:
            report.add(f"! {agent.profile} 의 소개 글과 내 지침을 쓰지 못했다: {reason}")
        report.add(f"프로필 구성: {agent.profile} (플러그인 연결, 금지 도구셋 {', '.join((*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS))})")

    state["plugin_version"] = str(manifest()["version"])
    install_record.save_state(state)
    pending = guard_pending(state)
    return report, [agent.profile for agent in roster.agents if agent.profile in pending]


def _link_plugin(link: Path) -> None:
    """프로필의 플러그인 연결이 지금 실행 중인 플러그인 폴더를 가리키게 한다.
    플러그인 자리가 바뀌면(앱을 옮김, 다른 경로로 다시 설치) 예전 연결은 끊긴 채 남으므로 다시 잇는다.
    연결이 아니라 실제 폴더가 있으면 사용자가 둔 것이라 건드리지 않는다."""
    if link.is_symlink():
        if link.resolve() == plugin_dir():
            return
        link.unlink()
    elif link.exists():
        return
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(plugin_dir(), target_is_directory=True)


def _carry_managed_marker(root: Path, profile_dir: Path) -> None:
    """Haven 전용 Hermes(루트에 `.managed` 표식)라면 프로필에도 같은 표식을 둔다.
    Hermes는 표식을 프로필 홈에서 찾기 때문에, 없으면 `hermes -p <프로필> update` 가 막히지 않는다."""
    marker = root / ".managed"
    if marker.is_file() and not (profile_dir / ".managed").exists():
        (profile_dir / ".managed").write_bytes(marker.read_bytes())


def uninstall(profiles: Profiles) -> Report:
    with lock.locked(layout.config_dir()):
        report = Report()
        state = install_record.load_state()
        if state is None:
            report.add("되돌릴 기록이 없다 (state.json 없음).")
        else:
            _revert_installation(profiles, state, report)
        return report


def _revert_installation(profiles: Profiles, state: dict, report: Report) -> None:
    # 기록은 계정에 하나다. 다른 Hermes 홈의 기록으로 이 홈의 프로필을 지우면 남의 것을 지운다.
    if not same_hermes_home(state["hermes_root"], profiles.root()):
        if Path(state["hermes_root"]).is_dir():
            raise WrongHermesHome(state["hermes_root"], profiles.root())
        # 기록된 홈이 통째로 지워졌다. 되돌릴 대상이 없으니 기록만 치운다. 막아 두면 다시 설치할 길이 없다.
        install_record.clear_state()
        report.add(f"기록된 Hermes 홈이 이제 없다: {state['hermes_root']}")
        report.add("설치 기록만 지웠다. 지금 Hermes 홈은 건드리지 않았다.")
        return

    from . import model

    if model.managed_by_haven(profiles.root()):
        model.remove_connections(profiles, state)

    for name, entry in state["profiles"].items():
        if not entry.get("created"):
            continue
        if profiles.profile_exists(name):
            if "failed_creation" in entry and not failed_profile(profiles, name, entry):
                report.add(f"생성 실패 뒤 바뀐 프로필 보존: {name}")
                continue
            if "failed_creation" not in entry and not owned_profile(profiles, name, entry):
                report.add(f"Haven이 만든 폴더인지 확인할 수 없는 프로필 보존: {name} "
                           "(설치 기록의 폴더 식별자가 없거나 지금 폴더와 달라 지우지 않았다)")
                continue
            delete_profile_keeping_foreign_wrapper(profiles, name)
            report.add(f"프로필 삭제: {name}")

    restored = install_record.restore_root_config(state)
    if restored["result"] == "restored":
        report.add("설정 파일을 설치 전 내용 그대로 복원했다.")
    elif restored["result"] == "merged":
        report.add("설정 파일이 설치 뒤에 바뀌어서 Haven이 쓴 값만 뺐다.")
        for dotted in restored["kept"]:
            report.add(f"  사용자가 바꾼 값이라 그대로 둠: {dotted}")
    elif restored["result"] == "missing":
        report.add("설정 파일이 없어 되돌릴 것이 없다.")

    install_record.clear_state()


def delete_profile_keeping_foreign_wrapper(profiles: Profiles, name: str) -> None:
    """Hermes의 프로필 삭제는 ~/.local/bin/<이름> 래퍼도 지운다. Haven은 래퍼를 만들지 않으므로
    그 자리에 파일이 있으면 남의 것이다. 지워졌으면 되살린다."""
    wrapper = Path.home() / ".local" / "bin" / name
    saved = (wrapper.read_bytes(), wrapper.stat().st_mode & 0o7777) if wrapper.is_file() else None
    try:
        profiles.delete_profile(name)
    finally:
        if saved is not None and not wrapper.exists():
            wrapper.write_bytes(saved[0])
            wrapper.chmod(saved[1])
