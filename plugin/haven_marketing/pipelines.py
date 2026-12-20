"""Haven이 배포하는 파이프라인과 사용자가 저장하는 내 지침(부록 C.4·F)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from . import settings
from .state import layout, lock
from .state.atomic import atomic_write
from .state.workspace import StateError, guard_path, read_regular


@dataclass(frozen=True)
class Pipeline:
    name: str
    description: str
    status: str
    playbooks: tuple[str, ...]
    request: str | None


DEFINITIONS = {
    "planning": Pipeline("기획", "브리프와 전략을 세우고 콘텐츠를 기획합니다.", "있음",
                         ("brief.create", "strategy.build", "content.plan"), "기획을 위해 브리프부터 시작해 주세요."),
    "research": Pipeline("리서치", "경쟁사와 대상 고객을 조사해 사실·추론·미확인을 나눠 정리합니다.", "있음",
                         ("research.run",), "경쟁사와 대상 고객을 조사해 주세요."),
    "media": Pipeline("미디어믹스", "매체 예산을 배분하고 홀드아웃 실험과 추적 표를 준비합니다.", "있음",
                      ("mix.plan", "lift.design", "tracking.build"), "미디어 플랜부터 만들어 주세요."),
    "production": Pipeline("컨텐츠 제작", "카피와 소재 브리프를 쓰고 소재를 합성하거나 가져옵니다.", "있음",
                           ("copy.write", "creative.brief", "asset.compose", "asset.import"), "카피 작성부터 시작해 주세요."),
    "analysis": Pipeline("분석", "증분 효과를 분석합니다. 매체 성과 분석은 아직 없습니다.", "일부",
                         ("lift.analyze",), "실험 결과로 증분 효과를 분석해 주세요."),
    "dashboard": Pipeline("대시보드", "아직 제공하지 않습니다.", "없음", (), None),
}


def definition(pipeline_id: str) -> Pipeline:
    if pipeline_id not in DEFINITIONS:
        raise StateError("없는 파이프라인")
    return DEFINITIONS[pipeline_id]


def _path(pipeline_id: str) -> Path:
    definition(pipeline_id)
    path = layout.pipeline_file(pipeline_id)
    guard_path(path)
    return path


def editable(pipeline_id: str) -> bool:
    path = _path(pipeline_id)
    directory = next(parent for parent in path.parents if parent.exists())
    return bool(DEFINITIONS[pipeline_id].playbooks and os.access(directory, os.W_OK | os.X_OK)
                and (not path.exists() or os.access(path, os.W_OK)))


def _validate(text: object) -> str:
    if not isinstance(text, str) or len(text) > settings.MAX_CUSTOM_INSTRUCTIONS:
        raise ValueError(f"내 지침은 {settings.MAX_CUSTOM_INSTRUCTIONS}자 이내의 글이어야 한다")
    text.encode("utf-8")
    return text if text.strip() else ""


def history(pipeline_id: str) -> list[str]:
    """배열의 첫 글이 1판이다. 빈 판도 남겨 다음 저장 때 번호를 재사용하지 않는다."""
    path = _path(pipeline_id)
    if not path.exists():
        return []
    try:
        items = json.loads(read_regular(path))
        if isinstance(items, list):
            return [_validate(item) for item in items]
    except ValueError:
        pass
    raise StateError("내 지침 기록을 읽을 수 없어 저장을 중단했다")


def save(pipeline_id: str, text: str) -> dict:
    path = _path(pipeline_id)
    text = _validate(text)
    with lock.locked(layout.config_dir()):
        if not editable(pipeline_id):
            raise StateError("이 파이프라인의 내 지침은 읽기 전용이다")
        items = history(pipeline_id)
        items.append(text)
        atomic_write(path, (json.dumps(items, ensure_ascii=False) + "\n").encode("utf-8"))
    return {"revision": len(items), "text": text}
