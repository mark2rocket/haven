"""Haven 마케팅 플러그인 패키지."""
from __future__ import annotations

from pathlib import Path

from ruamel.yaml import YAML

PLUGIN_NAME = "haven-marketing"

# 도구 정책(부록 F): Haven 프로필은 기본 거부다. 아래 두 목록과 조건부 목록(KANBAN_TERMINAL_TOOLS)에 없는 도구는
# 차단 훅이 거부한다. Hermes가 나중에 더하는 도구, MCP 도구, 프로필 설정에서 다시 켠 도구셋의 도구도 여기 없으면 막힌다.
# 원칙은 PRD §3.2: 워크스페이스 쓰기는 Haven 도구로만, 외부로 나가는 읽기는 Haven 리서치 도구 하나로.
HAVEN_TOOLS = ("haven_start", "haven_next", "haven_submit", "haven_read", "haven_research_open", "haven_review_read",
               "haven_review_submit")
# 허용하는 Hermes 도구: 사용자에게 묻기, 세션 안의 할 일 메모, 스킬·지난 세션·칸반 읽기, 카드에 진행 알리기.
ALLOWED_HERMES_TOOLS = ("clarify", "todo_list", "skills_list", "session_search", "kanban_show", "kanban_list",
                        "kanban_heartbeat", "kanban_comment")
# 허용 도구 가운데 자기가 맡은 카드에만 되는 것. Hermes 는 댓글을 아무 카드에나 받고 다음 작업자의 시스템 프롬프트에
# 넣으므로, 그대로 두면 Haven 에이전트가 사용자의 다른 프로필(터미널이 있는) 카드에 지시문을 남길 수 있다.
OWN_CARD_TOOLS = ("kanban_comment",)
# 모든 Haven 에이전트에서 끄는 Hermes 도구셋: 터미널, 코드 실행, 일반 파일(PRD §3.2).
# 권한 화면에서도 켤 수 없다. 누가 프로필 설정에서 다시 켜도 그 도구는 허용 목록에 없어 훅이 막는다.
LOCKED_TOOLSETS = ("terminal", "code_execution", "file")
# 도구가 전부 거부되는 도구셋은 프로필 설정에서도 끈다(모델에게 보이지 않게). 위임은 `haven_start` 하나로 하고(칸반 카드),
# 반복 실행·Hermes 메모리는 Haven 밖에 상태를 만든다. `project`·`catalog` 는 Hermes 데스크톱의 작업 폴더 전환과
# 플러그인·스킬 설치 요청이다. `browser`·`web`·`search` 는 Haven 리서치 도구 밖의 외부 읽기이고(`browser_exec` 는
# 호스트에서 임의 코드를 돌린다), `connections` 는 MCP 서버 설치(임의 명령 실행)다. 나머지는 파일·외부 전송을 만든다.
# `skills`·`kanban` 도구셋은 허용하는 도구가 함께 있어 끄지 않고, `desktop_ui` 는 Hermes가 앱 채팅 세션에
# 프로필 설정과 무관하게 넣어서 끌 수 없다. 이 셋의 나머지 도구는 훅만 막는다.
BLOCKED_TOOLSETS = ("delegation", "cronjob", "memory", "project", "catalog", "browser", "connections", "web", "search",
                    "vision", "tts", "image_gen", "computer_use", "video", "video_gen", "x_search")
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
