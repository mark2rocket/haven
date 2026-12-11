"""Haven 데이터의 위치(부록 A). Path A·B 모두 사용자 HOME 아래 ~/.haven 이다."""
from __future__ import annotations

from pathlib import Path


def haven_home() -> Path:
    return Path.home() / ".haven"


def state_file() -> Path:
    """Haven이 Hermes에 쓴 설정 기록. 제거 시 복원에 쓴다."""
    return haven_home() / "state.json"


def roster_file() -> Path:
    return haven_home() / "config" / "roster.yaml"


def workspace_dir(project_slug: str) -> Path:
    return haven_home() / "workspaces" / project_slug


def run_dir(project_slug: str, run_id: str) -> Path:
    return workspace_dir(project_slug) / "runs" / run_id
