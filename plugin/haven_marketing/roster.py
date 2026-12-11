"""에이전트 로스터: Hermes 프로필을 만드는 원본(PRD §4.1, 부록 A)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import plugin_dir, read_yaml
from .state import layout


@dataclass(frozen=True)
class Agent:
    id: str
    profile: str
    name: str
    description: str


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


def load_roster(path: Path | None = None) -> Roster:
    """사용자 로스터(~/.haven/config/roster.yaml)가 있으면 그것을, 없으면 배포된 원본을 읽는다."""
    if path is None:
        path = layout.roster_file() if layout.roster_file().is_file() else packaged_roster_file()
    data = read_yaml(path)
    agents = tuple(
        Agent(id=row["id"], profile=row["profile"], name=row["name"], description=row.get("description", ""))
        for row in data.get("agents", [])
    )
    if not agents:
        raise ValueError(f"로스터에 에이전트가 없다: {path}")
    profiles = [agent.profile for agent in agents]
    if len(set(profiles)) != len(profiles):
        raise ValueError(f"로스터에 같은 프로필 이름이 두 번 있다: {path}")
    return Roster(agents=agents)
