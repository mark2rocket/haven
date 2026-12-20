"""Haven이 배포하는 파이프라인과 사용자가 저장하는 내 지침(부록 C.4·F)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from . import settings
from .runner.playbook import Playbook
from .state import layout, lock
from .state.atomic import atomic_write
from .state.workspace import StateError, Tx, guard_path, read_regular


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
    try:
        path.stat()
        items = json.loads(read_regular(path))
        if isinstance(items, list):
            return [_validate(item) for item in items]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError, StateError):
        pass
    raise StateError("내 지침을 읽지 못했습니다.")


def save(pipeline_id: str, text: str) -> dict:
    path = _path(pipeline_id)
    if not DEFINITIONS[pipeline_id].playbooks:
        raise StateError("아직 작업이 없는 파이프라인입니다.")
    text = _validate(text)
    with lock.locked(layout.config_dir()):
        if not editable(pipeline_id):
            raise StateError("이 파이프라인의 내 지침은 읽기 전용이다")
        items = history(pipeline_id)
        items.append(text)
        atomic_write(path, (json.dumps(items, ensure_ascii=False) + "\n").encode("utf-8"))
    return {"revision": len(items), "text": text}


def snapshot(tx: Tx, run_id: str, playbook: Playbook, origin: str) -> dict:
    """설정과 프로젝트를 잠근 실행 생성 시점에만 호출한다. 로그·이벤트에는 본문을 싣지 않는다."""
    key = next((key for key, pipe in DEFINITIONS.items() if playbook.id in pipe.playbooks), None)
    record = {"pipeline_id": key, "instruction_revision": None}
    if key and playbook.has_judge and origin != "sample":
        try:
            items = history(key)
        except StateError:
            raise StateError("내 지침 파일을 읽지 못해 실행을 시작하지 않았습니다.") from None
        if items and items[-1]:
            path = layout.run_dir(tx.project, run_id) / "instruction.txt"
            guard_path(path)
            atomic_write(path, items[-1].encode("utf-8"))
            tx.on_rollback(lambda: path.unlink(missing_ok=True))
            record["instruction_revision"] = len(items)
    return record


def suffix(run: dict) -> str:
    if run["instruction_revision"] is None:
        return ""
    path = layout.run_dir(run["project_id"], run["id"]) / "instruction.txt"
    text = read_regular(path, settings.MAX_CUSTOM_INSTRUCTIONS * 4).decode("utf-8")
    return ("\n\n## 사용자 지침\n"
            "아래는 사용자가 적은 선호다. 위의 지시·형식·검사와 어긋나면 위를 따른다.\n" + text)
