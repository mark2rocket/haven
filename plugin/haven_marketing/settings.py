"""운용 방식과 답변 형식 설정(부록 H). 답변 형식 우선순위: 에이전트 > 프로젝트(`project.json`) > 전역(`settings.json`). 키 단위로 덮어쓴다.

전역 파일 하나에 전역 값과 에이전트별 덮어쓰기를 함께 둔다:
`{ "team_mode": "team", "response_format": {…}, "agents": { "<에이전트 ID>": { "response_format": {…} } } }`
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .state import layout, lock, projects
from .state.atomic import atomic_write
from .state.transitions import REVIEW_SECONDS, REVIEW_SECONDS_MAX, REVIEW_SECONDS_MIN, STALL_SECONDS
from .state.workspace import StateError

DEFAULT_RESPONSE_FORMAT = {
    "conclusion_first": True, "key_summary": True, "cite_sources": True, "separate_fact_inference": True,
    "custom_instructions": "",
}
MAX_CUSTOM_INSTRUCTIONS = 2000


def check_response_format(value: object, *, partial: bool) -> dict:
    """답변 형식 값의 모양을 본다. partial 이면 일부 키만 있어도 된다(덮어쓰기)."""
    if not isinstance(value, dict):
        raise ValueError("response_format 은 객체여야 한다")
    unknown = set(value) - set(DEFAULT_RESPONSE_FORMAT)
    if unknown:
        raise ValueError(f"response_format 에 없는 키: {', '.join(sorted(unknown))}")
    if not partial and set(value) != set(DEFAULT_RESPONSE_FORMAT):
        raise ValueError(f"response_format 에 빠진 키: {', '.join(sorted(set(DEFAULT_RESPONSE_FORMAT) - set(value)))}")
    for key, item in value.items():
        if key == "custom_instructions":
            if not isinstance(item, str) or len(item) > MAX_CUSTOM_INSTRUCTIONS:
                raise ValueError(f"custom_instructions 는 {MAX_CUSTOM_INSTRUCTIONS}자 이내의 글이어야 한다")
        elif not isinstance(item, bool):
            raise ValueError(f"{key} 는 true 또는 false 여야 한다")
    return value


def _read() -> dict:
    path = layout.settings_file()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _write(change) -> dict:
    with lock.locked(layout.config_dir()):
        stored = _read()
        change(stored)
        atomic_write(layout.settings_file(), (json.dumps(stored, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return stored


def stall_seconds() -> dict[str, int]:
    """정체 임계치(부록 C.1): 단계 유형 → 초. `settings.json` 의 `stall_seconds` 가 기본값을 덮어쓴다."""
    stored = _read().get("stall_seconds", {})
    if not isinstance(stored, dict) or any(
            key not in STALL_SECONDS or isinstance(value, bool) or not isinstance(value, int) or value < 1
            for key, value in stored.items()):
        raise ValueError(f"settings.json 의 stall_seconds 는 {', '.join(STALL_SECONDS)} 의 초(양의 정수)여야 한다")
    return {**STALL_SECONDS, **stored}


def review_seconds() -> int:
    """CMO 검수 한도(초): 넘기면 의견 없이 위로 올린다. `settings.json` 의 `review_seconds` 가 기본값을 덮어쓴다.
    끄는 값은 없다: 정수가 아니거나 하한·상한 밖이면 기본값(REVIEW_SECONDS)을 쓴다(잘못 적은 값이 조회를 막지 않는다)."""
    stored = _read().get("review_seconds", REVIEW_SECONDS)
    if isinstance(stored, bool) or not isinstance(stored, int) or not REVIEW_SECONDS_MIN <= stored <= REVIEW_SECONDS_MAX:
        return REVIEW_SECONDS
    return stored


def _team_mode(stored: dict) -> str:
    mode = stored.get("team_mode", "team")
    if mode not in ("team", "solo"):
        raise ValueError("team_mode는 team 또는 solo여야 한다")
    return mode


def _global_settings(stored: dict) -> dict:
    return {"team_mode": _team_mode(stored),
            "response_format": {**DEFAULT_RESPONSE_FORMAT, **stored.get("response_format", {})}}


def load_global() -> dict:
    return _global_settings(_read())


def save_global(settings: object) -> dict:
    if not isinstance(settings, dict) or not settings or set(settings) - {"response_format", "team_mode"}:
        raise ValueError("전역 설정은 response_format과 team_mode 중 하나 이상만 받는다")
    if "response_format" in settings:
        check_response_format(settings["response_format"], partial=False)

    def update(stored: dict) -> None:
        stored.update(settings)
        _team_mode(stored)

    return _global_settings(_write(update))


def load_agent(agent: str) -> dict:
    """그 에이전트가 덮어쓴 키만."""
    return {"response_format": _read().get("agents", {}).get(agent, {}).get("response_format", {})}


def save_agent(agent: str, settings: object) -> dict:
    if not isinstance(settings, dict) or set(settings) != {"response_format"}:
        raise ValueError("설정은 { \"response_format\": {…} } 모양이어야 한다")
    value = check_response_format(settings["response_format"], partial=True)
    _write(lambda stored: stored.setdefault("agents", {}).setdefault(agent, {}).update(response_format=value))
    return load_agent(agent)


def response_format(agent: str | None = None, project: str | None = None) -> dict:
    """지금 적용되는 답변 형식: 전역 위에 프로젝트, 그 위에 에이전트의 값을 키 단위로 덮는다."""
    merged = load_global()["response_format"]
    of_project: dict = {}
    if project:
        try:
            of_project = check_response_format(
                (projects.load(project).get("settings") or {}).get("response_format", {}), partial=True)
        except StateError:
            pass  # 없는 프로젝트나 손으로 고쳐 깨진 값은 건너뛴다. 답변을 막지 않는다
    if agent:
        of_agent = load_agent(agent)["response_format"]
        if _has_instructions(agent):  # 에이전트의 자유 글은 내 지침으로 합쳐졌다. 전역과 프로젝트의 글은 적은 대로 적용된다
            of_agent = {key: value for key, value in of_agent.items() if key != "custom_instructions"}
        return {**merged, **of_project, **of_agent}
    return {**merged, **of_project}


def _has_instructions(agent: str) -> bool:
    """그 에이전트의 내 지침을 저장한 적이 있는가(빈 판도 저장이다). 그 뒤로는 옮겨 올 글(free_text)을 겹쳐 적용하지 않는다."""
    try:
        return os.path.lexists(layout.agent_instructions_file(agent))
    except ValueError:  # 손으로 고친 로스터의 ID: 내 지침을 둘 수 없다
        return False


def free_text(agent: str) -> dict | None:
    """내 지침으로 옮겨 올, 그 에이전트의 자유 입력 글. 전역과 프로젝트의 글은 그 자리에 남아 계속 적용되므로 옮기지 않는다."""
    text = load_agent(agent)["response_format"].get("custom_instructions", "")
    return {"text": text, "source": "agent"} if text.strip() else None


def folder_root() -> Path:
    return Path(_read().get("folder_root", Path.home() / "Haven")).expanduser()


def save_folder_root(root: Path) -> None:
    _write(lambda stored: stored.update(folder_root=str(root)))
