"""Haven이 배포하는 파이프라인과 사용자가 저장하는 내 지침(부록 C.4·F)."""
from __future__ import annotations

import json
from pathlib import Path

from . import playbooks, settings
from .pipeline_definitions import DEFINITIONS, definition, select, writable
from .runner.playbook import Playbook
from .state import layout, lock
from .state.atomic import atomic_write
from .state.workspace import StateError, Tx, guard_path, read_regular


def _path(pipeline_id: str) -> Path:
    definition(pipeline_id)
    path = layout.pipeline_file(pipeline_id)
    guard_path(path)
    return path


def _applies(pipeline_id: str) -> bool:
    """판단 작업이 하나라도 있어야 지침이 어딘가에 붙는다."""
    return any(playbooks.find(key).has_judge for key in definition(pipeline_id).playbooks)


def editable(pipeline_id: str) -> bool:
    path = _path(pipeline_id)
    pipe = definition(pipeline_id)
    return bool(pipe.playbooks and not pipe.archived and _applies(pipeline_id) and writable(path))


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


class Conflict(StateError):
    def __init__(self, revision: int):
        super().__init__(f"내 지침이 다른 화면에서 {revision}판으로 바뀌었습니다. 다시 읽어 주세요.")
        self.revision = revision


def save(pipeline_id: str, text: str, base_revision: int | None = None) -> dict:
    """base_revision은 화면이 본 판이다. 그 뒤 다른 글이 저장됐으면 덮어쓰지 않는다(같은 글은 덮어쓸 것이 없다)."""
    path = _path(pipeline_id)
    if not definition(pipeline_id).playbooks:
        raise StateError("아직 작업이 없는 파이프라인입니다.")
    if not _applies(pipeline_id):
        raise StateError("이 파이프라인에는 내 지침이 적용되는 작업이 없습니다.")
    text = _validate(text)
    with lock.locked(layout.config_dir()):
        if not editable(pipeline_id):
            raise StateError("이 파이프라인의 내 지침은 읽기 전용이다")
        items = history(pipeline_id)
        if base_revision is not None and base_revision != len(items) and text != (items[-1] if items else None):
            raise Conflict(len(items))
        items.append(text)
        atomic_write(path, (json.dumps(items, ensure_ascii=False) + "\n").encode("utf-8"))
    return {"revision": len(items), "text": text}


def snapshot(tx: Tx, run_id: str, playbook: Playbook, origin: str, key: str | None) -> dict:
    """설정과 프로젝트를 잠근 실행 생성 시점에만 호출한다. 로그·이벤트에는 본문을 싣지 않는다."""
    record = {"pipeline_id": key, "definition_revision": definition(key).revision if key else None,
              "instruction_revision": None}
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
