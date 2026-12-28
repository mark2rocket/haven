"""설치 전체의 내 작업 정의. 판 번호는 보관·되살리기도 포함한 저장 순서다."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from . import agents, enums, playbooks, settings
from .contracts.custom_result import MAX_SECTIONS, MAX_TITLE
from .pipeline_definitions import Conflict, creation_key, single_line, valid_name, writable
from .state import layout, lock
from .state.atomic import atomic_write
from .state.workspace import StateError, guard_path, read_regular

_KEY = re.compile(r"task-[0-9a-f]{56}")
_FIELDS = {"name", "agent", "instruction", "sections", "reads"}
READ_TYPES = [kind for kind in enums.values("artifact_type") if kind not in ("custom_result", "performance_summary")]


def member(key: str) -> str:
    return "custom.run:" + key


def member_task(value: str) -> str | None:
    key = value.removeprefix("custom.run:")
    return key if key != value and _KEY.fullmatch(key) else None


def _path(key: str) -> Path:
    if not _KEY.fullmatch(key):
        raise StateError("없는 내 작업")
    return layout.custom_tasks_dir() / f"{key}.json"


def validated_fields(body: dict) -> dict:
    name = valid_name(body["name"])
    if not isinstance(body["agent"], str) or not body["agent"].strip():
        raise ValueError("담당 에이전트를 골라 주세요.")
    text = body["instruction"]
    if not isinstance(text, str) or not text.strip() or len(text) > settings.MAX_CUSTOM_INSTRUCTIONS:
        raise ValueError(f"작업 지시를 {settings.MAX_CUSTOM_INSTRUCTIONS}자 이내로 적어 주세요.")
    text.encode("utf-8")
    sections = body["sections"]
    if not isinstance(sections, list) or not 1 <= len(sections) <= MAX_SECTIONS:
        raise ValueError(f"항목을 1~{MAX_SECTIONS}개 적어 주세요.")
    sections = [single_line(s, MAX_TITLE, "항목 이름") for s in sections]
    if not all(sections) or len(set(sections)) != len(sections):
        raise ValueError("항목 이름을 빠짐없이 중복 없이 적어 주세요.")
    reads = body["reads"]
    if not isinstance(reads, list) or any(t not in READ_TYPES for t in reads) or len(set(reads)) != len(reads):
        raise ValueError("읽을 자료는 기존 산출물 유형에서 중복 없이 골라 주세요.")
    return dict(name=name, agent=body["agent"], instruction=text, sections=sections, reads=reads)


def _read(key: str) -> dict:
    path = _path(key)
    try:
        guard_path(path)
        path.stat()
        data = json.loads(read_regular(path))
        if (set(data) != {"request_hash", "versions"} or not re.fullmatch("[0-9a-f]{64}", data["request_hash"])
                or not isinstance(data["versions"], list) or not data["versions"]):
            raise ValueError
        for row in data["versions"]:
            if type(row["archived"]) is not bool or row != {**validated_fields(row), "archived": row["archived"]}:
                raise ValueError
        return data
    except FileNotFoundError:
        raise StateError("없는 내 작업") from None
    except (OSError, StateError, ValueError, KeyError, TypeError, RecursionError):
        raise StateError("내 작업 정의를 읽지 못했습니다.") from None


def get(key: str, *, history: bool = True) -> dict:
    rows = _read(key)["versions"]
    current = {"id": key, "revision": len(rows), **rows[-1]}
    if history:
        current["revisions"] = [{"revision": i, **rows[i - 1]} for i in range(len(rows), 0, -1)]
    return current


def list_tasks(include_archived: bool = False) -> list[dict]:
    folder = layout.custom_tasks_dir()
    guard_path(folder)
    tasks = []
    for path in sorted(folder.glob("*.json")):
        if not _KEY.fullmatch(path.stem):
            continue
        try:
            task = get(path.stem, history=False)
        except StateError as error:
            tasks.append({"id": path.stem, "definition_error": str(error)})
            continue
        if include_archived or not task["archived"]:
            tasks.append(task)
    return tasks


def _reserved(name: str) -> bool:
    return any(book["title"] == name for book in playbooks.catalog())


def select(name: str) -> dict:
    """실행 시작 때 설정 잠금 안에서만 이름을 푼다. 손상·중복된 이름은 선택지에서도 뺀다."""
    name = unicodedata.normalize("NFC", name.strip())
    choices = {}
    for task in list_tasks():
        if "name" in task and not _reserved(task["name"]):
            choices.setdefault(task["name"], []).append(task)
    if len(choices.get(name, [])) == 1:
        return choices[name][0]
    names = ", ".join(n for n, rows in choices.items() if len(rows) == 1) or "없음"
    raise StateError(f"이 이름으로 시작할 수 있는 내 작업을 하나로 정할 수 없습니다. 쓸 수 있는 이름은 {names}입니다.")


def _write(key: str, data: dict, row: dict):
    if not row["archived"] and (_reserved(row["name"]) or any(
            t["id"] != key and t.get("name") == row["name"] for t in list_tasks(include_archived=True))):
        raise StateError("이미 쓰는 작업 이름입니다.")
    path = _path(key)
    if not writable(path):
        raise StateError("내 작업 정의가 읽기 전용입니다.")
    data["versions"].append(row)
    atomic_write(path, (json.dumps(data, ensure_ascii=False) + "\n").encode())


def _new_row(body: dict) -> dict:
    fields = validated_fields(body)
    try:
        agents.require_enabled(fields["agent"])
    except StateError as error:
        raise StateError(f"맡길 수 없는 에이전트입니다. {error}") from None
    return {**fields, "archived": False}


def create(body: dict) -> dict:
    if set(body) != _FIELDS | {"request_key"}:
        raise ValueError("만들기 키와 내 작업 항목을 확인해 주세요.")
    key, digest = creation_key(body, "task-")
    with lock.locked(layout.config_dir()):
        path = _path(key)
        guard_path(path)
        if path.exists():
            if _read(key)["request_hash"] != digest:
                raise StateError("이미 다른 요청에 쓴 만들기 키입니다.")
        else:
            _write(key, {"request_hash": digest, "versions": []}, _new_row(body))
        return get(key)


def change(key: str, body: dict, archive: bool | None = None) -> dict:
    expected = {"base_revision"} if archive is not None else {"base_revision", *_FIELDS}
    if set(body) != expected or type(body["base_revision"]) is not int:
        raise ValueError("기준 판과 변경 항목을 확인해 주세요.")
    with lock.locked(layout.config_dir()):
        data = _read(key)
        rows = data["versions"]
        if body["base_revision"] != len(rows):
            raise Conflict(len(rows))
        if rows[-1]["archived"] != (archive is False):
            raise StateError("보관 상태를 확인해 주세요.")
        row = _new_row(body) if archive is None else {**rows[-1], "archived": archive}
        _write(key, data, row)
        return get(key)
