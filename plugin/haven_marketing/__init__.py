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
# `kanban_create` 는 작업자가 아무 프로필(잠금이 없는 사용자의 프로필 포함)에게 카드를 맡기는 길이라 위임과 같이 막는다.
BLOCKED_TOOLS = ("delegate_task", "cronjob_manage", "skill_manage", "memory", "kanban_create")
# `skills`·`kanban` 도구셋은 필요한 도구가 함께 있어 끄지 않는다. `project`·`catalog` 는 Hermes 데스크톱의
# 작업 폴더 전환과 플러그인·스킬 설치 요청이다(앱 채팅 세션에 접혀 들어온다). Haven 프로젝트와 다른 개념이다(부록 B).
BLOCKED_TOOLSETS = ("delegation", "cronjob", "memory", "project", "catalog")
# Hermes가 앱 채팅 세션(source=gui)에 프로필 설정과 무관하게 넣는 도구셋(데스크톱의 터미널·미리보기 창 제어).
# 프로필 설정으로 끌 수 없어서 호출만 막는다. Haven 앱에는 그 창들이 없다.
GUARD_ONLY_TOOLSETS = ("desktop_ui",)
# 차단 훅이 도구 이름으로 풀어 막는 도구셋 전부. 하나라도 Hermes에 없으면 플러그인을 올리지 않는다(compat).
GUARDED_TOOLSETS = (*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS, *GUARD_ONLY_TOOLSETS)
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
