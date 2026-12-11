"""계약 바꾸기(부록 E·F): 저장, 어휘 추가. 버전을 올리고 로그에 남기고, 지워진 어휘를 쓰던 버전에 근거 낡음을 건다.

변경 분류: 추가는 기존 산출물에 영향이 없다. 삭제·개명은 그 어휘를 쓴 버전에 근거 낡음을 건다.
전역 계약을 바꾸면 모든 프로젝트의 로그에 한 줄씩 남는다(전역 로그는 없다).
"""
from __future__ import annotations

import json

from ..state import hashing, layout, lock, machine
from ..state.atomic import atomic_write
from ..state.workspace import Ctx, Workspace
from . import store
from .store import GLOBAL, PROJECT, ContractError


def _members(value: object, base: str = "") -> dict[str, object]:
    """객체 안의 모든 자리(JSON 포인터) → 값. 객체는 안으로 들어가고 그 밖의 값은 잎이다."""
    if not isinstance(value, dict):
        return {base: value}
    found: dict[str, object] = {base: {}} if base else {}
    for key, item in value.items():
        found.update(_members(item, f"{base}/{hashing.pointer_escape(key)}"))
    return found


def summarize(before: dict, after: dict) -> dict:
    """두 계약 내용의 차이: 생긴 자리, 없어진 자리(삭제·개명), 값이 바뀐 자리. 하위 자리는 맨 위 것만 적는다."""
    old, new = _members(before), _members(after)

    def top(pointers: set[str]) -> list[str]:
        return sorted(pointer for pointer in pointers if pointer.rsplit("/", 1)[0] not in pointers)

    return {
        "added": top(set(new) - set(old)),
        "removed": top(set(old) - set(new)),
        "changed": sorted(pointer for pointer in set(old) & set(new) if old[pointer] != new[pointer] and pointer != "/version"),
    }


def _projects() -> list[str]:
    root = layout.workspaces_dir()
    return sorted(path.name for path in root.iterdir() if (path / "project.json").is_file()) if root.is_dir() else []


def _write(name: str, scope: str, project: str | None, content: dict) -> None:
    atomic_write(store.path(name, scope, project), (json.dumps(content, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _log_change(tx, name: str, scope: str, before_version: int | None, content: dict, summary: dict) -> None:
    tx.emit(
        "contract.changed", {"kind": "contract", "id": name},
        hashes={"content_hash": hashing.json_hash(content)},
        detail={"scope": scope, "from_version": before_version, "to_version": content["version"], **summary},
    )
    machine.refresh_vocab_stale(tx, store.load(tx.project))


def put(name: str, content: dict, ctx: Ctx, *, project: str | None = None, expected_version: int | None = None) -> dict:
    """계약을 저장한다. project 를 주면 프로젝트 덮어쓰기 파일, 아니면 전역 파일이다.
    version 은 여기서 올린다(받은 값은 쓰지 않는다). expected_version 을 주면 그 사이 바뀌었을 때 거부한다."""
    scope = PROJECT if project else GLOBAL
    target = store.path(name, scope, project)  # 범위가 맞지 않으면 여기서 거부된다
    if not isinstance(content, dict):
        raise ContractError(["계약 내용은 JSON 객체여야 한다"])

    def prepare() -> tuple[dict, dict, dict, int | None]:
        existing = store.read_layer(name, scope, project)
        base = (store.read_layer(name, GLOBAL) or store.default(name)) if scope == PROJECT else None
        current_version = existing["version"] if existing else None if scope == PROJECT else store.default(name)["version"]
        if expected_version is not None and expected_version != current_version:
            raise ContractError([f"그 사이 계약이 바뀌었다 (지금 버전 {current_version}, 고친 기준 {expected_version})"])
        new = {**content, "version": (current_version or 0) + 1}
        before = store.merge(base, existing or {}) if scope == PROJECT else existing or store.default(name)
        after = store.merge(base, new) if scope == PROJECT else new
        store.validate(name, after)
        return new, before, after, current_version

    if scope == PROJECT:
        with Workspace(project).write(ctx) as tx:
            new, before, after, current_version = prepare()
            previous = target.read_bytes() if target.is_file() else None
            _write(name, scope, project, new)
            tx.on_rollback(lambda: atomic_write(target, previous) if previous is not None else target.unlink(missing_ok=True))
            _log_change(tx, name, scope, current_version, new, summarize(before, after))
        return {"name": name, "scope": scope, "version": new["version"], "content": new, "events": tx.lines}

    events: list[dict] = []
    with lock.locked(layout.global_contracts_dir()):
        new, before, after, current_version = prepare()
        _write(name, scope, None, new)
        summary = summarize(before, after)
        for slug in _projects():
            with Workspace(slug).write(ctx) as tx:
                _log_change(tx, name, scope, current_version, new, summary)
            events += tx.lines
    return {"name": name, "scope": scope, "version": new["version"], "content": new, "events": events}


def add_vocab(name: str, table: str, code: str, ctx: Ctx, *, project: str | None = None, label: str | None = None) -> dict:
    """어휘 추가("이 값을 어휘에 추가"). table 은 코드가 키인 객체를 가리키는 JSON 포인터다 (예: /codes/channel).
    글자 규칙에 맞지 않는 코드는 계약 검증에서 거부된다."""
    scope = PROJECT if project else GLOBAL
    effective = store.load(project).get(name)
    try:
        existing = hashing.resolve(effective, table)
    except hashing.PointerMissing:
        existing = None
    if not isinstance(existing, dict) or not table:
        raise ContractError([f"{name} 계약에 어휘 표 {table or '/'} 가 없다"])
    if not isinstance(code, str) or code in existing:
        raise ContractError([f"{name} 계약의 {table} 에 이미 있는 값이다: {code!r}"])

    # 새 항목의 모양은 스키마가 정한다: label 을 받는 표면 {label}, 아니면 빈 객체.
    entry_schema = hashing.subschema(store.schema(name), f"{table}/{hashing.pointer_escape(code)}")
    takes_label = isinstance(entry_schema, dict) and "label" in entry_schema.get("properties", {})
    entry = {"label": label or code} if takes_label else {}

    layer = store.read_layer(name, scope, project) or ({} if scope == PROJECT else store.default(name))
    layer = json.loads(json.dumps(layer))  # 깊은 복사
    node = layer
    for token in hashing.pointer_tokens(table):
        node = node.setdefault(token, {})
    node[code] = entry
    return put(name, {key: value for key, value in layer.items() if key != "version"}, ctx, project=project)
