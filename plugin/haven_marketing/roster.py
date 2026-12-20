"""에이전트 로스터: Hermes 프로필을 만드는 원본(PRD §4.1, 부록 A).

배포된 원본(profiles/roster.yaml)은 기본 에이전트 4개다. 사용자가 에이전트를 더하거나 끄면(PRD §4.2)
사용자 로스터(~/.haven/config/roster.yaml)에 적고, 그 파일이 있으면 그것이 원본이다.
"""
from __future__ import annotations

import io
import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Callable

from ruamel.yaml import YAML

from . import plugin_dir, read_yaml
from .state import layout
from .state.atomic import atomic_write


@cache
def _display_names() -> dict[str, str]:
    path = plugin_dir() / "agent-names.json"
    if not path.is_file():
        path = plugin_dir().parent / "desktop/src/agent-names.json"
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Agent:
    id: str
    profile: str
    name: str
    description: str
    disabled: bool = False  # 꺼진 에이전트: 도구를 쓸 수 없고 일을 맡지 않는다(부록 F의 에이전트 관리)

    @property
    def display_name(self) -> str:
        return _display_names().get(self.id, self.name)


@dataclass(frozen=True)
class Roster:
    agents: tuple[Agent, ...]

    def profile_names(self) -> frozenset[str]:
        return frozenset(agent.profile for agent in self.agents)

    def id_of(self, profile: str) -> str | None:
        """그 프로필의 에이전트 ID. Haven 프로필이 아니면 None."""
        return next((agent.id for agent in self.agents if agent.profile == profile), None)

    def by_id(self, agent_id: str) -> Agent:
        for agent in self.agents:
            if agent.id == agent_id:
                return agent
        raise KeyError(agent_id)


def packaged_roster_file() -> Path:
    """저장소의 profiles/roster.yaml. 배포 묶음에서는 플러그인 폴더 안 profiles/ 에 둔다."""
    for candidate in (plugin_dir() / "profiles" / "roster.yaml", plugin_dir().parent / "profiles" / "roster.yaml"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("roster.yaml 을 찾지 못했다 (profiles/roster.yaml)")


def _current_file() -> Path:
    return layout.roster_file() if layout.roster_file().is_file() else packaged_roster_file()


def _parse(data: dict, path: Path) -> Roster:
    agents = tuple(
        Agent(id=row["id"], profile=row["profile"], name=row["name"], description=row.get("description", ""),
              disabled=row.get("disabled") is True)
        for row in data.get("agents", [])
    )
    if not agents:
        raise ValueError(f"로스터에 에이전트가 없다: {path}")
    for label, values in (("프로필 이름", [agent.profile for agent in agents]), ("에이전트 ID", [agent.id for agent in agents])):
        if len(set(values)) != len(values):
            raise ValueError(f"로스터에 같은 {label}이 두 번 있다: {path}")
    return Roster(agents=agents)


def load_roster(path: Path | None = None) -> Roster:
    """사용자 로스터(~/.haven/config/roster.yaml)가 있으면 그것을, 없으면 배포된 원본을 읽는다."""
    path = path or _current_file()
    return _parse(read_yaml(path), path)


def packaged_ids() -> frozenset[str]:
    """배포된 원본에 있는 기본 에이전트의 ID."""
    return frozenset(agent.id for agent in load_roster(packaged_roster_file()).agents)


def change_roster(change: Callable[[list], None]) -> Roster:
    """사용자 로스터를 고쳐 쓴다(없으면 배포된 원본에서 시작한다). 주석과 순서를 지킨다.
    `change` 는 에이전트 줄의 목록을 그 자리에서 고친다. 부르는 쪽이 설정 폴더 잠금을 잡는다."""
    yaml = YAML()
    yaml.indent(mapping=2, sequence=4, offset=2)
    data = yaml.load(_current_file().read_text(encoding="utf-8"))
    change(data["agents"])
    buffer = io.BytesIO()
    yaml.dump(data, buffer)
    roster = _parse(YAML(typ="safe").load(buffer.getvalue().decode("utf-8")), layout.roster_file())  # 쓰기 전에 본다
    atomic_write(layout.roster_file(), buffer.getvalue())
    return roster
