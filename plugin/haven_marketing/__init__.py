"""Haven 마케팅 플러그인 패키지."""
from __future__ import annotations

from pathlib import Path

from ruamel.yaml import YAML

PLUGIN_NAME = "haven-marketing"

# 모든 Haven 에이전트에서 끄는 Hermes 도구셋: 터미널, 코드 실행, 일반 파일(PRD §3.2).
# 권한 화면에서도 켤 수 없다. 프로필 설정(agent.disabled_toolsets)과 차단 훅이 함께 쓴다.
LOCKED_TOOLSETS = ("terminal", "code_execution", "file")


def plugin_dir() -> Path:
    """플러그인 폴더(plugin.yaml 이 있는 곳). 프로필별 링크를 거쳐 와도 실제 경로 하나로 모은다."""
    return Path(__file__).resolve().parent.parent


def read_yaml(path: Path) -> dict:
    """YAML 파일을 읽는다. Hermes 환경에는 PyYAML 이 없고 ruamel.yaml 이 있다."""
    return YAML(typ="safe").load(path.read_text(encoding="utf-8")) or {}


def manifest() -> dict:
    return read_yaml(plugin_dir() / "plugin.yaml")
