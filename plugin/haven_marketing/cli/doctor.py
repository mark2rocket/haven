"""`hermes haven doctor`: Hermes 최소 버전, 플러그인 로드, 프로필 구성을 점검한다(PRD §2.2).

연동 상태 점검은 연동 센터(M2)와 함께 들어온다.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import BLOCKED_TOOLSETS, LOCKED_TOOLSETS, PLUGIN_NAME, compat, hermes_host, read_yaml
from ..roster import Roster, packaged_ids
from ..state import layout
from . import install_record
from .provision import Profiles, same_hermes_home


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def _config(path: Path) -> dict:
    return read_yaml(path) if path.is_file() else {}


def _enabled(config: dict) -> bool:
    return PLUGIN_NAME in ((config.get("plugins") or {}).get("enabled") or [])


def _install_record_check(root: Path) -> Check:
    state = install_record.load_state()
    if state is None:
        return Check("설치 기록", False, "없음: `hermes haven setup` 을 실행한다")
    if not same_hermes_home(state["hermes_root"], root):
        return Check("설치 기록", False, f"다른 Hermes 홈의 기록이다: {state['hermes_root']} (지금 홈: {root})")
    return Check("설치 기록", True, str(layout.state_file()))


def run_checks(profiles: Profiles, roster: Roster, version: hermes_host.HermesVersion | None = None) -> list[Check]:
    checks: list[Check] = []
    if version is None:
        version = hermes_host.hermes_version()
    problems = compat.problems(version=version)
    checks.append(
        Check(
            "Hermes 버전",
            not problems,
            "; ".join(problems) or f"{version.version or '버전 표시 없음'} (최소 {compat.minimum_version()})",
        )
    )

    root = profiles.root()
    checks.append(
        Check("플러그인 활성화", _enabled(_config(root / "config.yaml")), f"{root / 'config.yaml'} 의 plugins.enabled")
    )
    checks.append(_install_record_check(root))

    absent = packaged_ids() - {agent.id for agent in roster.agents}
    if absent:
        checks.append(Check("기본 에이전트", False, f"roster.yaml에 기본 에이전트가 없다: {', '.join(sorted(absent))}"))

    for agent in roster.agents:
        home = profiles.profile_dir(agent.profile)
        if not home.is_dir():
            checks.append(Check(f"프로필 {agent.profile}", False, "없음: `hermes haven setup` 을 실행한다"))
            continue
        config = _config(home / "config.yaml")
        disabled = (config.get("agent") or {}).get("disabled_toolsets") or []
        missing = [toolset for toolset in (*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS) if toolset not in disabled]
        faults = []
        if not (home / "plugins" / PLUGIN_NAME / "plugin.yaml").is_file():
            faults.append("플러그인 연결 없음")
        if not _enabled(config):
            faults.append("플러그인 꺼짐")
        if missing:
            faults.append(f"켜져 있으면 안 되는 도구셋: {', '.join(missing)}")
        if ((config.get("tools") or {}).get("tool_search") or {}).get("enabled") != "off":
            faults.append("Haven 도구가 모델에 바로 보이지 않음 (tools.tool_search.enabled 가 off 가 아님)")
        if (config.get("plugins") or {}).get("isolation") not in (None, "in_process"):
            # 플러그인이 다른 프로세스에서 돌면 "누가 불렀는가"(활성 프로필)를 알 수 없다.
            faults.append("plugins.isolation 이 in_process 가 아님")
        checks.append(Check(f"프로필 {agent.profile}", not faults, "; ".join(faults) or "정상"))
    checks += _state_checks()
    return checks


def _state_checks() -> list[Check]:
    """Haven 데이터: 프로젝트마다 로그가 재생되는지와 버전 파일이 기록한 해시와 같은지, 끊긴 전역 계약 변경이 남았는지."""
    from ..contracts import changes
    from ..runner import engine
    from ..state import projects, versions
    from ..state.log import LogCorrupt
    from ..state.workspace import StateError, Workspace

    checks = []
    try:
        pending = changes.finish_pending()["pending"]  # 끊긴 변경을 이어서 끝낸다(부록 G)
        detail = "; ".join(f"{change}: {', '.join(slugs)}" for change, slugs in pending.items())
        checks.append(Check("전역 계약 변경", not pending, f"줄을 남기지 못한 프로젝트가 있다 ({detail})" if pending else "끊긴 변경 없음"))
    except (LogCorrupt, StateError, OSError) as error:
        checks.append(Check("전역 계약 변경", False, str(error)))
    for meta in projects.list_all():
        slug = meta["slug"]
        try:
            problems = versions.verify(Workspace(slug))
            waiting = [run for run in engine.list_runs(slug, active_only=True) if run["status"] in ("waiting_human", "interrupted")]
            detail = "; ".join(problems) or f"정상 (사람을 기다리는 실행 {len(waiting)}개)"
            checks.append(Check(f"프로젝트 {slug}", not problems, detail))
        except (LogCorrupt, StateError, OSError) as error:
            checks.append(Check(f"프로젝트 {slug}", False, f"{error} (`hermes haven doctor --reindex` 로 인덱스를 다시 만든다)"))
    return checks
