"""Haven 마케팅 플러그인 패키지."""
from __future__ import annotations

from pathlib import Path

from ruamel.yaml import YAML

PLUGIN_NAME = "haven-marketing"

# 모든 Haven 에이전트에서 끄는 Hermes 도구셋: 터미널, 코드 실행, 일반 파일(PRD §3.2).
# 권한 화면에서도 켤 수 없다. 프로필 설정(agent.disabled_toolsets)과 차단 훅이 함께 쓴다.
LOCKED_TOOLSETS = ("terminal", "code_execution", "file")
# MVP에서 Haven 에이전트 4개 모두 기본으로 막는 도구(지휘자 결정). 위임은 `haven_start` 하나로 하고(칸반 카드),
# 반복 실행·스킬 수정·Hermes 메모리는 Haven 밖에 상태를 만든다. 도구셋 전체를 끌 수 있는 것은 프로필 설정에서도 끈다.
BLOCKED_TOOLS = ("delegate_task", "cronjob_manage", "skill_manage", "memory")
BLOCKED_TOOLSETS = ("delegation", "cronjob", "memory")  # `skills` 도구셋은 읽기 도구가 함께 있어 끄지 않는다
# Haven 실행이 실린 카드의 작업자가 직접 부를 수 없는 칸반 종료 도구(부록 C.1). 카드 상태는 Haven만 바꾼다.
KANBAN_TERMINAL_TOOLS = ("kanban_complete", "kanban_block", "kanban_schedule", "kanban_request_review",
                         "kanban_request_changes")


def plugin_dir() -> Path:
    """플러그인 폴더(plugin.yaml 이 있는 곳). 프로필별 링크를 거쳐 와도 실제 경로 하나로 모은다."""
    return Path(__file__).resolve().parent.parent


def read_yaml(path: Path) -> dict:
    """YAML 파일을 읽는다. Hermes 환경에는 PyYAML 이 없고 ruamel.yaml 이 있다."""
    return YAML(typ="safe").load(path.read_text(encoding="utf-8")) or {}


def manifest() -> dict:
    return read_yaml(plugin_dir() / "plugin.yaml")
