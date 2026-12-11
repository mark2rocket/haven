"""계약 바꾸기(부록 E·F): 저장, 어휘 추가. 버전을 올리고 로그에 남기고, 지워진 어휘를 쓰던 버전에 근거 낡음을 건다.

변경 분류: 추가는 기존 산출물에 영향이 없다. 삭제·개명은 그 어휘를 쓴 버전에 근거 낡음을 건다.
읽고-고치고-쓰기는 한 잠금 안에서 한다: 프로젝트 계약은 그 프로젝트 잠금, 전역 계약은 전역 계약 폴더 잠금.
잠그는 순서는 전역 → 프로젝트 하나뿐이다(프로젝트 잠금 안에서 전역 잠금을 잡지 않는다).

전역 계약을 바꾸면 모든 프로젝트의 로그에 한 줄씩 남는다(전역 로그는 없다). 파일 하나와 로그 여럿을 한 번에
쓸 수는 없으므로 의도 기록(저널)을 먼저 남긴다(부록 G): 저널 → 전역 파일 → 프로젝트마다 줄.
도중에 끊기거나 읽을 수 없는 프로젝트가 있으면 그 프로젝트만 저널에 남고, 다음 접근(다음 전역 계약 쓰기,
게이트웨이 기동, doctor)이 이어서 끝낸다. 한 프로젝트가 나머지를 막지 않는다.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from typing import Callable

from ..state import hashing, layout, lock, machine
from ..state import log as state_log
from ..state.atomic import atomic_write
from ..state.workspace import Ctx, StateError, Workspace, new_id
from . import store
from .store import GLOBAL, PROJECT, ContractError

log = logging.getLogger("haven_marketing")

# 계약 내용을 만드는 함수: (그 범위의 지금 파일 내용에서 version 을 뺀 사본, 지금 버전) → 새 내용.
Build = Callable[[dict, "int | None"], dict]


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


def _prepare(name: str, scope: str, project: str | None, build: Build) -> tuple[dict, dict, dict, int | None]:
    """지금 파일을 읽어 새 내용을 만들고 검증한다. 그 범위의 잠금 안에서 부른다."""
    existing = store.read_layer(name, scope, project)
    base = (store.read_layer(name, GLOBAL) or store.default(name)) if scope == PROJECT else None
    current_version = existing["version"] if existing else None if scope == PROJECT else store.default(name)["version"]
    layer = existing if existing is not None else {} if scope == PROJECT else store.default(name)
    content = build({key: value for key, value in json.loads(json.dumps(layer)).items() if key != "version"}, current_version)
    if not isinstance(content, dict):
        raise ContractError(["계약 내용은 JSON 객체여야 한다"])
    new = {**content, "version": (current_version or 0) + 1}
    before = store.merge(base, existing or {}) if scope == PROJECT else existing or store.default(name)
    after = store.merge(base, new) if scope == PROJECT else new
    store.validate(name, after)
    return new, before, after, current_version


def _change(name: str, ctx: Ctx, project: str | None, build: Build) -> dict:
    scope = PROJECT if project else GLOBAL
    target = store.path(name, scope, project)  # 범위가 맞지 않으면 여기서 거부된다

    if scope == PROJECT:
        with Workspace(project).write(ctx) as tx:
            new, before, after, current_version = _prepare(name, scope, project, build)
            previous = target.read_bytes() if target.is_file() else None
            _write(name, scope, project, new)
            tx.on_rollback(lambda: atomic_write(target, previous) if previous is not None else target.unlink(missing_ok=True))
            _log_change(tx, name, scope, current_version, new, summarize(before, after))
        return {"name": name, "scope": scope, "version": new["version"], "content": new, "events": tx.lines,
                "pending_projects": []}

    with lock.locked(layout.global_contracts_dir()):
        _finish_pending_locked()
        new, before, after, current_version = _prepare(name, scope, None, build)
        entry = {
            "id": new_id("chg"), "name": name, "from_version": current_version, "content": new,
            "summary": summarize(before, after), "remaining": _projects(),
            "ctx": {"actor": ctx.actor, "origin": ctx.origin, "agent": ctx.agent, "run_id": ctx.run_id},
        }
        _write_journal([*_read_journal(), entry])  # 여기가 전역 변경의 확정 지점이다
        events, pending = _apply(entry)
    return {"name": name, "scope": scope, "version": new["version"], "content": new, "events": events,
            "pending_projects": pending}


def put(name: str, content: dict, ctx: Ctx, *, project: str | None = None, expected_version: int | None = None) -> dict:
    """계약을 저장한다. project 를 주면 프로젝트 덮어쓰기 파일, 아니면 전역 파일이다.
    version 은 여기서 올린다(받은 값은 쓰지 않는다). expected_version 을 주면 그 사이 바뀌었을 때 거부한다.
    전역 계약이면 결과의 pending_projects 에 아직 줄을 남기지 못한 프로젝트가 온다(보통 빈 목록)."""
    if not isinstance(content, dict):
        raise ContractError(["계약 내용은 JSON 객체여야 한다"])

    def build(_layer: dict, current_version: int | None) -> dict:
        if expected_version is not None and expected_version != current_version:
            raise ContractError([f"그 사이 계약이 바뀌었다 (지금 버전 {current_version}, 고친 기준 {expected_version})"])
        return content

    return _change(name, ctx, project, build)


def add_vocab(name: str, table: str, code: str, ctx: Ctx, *, project: str | None = None, label: str | None = None) -> dict:
    """어휘 추가("이 값을 어휘에 추가"). table 은 코드가 키인 객체를 가리키는 JSON 포인터다 (예: /codes/channel).
    글자 규칙에 맞지 않는 코드는 계약 검증에서 거부된다.
    지금 내용을 읽는 것부터 저장까지 한 잠금 안이라, 동시에 더한 값이 서로를 지우지 않는다."""

    def build(layer: dict, _current_version: int | None) -> dict:
        try:
            existing = hashing.resolve(store.load(project).get(name), table)
        except hashing.PointerMissing:
            existing = None
        if not isinstance(existing, dict) or not table:
            raise ContractError([f"{name} 계약에 어휘 표 {table or '/'} 가 없다"])
        if not isinstance(code, str) or code in existing:
            raise ContractError([f"{name} 계약의 {table} 에 이미 있는 값이다: {code!r}"])
        # 새 항목의 모양은 스키마가 정한다: label 을 받는 표면 {label}, 아니면 빈 객체.
        entry_schema = hashing.subschema(store.schema(name), f"{table}/{hashing.pointer_escape(code)}")
        takes_label = isinstance(entry_schema, dict) and "label" in entry_schema.get("properties", {})
        node = layer
        for token in hashing.pointer_tokens(table):
            node = node.setdefault(token, {})
        node[code] = {"label": label or code} if takes_label else {}
        return layer

    return _change(name, ctx, project, build)


# ---- 전역 변경의 저널 ----


def _journal_file():
    return layout.global_contracts_dir() / ".journal.json"


def _read_journal() -> list[dict]:
    path = _journal_file()
    return json.loads(path.read_text(encoding="utf-8"))["entries"] if path.is_file() else []


def _write_journal(entries: list[dict]) -> None:
    if entries:
        atomic_write(_journal_file(), (json.dumps({"entries": entries}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    else:
        _journal_file().unlink(missing_ok=True)


def _already_logged(slug: str, entry: dict) -> bool:
    """이 프로젝트의 로그에 이 변경의 줄이 이미 있는가(줄을 붙인 뒤 저널을 고치기 전에 끊긴 경우)."""
    path = layout.state_log_file(slug)
    if not path.is_file():
        return False
    wanted = hashing.json_hash(entry["content"])
    for raw in path.read_bytes().splitlines():
        if b'"contract.changed"' not in raw:
            continue
        line = json.loads(raw)
        if (line["action"] == "contract.changed" and line["target"]["id"] == entry["name"]
                and line["detail"]["scope"] == GLOBAL and line["hashes"].get("content_hash") == wanted):
            return True
    return False


def _apply(entry: dict) -> tuple[list[dict], list[str]]:
    """저널 한 건을 끝까지 적용한다. 전역 계약 폴더 잠금 안에서 부른다. 여러 번 불러도 결과가 같다.
    (남긴 로그 줄, 아직 줄을 남기지 못한 프로젝트)를 돌려준다."""
    name, content = entry["name"], entry["content"]
    on_disk = store.read_layer(name, GLOBAL)
    if on_disk is None or on_disk["version"] < content["version"]:
        _write(name, GLOBAL, None, content)
    ctx = Ctx(**entry["ctx"])
    events: list[dict] = []
    remaining: list[str] = []
    for slug in entry["remaining"]:
        if not layout.project_file(slug).is_file():
            continue  # 그 사이 지워진 프로젝트
        try:
            with Workspace(slug).write(ctx) as tx:
                if not _already_logged(slug, entry):
                    _log_change(tx, name, GLOBAL, entry["from_version"], content, entry["summary"])
            events += tx.lines
        except (state_log.LogCorrupt, StateError, OSError, sqlite3.Error) as error:
            log.warning("전역 계약 %s v%s 을 프로젝트 %s 에 남기지 못했다: %s", name, content["version"], slug, error)
            remaining.append(slug)
    others = [item for item in _read_journal() if item["id"] != entry["id"]]
    _write_journal([*others, {**entry, "remaining": remaining}] if remaining else others)
    return events, remaining


def _finish_pending_locked() -> dict:
    events: list[dict] = []
    pending: dict[str, list[str]] = {}
    for entry in _read_journal():
        lines, remaining = _apply(entry)
        events += lines
        if remaining:
            pending[f"{entry['name']} v{entry['content']['version']}"] = remaining
    return {"events": events, "pending": pending}


def finish_pending() -> dict:
    """끊긴 전역 계약 변경을 이어서 끝낸다(게이트웨이 기동, doctor, 다음 전역 계약 쓰기가 부른다).
    돌려주는 것: {"events": 새로 남긴 줄, "pending": {"<계약> v<n>": [아직 못 남긴 프로젝트]}}."""
    if not _journal_file().is_file():
        return {"events": [], "pending": {}}
    with lock.locked(layout.global_contracts_dir()):
        return _finish_pending_locked()
