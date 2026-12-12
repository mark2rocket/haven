"""Hermes 호환성 검사(부록 G: 최소 버전 불일치는 로드 때 거부하고 doctor 로 안내한다).

Hermes는 plugin.yaml 의 requires_hermes 를 로드 전에 직접 검사한다. 하지만 버전을 읽지 못하면
(태그 없는 체크아웃) 그 검사를 통과시키므로, 여기서 한 번 더 본다. 버전을 모를 때는 쓰는 표면이
실제로 있는지로 판정한다.
"""
from __future__ import annotations

from . import BLOCKED_TOOLSETS, LOCKED_TOOLSETS, hermes_host, manifest

# 플러그인이 ctx 에서 쓰는 등록 함수. 하나라도 없으면 에이전트 표면을 올리지 않는다.
REQUIRED_CONTEXT_METHODS = ("register_tool", "register_hook", "register_cli_command", "dispatch_tool",
                            "register_system_prompt_section")


def parse_version(text: str) -> tuple[int, int, int]:
    parts = text.strip().lstrip("v").split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError(f"X.Y.Z 형식이 아닌 버전: {text!r}")
    return int(parts[0]), int(parts[1]), int(parts[2])


def minimum_version() -> str:
    """plugin.yaml 의 requires_hermes 가 원본이다. Haven은 `>=X.Y.Z` 한 가지 형식만 쓴다."""
    spec = str(manifest()["requires_hermes"]).strip()
    if not spec.startswith(">="):
        raise ValueError(f"requires_hermes 는 '>=X.Y.Z' 여야 한다: {spec!r}")
    minimum = spec[2:].strip()
    parse_version(minimum)
    return minimum


def problems(ctx=None, version: hermes_host.HermesVersion | None = None) -> list[str]:
    """호환되지 않는 이유 목록. 비어 있으면 호환된다."""
    found: list[str] = []
    minimum = minimum_version()
    if version is None:
        version = hermes_host.hermes_version()
    if version.version is not None:
        try:
            too_old = parse_version(version.version) < parse_version(minimum)
        except ValueError:
            too_old = False  # 읽을 수 없는 버전은 아래 표면 검사에 맡긴다
        if too_old:
            found.append(f"Hermes {version.version} 은 지원하지 않는다. {minimum} 이상이 필요하다.")
    if ctx is not None:
        missing = [name for name in REQUIRED_CONTEXT_METHODS if not callable(getattr(ctx, name, None))]
        if missing:
            found.append(f"Hermes 플러그인 API에 없는 함수: {', '.join(missing)}")
    try:
        hermes_host.tool_names((*LOCKED_TOOLSETS, *BLOCKED_TOOLSETS))
    except Exception as error:  # 도구셋 이름이 바뀌면 프로필 설정에서 끄는 것이 헛돈다(훅은 기본 거부라 그래도 막는다)
        found.append(f"금지 도구셋을 Hermes에서 찾지 못했다: {error}")
    try:
        hermes_host.guard_surface()
    except Exception as error:  # 없으면 새 프로필에 차단 훅이 실렸는지 확인할 수 없다(에이전트를 켜지 못한다)
        found.append(f"차단 훅 확인에 쓰는 Hermes 함수를 찾지 못했다: {error}")
    return found
