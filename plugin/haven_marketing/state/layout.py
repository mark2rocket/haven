"""Haven 데이터의 위치(부록 A). Path A·B 모두 사용자 HOME 아래 ~/.haven 이다."""
from __future__ import annotations

import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

# 폴더 이름이 되는 ID(프로젝트 slug, 산출물·증거·실행 ID)의 모양. 경로를 벗어나는 값을 막는다.
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def check_id(value: object, what: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{what} 형식이 맞지 않는다: {value!r} (영문 소문자·숫자로 시작, 소문자·숫자·_·- 64자 이내)")
    return value


def haven_home() -> Path:
    return Path.home() / ".haven"


def state_file() -> Path:
    """Haven이 Hermes에 쓴 설정 기록. 제거 시 복원에 쓴다."""
    return haven_home() / "state.json"


def runtime_dir() -> Path:
    """Path A 전용 Hermes 홈."""
    return haven_home() / "runtime"


def config_dir() -> Path:
    return haven_home() / "config"


def roster_file() -> Path:
    return config_dir() / "roster.yaml"


def settings_file() -> Path:
    return config_dir() / "settings.json"


def connectors_file() -> Path:
    return config_dir() / "connectors.json"


def access_file() -> Path:
    return config_dir() / "access.json"


def global_contracts_dir() -> Path:
    return config_dir() / "contracts"


def folder_records_dir() -> Path:
    return haven_home() / "folders"


def db_file() -> Path:
    """인덱스 DB. 파일과 state_log 에서 다시 만들 수 있다."""
    return (_seeding or haven_home()) / "db" / "haven.sqlite"


def app_dir() -> Path:
    """Haven 앱(셸) 자체 데이터."""
    return haven_home() / "app"


def plugin_copy_dir() -> Path:
    """Path A: 앱에 든 플러그인(배포 묶음)을 복사해 둔 자리. scripts/haven-bootstrap.sh 가 쓰고 런타임이 여기를 잇는다."""
    return haven_home() / "plugin"


def workspaces_dir() -> Path:
    return (_seeding or haven_home()) / "workspaces"


# 샘플 프로젝트를 만드는 동안만 켜진다(sample.py). 그동안 워크스페이스와 인덱스는 seed_dir() 아래를 가리킨다.
_seeding: Path | None = None


def seed_dir() -> Path:
    """설치가 샘플 프로젝트를 만드는 자리(부록 A). 설치 절차만 쓰고, 다 만든 것만 workspaces/ 로 옮긴다."""
    return haven_home() / "seed"


def sample_mark() -> Path:
    """샘플 프로젝트를 넣었다(또는 넣지 않기로 했다)는 표식(부록 A). 있으면 설치는 샘플을 다시 만들지 않는다."""
    return haven_home() / "sample.json"


@contextmanager
def seeding() -> Iterator[Path]:
    """이 안에서 만드는 프로젝트와 인덱스는 seed_dir() 아래에 생긴다. 설정(config/)은 그대로 읽는다."""
    global _seeding
    if _seeding is not None:
        raise RuntimeError("샘플을 만드는 중에 다시 시작할 수 없다")
    _seeding = seed_dir()
    try:
        yield _seeding
    finally:
        _seeding = None


def workspace_dir(project_slug: str) -> Path:
    return workspaces_dir() / project_slug


def project_file(project_slug: str) -> Path:
    return workspace_dir(project_slug) / "project.json"


def project_contracts_dir(project_slug: str) -> Path:
    return workspace_dir(project_slug) / "contracts"


def artifact_dir(project_slug: str, artifact_type: str, artifact_id: str) -> Path:
    return workspace_dir(project_slug) / "artifacts" / artifact_type / artifact_id


def version_dir(project_slug: str, artifact_type: str, artifact_id: str, version: int) -> Path:
    return artifact_dir(project_slug, artifact_type, artifact_id) / f"v{version}"


def source_file(project_slug: str, source_id: str) -> Path:
    return workspace_dir(project_slug) / "sources" / f"{source_id}.png"


def evidence_dir(project_slug: str, evidence_id: str) -> Path:
    return workspace_dir(project_slug) / "evidence" / evidence_id


def run_dir(project_slug: str, run_id: str) -> Path:
    return workspace_dir(project_slug) / "runs" / run_id


def exports_dir(project_slug: str) -> Path:
    return workspace_dir(project_slug) / "exports"


def state_log_file(project_slug: str) -> Path:
    """추가 전용. 상태 변화의 원본(부록 J)."""
    return workspace_dir(project_slug) / "state_log.jsonl"


def pipeline_file(pipeline_id: str) -> Path:
    return config_dir() / "pipelines" / f"{check_id(pipeline_id, '파이프라인 ID')}.json"


def agent_instructions_file(agent_id: str) -> Path:
    return config_dir() / "agent-instructions" / f"{check_id(agent_id, '에이전트 ID')}.json"


def agent_delivery_file(agent_id: str) -> Path:
    """내 지침을 SOUL.md 에 쓴 기록. 지워도 지침과 판은 그대로다."""
    return haven_home() / "agent-deliveries" / f"{check_id(agent_id, '에이전트 ID')}.json"


def custom_tasks_dir() -> Path:
    return config_dir() / "custom-tasks"


def custom_pipelines_dir() -> Path:
    return config_dir() / "custom-pipelines"
