"""버전(부록 C.2)과 승인 카드(부록 C.3)의 상태 전이, 그리고 유효 버전이 바뀔 때의 연쇄 효과.

전이는 transitions.py 의 두 표에 있는 것만 일어난다. 인덱스 리듀서도 같은 표를 검사한다.
모든 함수는 열려 있는 쓰기(Tx) 안에서 불리고, 바뀐 것은 전부 로그 줄로 남는다.
"""
from __future__ import annotations

import json
import sqlite3

from .. import enums
from ..contracts import artifact_types
from ..contracts.store import ContractSet
from . import artifacts, hashing
from .transitions import APPROVAL_TRANSITIONS, OPEN_CARD, VERSION_TRANSITIONS  # noqa: F401 (다른 모듈이 여기서 읽는다)
from .workspace import StateError, Tx


def move_version(tx: Tx, artifact_id: str, version: int, cause: str) -> None:
    sources, target = VERSION_TRANSITIONS[enums.require("version_cause", cause)]
    _, row = artifacts.require(tx.db, tx.project, artifact_id, version)
    if row["status"] not in sources:
        raise StateError(
            f"{artifact_id} v{version} 은 {row['status']} 상태라 {target} 로 바꿀 수 없다 ({cause}: {' · '.join(sorted(sources))} 에서만)"
        )
    tx.emit(
        "artifact.status_changed", {"kind": "artifact", "id": artifact_id, "version": version},
        detail={"from": row["status"], "to": target, "cause": cause},
    )


def move_card(tx: Tx, card: sqlite3.Row, event: str, *, comment: str | None = None, deps_hash_map: dict | None = None) -> None:
    sources, target = APPROVAL_TRANSITIONS[enums.require("approval_event", event)]
    if card["status"] not in sources:
        raise StateError(f"승인 카드 {card['id']} 는 {card['status']} 상태라 {target} 로 바꿀 수 없다 ({event})")
    tx.emit(
        "approval.resolved", {"kind": "approval", "id": card["id"]},
        hashes={"deps_hash_map": deps_hash_map} if deps_hash_map is not None else None,
        detail={"status": target, "event": event, "comment": comment},
    )


def set_stale(tx: Tx, artifact_id: str, version: int, reasons: list[str], *, deps_hash_map: dict | None = None) -> None:
    """근거 낡음을 켜거나(사유가 있으면) 끈다(사유가 없으면)."""
    tx.emit(
        "artifact.stale", {"kind": "artifact", "id": artifact_id, "version": version},
        hashes={"deps_hash_map": deps_hash_map} if deps_hash_map is not None else None,
        detail={"stale": bool(reasons), "reasons": sorted(reasons)},
    )


def add_stale_reasons(tx: Tx, row: sqlite3.Row, reasons: list[str]) -> None:
    known = json.loads(row["stale_reason"])
    merged = sorted({*known, *reasons})
    if merged != known:
        set_stale(tx, row["artifact_id"], row["version"], merged)


def current_basis(tx: Tx, keys, contracts: ContractSet) -> dict[str, str | None]:
    """deps_hash_map 의 키마다, 그 상위 산출물 지금 유효 버전의 같은 필드 해시. 유효 버전이나 필드가 없으면 None."""
    loaded: dict[str, tuple[dict, object] | None] = {}
    basis: dict[str, str | None] = {}
    for key in keys:
        artifact_id, _, pointer = key.partition("#")
        if artifact_id not in loaded:
            upstream = artifacts.artifact_row(tx.db, tx.project, artifact_id)
            if upstream is None or upstream["effective_version"] is None:
                loaded[artifact_id] = None
            else:
                data = artifacts.read_data(tx.project, upstream["type"], artifact_id, upstream["effective_version"])
                loaded[artifact_id] = (data, artifact_types.schema_for(upstream["type"], contracts))
        found = loaded[artifact_id]
        basis[key] = hashing.field_hash(found[0], pointer, found[1]) if found else None
    return basis


def changed_basis(tx: Tx, recorded: dict, contracts: ContractSet, *, only: str | None = None) -> list[str]:
    """drift 판정: 기록한 deps_hash_map 과 지금 유효 버전의 해시가 다른 키들. only 를 주면 그 상위 산출물의 키만 본다."""
    keys = [key for key in recorded if only is None or key.partition("#")[0] == only]
    current = current_basis(tx, keys, contracts)
    return sorted(key for key in keys if recorded[key] != current[key])


def pending_card(tx: Tx, artifact_id: str, version: int) -> sqlite3.Row | None:
    return tx.db.execute(
        "SELECT * FROM approval WHERE project_id=? AND artifact_id=? AND version=? AND status='pending'",
        (tx.project, artifact_id, version),
    ).fetchone()


def drift_card(tx: Tx, card: sqlite3.Row, changed: list[str]) -> None:
    """근거 변경(부록 C.3): 카드는 drifted, 버전은 checked + 근거 낡음."""
    move_card(tx, card, "basis_changed")
    move_version(tx, card["artifact_id"], card["version"], "card_drifted")
    _, row = artifacts.require(tx.db, tx.project, card["artifact_id"], card["version"])
    add_stale_reasons(tx, row, [f"upstream:{key}" for key in changed])


def effective_changed(tx: Tx, artifact_id: str, contracts: ContractSet) -> None:
    """이 산출물에 새 유효 버전이 생겼다. 더 오래된 버전은 대체됨이 되고,
    이 산출물의 필드를 참조하던 버전은 해시가 달라졌으면 근거 낡음이, 그 버전의 대기 카드는 drifted 가 된다."""
    effective = artifacts.artifact_row(tx.db, tx.project, artifact_id)["effective_version"]
    older = tx.db.execute(
        "SELECT version, stale FROM artifact_version WHERE project_id=? AND artifact_id=? AND version<? AND status!='superseded'"
        " ORDER BY version",
        (tx.project, artifact_id, effective),
    ).fetchall()
    for row in older:
        move_version(tx, artifact_id, row["version"], "new_effective")
        if row["stale"]:  # 대체된 버전은 더 이상 근거 낡음을 달고 있지 않는다
            set_stale(tx, artifact_id, row["version"], [])

    dependents = tx.db.execute(
        "SELECT * FROM artifact_version WHERE project_id=? AND status!='superseded' AND deps_hash_map!='{}'"
        " ORDER BY artifact_id, version",
        (tx.project,),
    ).fetchall()
    for row in dependents:
        changed = changed_basis(tx, json.loads(row["deps_hash_map"]), contracts, only=artifact_id)
        if not changed:
            continue
        card = pending_card(tx, row["artifact_id"], row["version"])
        if card is not None and changed_basis(tx, json.loads(card["deps_hash_map"]), contracts, only=artifact_id):
            drift_card(tx, card, changed)
        elif carries_stale(tx, row):
            add_stale_reasons(tx, row, [f"upstream:{key}" for key in changed])


def carries_stale(tx: Tx, row: sqlite3.Row) -> bool:
    """근거 낡음은 산출물의 가장 최근 버전과 유효 버전에 건다(부록 C.2, PRD §7.3).
    하위 산출물이 읽는 것은 유효 버전이라, 더 새로운 초안이 있어도 유효 버전의 낡음은 보여야 한다."""
    latest, effective = tx.db.execute(
        "SELECT (SELECT MAX(version) FROM artifact_version WHERE project_id=a.project_id AND artifact_id=a.id), effective_version"
        " FROM artifact a WHERE project_id=? AND id=?", (tx.project, row["artifact_id"])
    ).fetchone()
    return row["version"] in (latest, effective)


def refresh_vocab_stale(tx: Tx, contracts: ContractSet) -> None:
    """계약에서 어휘가 지워지거나 이름이 바뀌었으면, 그 어휘를 쓴 가장 최근 버전과 유효 버전에 근거 낡음을 건다(부록 E)."""
    rows = tx.db.execute(
        "SELECT * FROM artifact_version WHERE project_id=? AND status!='superseded' AND vocab_refs!='[]'"
        " ORDER BY artifact_id, version",
        (tx.project,),
    ).fetchall()
    for row in rows:
        missing = [f"contract:{ref}" for ref in json.loads(row["vocab_refs"]) if not contracts.has(ref)]
        if missing and carries_stale(tx, row):
            add_stale_reasons(tx, row, missing)
