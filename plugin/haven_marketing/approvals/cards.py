"""승인 카드(부록 C.3): 만들기, 승인, 수정 요청, 그대로 승인, 묶음.

- 사람을 기다리는 카드(pending 또는 drifted)는 산출물마다 많아야 한 장이다. 새 카드를 만들면 이전 카드는 superseded 가 되고
  그 카드의 버전은 checked 로 돌아간다.
- drift 판정: 카드를 만들 때 기록한 deps_hash_map 과 각 상위 산출물 지금 유효 버전의 같은 필드 해시를 비교한다.
  카드를 만들 때, 상위 유효 버전이 바뀔 때(state/machine.py 의 effective_changed), 승인을 누를 때 본다.
- 소재 묶음: 소재마다 카드가 하나씩이고 같은 batch_id 를 가진다. 일부만 승인하면 나머지는 pending 으로 남는다.
"""
from __future__ import annotations

import json
import sqlite3

from .. import agents, enums
from ..runner.records import waiting_for
from ..state import artifacts, machine
from ..state.workspace import Ctx, StateError, Tx, Workspace, new_id


def _card(tx: Tx, approval_id: str) -> sqlite3.Row:
    card = tx.db.execute("SELECT * FROM approval WHERE project_id=? AND id=?", (tx.project, approval_id)).fetchone()
    if card is None:
        raise StateError(f"없는 승인 카드: {approval_id}")
    return card


def as_dict(card: sqlite3.Row) -> dict:
    return {
        "id": card["id"], "artifact_id": card["artifact_id"], "version": card["version"], "batch_id": card["batch_id"],
        "status": card["status"], "deps_hash_map": json.loads(card["deps_hash_map"]), "origin": card["origin"],
        "comment": card["comment"], "decided_by": card["decided_by"], "created_at": card["created_at"],
        "resolved_at": card["resolved_at"],
    }


def _require_human(ctx: Ctx) -> None:
    """승인·수정 요청·그대로 승인은 사람만 한다(부록 C.3). 에이전트 도구가 이 함수에 닿아도 승인되지 않는다.
    설치가 샘플을 만드는 줄(actor=system, origin=sample)은 여기를 지나지만, 만드는 중인 샘플 프로젝트가 아니면 리듀서가 거부한다."""
    if ctx.actor != "user" and (ctx.actor, ctx.origin) != ("system", "sample"):
        raise StateError(f"승인과 수정 요청은 사람만 한다 (actor={ctx.actor})")


def _require_owners(tx: Tx, approval_ids: set[str]) -> None:
    # 카드와 버전을 바꾸기 전에 같은 쓰기 잠금 안에서 묶음 전체를 확인한다.
    for run in waiting_for(tx.db, tx.project, approval_ids):
        agents.find(run["agent"])


def _create(tx: Tx, artifact_id: str, version: int, batch_id: str | None, latest_only: bool, reuse: bool) -> str:
    artifact, row = artifacts.require(tx.db, tx.project, artifact_id, version)
    if not enums.is_gate_type(artifact["type"]):
        raise StateError(f"{artifact['type']} 유형은 승인 게이트가 없다 (검사를 통과하면 바로 완료다)")
    newest = tx.db.execute("SELECT MAX(version) FROM artifact_version WHERE project_id=? AND artifact_id=?",
                           (tx.project, artifact_id)).fetchone()[0]
    if latest_only and version != newest:
        raise StateError(f"{artifact_id} 에 더 새로운 버전(v{newest})이 있다. v{version} 의 카드는 만들지 않는다")
    # 수정 요청도 버전을 checked 로 돌려놓으므로 버전 상태만 보고 카드를 만들 수 없다.
    prior = tx.db.execute(
        "SELECT id, status FROM approval WHERE project_id=? AND artifact_id=? AND version=?",
        (tx.project, artifact_id, version),
    ).fetchall()
    if any(card["status"] == "rejected" for card in prior):
        raise StateError(f"{artifact_id} v{version} 은 수정 요청된 버전이다. 새 버전으로 다시 제출한다")
    if reuse and prior:
        expected = {"pending": "in_review", "drifted": "checked", "approved": "approved"}
        matches = [card for card in prior if expected.get(card["status"]) == row["status"]]
        if len(matches) != 1:
            raise StateError(f"{artifact_id} v{version} 의 승인 카드 상태를 확인한다")
        return matches[0]["id"]
    machine.move_version(tx, artifact_id, version, "card_created")  # checked 가 아니면 여기서 거부된다
    open_cards = tx.db.execute(
        "SELECT * FROM approval WHERE project_id=? AND artifact_id=? AND status IN (?, ?) ORDER BY created_at, rowid",
        (tx.project, artifact_id, *machine.OPEN_CARD),
    ).fetchall()
    for old in open_cards:
        machine.move_card(tx, old, "new_card")
        if old["status"] == "pending":  # 카드를 잃은 버전은 검토 중이 아니다. drifted 카드의 버전은 이미 checked 다
            machine.move_version(tx, artifact_id, old["version"], "card_superseded")
    approval_id = new_id("apr")
    deps_hash_map = json.loads(row["deps_hash_map"])
    tx.emit(
        "approval.created", {"kind": "approval", "id": approval_id}, hashes={"deps_hash_map": deps_hash_map},
        detail={"artifact_id": artifact_id, "version": version, "batch_id": batch_id},
    )
    changed = machine.changed_basis(tx, deps_hash_map)
    if changed:  # 버전을 만든 뒤 카드를 만들기 전에 상위가 이미 바뀌었다
        machine.drift_card(tx, _card(tx, approval_id), changed)
    return approval_id


def create(workspace: Workspace, ctx: Ctx, artifact_id: str, version: int, *,
           latest_only: bool = False, reuse: bool = False) -> dict:
    """checked 인 게이트 유형 버전에 승인 카드를 만든다(버전은 in_review). 카드의 origin 은 ctx.origin 이다.
    `latest_only` 면 가장 최근 버전만 받는다. 실행기에서 `reuse` 를 켜면 대기 중이거나 승인한 카드를 그대로 돌려준다."""
    with workspace.write(ctx) as tx:
        approval_id = _create(tx, artifact_id, version, None, latest_only, reuse)
        card = as_dict(_card(tx, approval_id))
    return {**card, "events": tx.lines}


def create_batch(workspace: Workspace, ctx: Ctx, items: list[tuple[str, int]], *,
                 grouped: bool = True) -> dict:
    """게이트 전체를 생성하거나 복구한다. 추적 표처럼 따로 승인하는 카드에는 묶음 ID를 붙이지 않는다."""
    if not items or len({artifact_id for artifact_id, _ in items}) != len(items):
        raise StateError("묶음에는 서로 다른 산출물이 하나 이상 있어야 한다")
    batch_id = new_id("bat") if grouped else None
    with workspace.write(ctx) as tx:
        ids = [_create(tx, artifact_id, version, batch_id, latest_only=True, reuse=True) for artifact_id, version in items]
        cards = [as_dict(_card(tx, approval_id)) for approval_id in ids]
        waiting = [card for card in cards if card["status"] != "approved"]
        if grouped and waiting:
            batch_id = waiting[0]["batch_id"]
            if not batch_id or any(card["batch_id"] != batch_id for card in waiting):
                raise StateError("서로 다른 묶음의 승인 카드를 함께 복구할 수 없다")
    return {"batch_id": batch_id if waiting else None, "cards": waiting, "events": tx.lines}


def _verify_asset(tx, card):
    from ..contracts import artifact_types
    from ..state import images
    artifact, row = artifacts.require(tx.db, tx.project, card["artifact_id"], card["version"])
    if artifact["type"] == "asset" and artifact_types.TYPES["asset"].assign_id:
        images.read_version(tx.project, artifacts.as_dict(artifact, row))


def _approve(tx: Tx, card: sqlite3.Row) -> dict:
    """pending 카드를 승인한다. 누르는 순간 근거가 달라져 있으면 승인하지 않고 drifted 로 바꾼다."""
    if card["status"] != "pending":
        raise StateError(f"승인 카드 {card['id']} 는 {card['status']} 상태라 승인할 수 없다")
    changed = machine.changed_basis(tx, json.loads(card["deps_hash_map"]))
    if changed:
        machine.drift_card(tx, card, changed)
        return {"id": card["id"], "status": "drifted", "changed": changed}
    _verify_asset(tx, card)
    machine.move_card(tx, card, "approve")
    machine.move_version(tx, card["artifact_id"], card["version"], "approved")
    machine.effective_changed(tx, card["artifact_id"])
    return {"id": card["id"], "status": "approved", "changed": []}


def approve(workspace: Workspace, ctx: Ctx, approval_id: str) -> dict:
    """승인. 결과의 status 는 approved 이거나, 근거가 바뀌어 있었으면 drifted 다(그때 changed 에 바뀐 필드)."""
    _require_human(ctx)
    with workspace.write(ctx) as tx:
        _require_owners(tx, {approval_id})
        result = _approve(tx, _card(tx, approval_id))
    return {**result, "events": tx.lines}


def approve_batch(workspace: Workspace, ctx: Ctx, batch_id: str, approval_ids: list[str]) -> dict:
    """묶음에서 고른 카드만 승인한다. 고르지 않은 카드는 pending 으로 남는다."""
    _require_human(ctx)
    with workspace.write(ctx) as tx:
        ids = list(dict.fromkeys(approval_ids))
        cards = [_card(tx, approval_id) for approval_id in ids]
        strangers = [card["id"] for card in cards if card["batch_id"] != batch_id]
        if strangers or not cards:
            raise StateError(f"묶음 {batch_id} 의 카드가 아니다: {', '.join(strangers) or '(고른 카드 없음)'}")
        closed = [card["id"] for card in cards if card["status"] != "pending"]
        if closed:
            raise StateError(f"승인 카드 {', '.join(closed)} 는 pending 상태가 아니라 승인할 수 없다")
        _require_owners(tx, set(ids))
        results = []
        for approval_id in ids:
            # 앞 카드의 승인이 이 카드의 근거를 바꿨을 수 있다. 그때 이 카드는 이미 drifted 다: 다시 읽어 그대로 알린다.
            card = _card(tx, approval_id)
            if card["status"] == "drifted":
                changed = machine.changed_basis(tx, json.loads(card["deps_hash_map"]))
                results.append({"id": approval_id, "status": "drifted", "changed": changed})
            else:
                results.append(_approve(tx, card))
    return {"batch_id": batch_id, "results": results, "events": tx.lines}


def request_changes(workspace: Workspace, ctx: Ctx, approval_id: str, comment: str) -> dict:
    """수정 요청(코멘트 필수): 카드는 rejected, 버전은 checked. 다시 돌리는 것은 실행기의 일이다."""
    _require_human(ctx)
    if not isinstance(comment, str) or not comment.strip():
        raise StateError("수정 요청에는 코멘트가 필요하다")
    with workspace.write(ctx) as tx:
        card = _card(tx, approval_id)
        _require_owners(tx, {approval_id})
        machine.move_card(tx, card, "request_changes", comment=comment.strip())
        machine.move_version(tx, card["artifact_id"], card["version"], "changes_requested")
    return {"id": approval_id, "status": "rejected", "events": tx.lines}


def approve_as_is(workspace: Workspace, ctx: Ctx, approval_id: str) -> dict:
    """그대로 승인(drifted 카드만): 바뀐 근거를 확인했다는 기록과 함께 지금의 해시로 승인한다."""
    _require_human(ctx)
    with workspace.write(ctx) as tx:
        card = _card(tx, approval_id)
        _, row = artifacts.require(tx.db, tx.project, card["artifact_id"], card["version"])
        _require_owners(tx, {approval_id})
        acknowledged = machine.current_basis(tx, list(json.loads(card["deps_hash_map"])))
        _verify_asset(tx, card)
        machine.move_card(tx, card, "approve_as_is", deps_hash_map=acknowledged)
        machine.move_version(tx, card["artifact_id"], card["version"], "approved_as_is")
        # 근거를 새 해시로 다시 적는다. 상위 때문에 켜진 근거 낡음은 꺼지고 계약 때문에 켜진 것은 남는다.
        kept = [reason for reason in json.loads(row["stale_reason"]) if not reason.startswith("upstream:")]
        machine.set_stale(tx, card["artifact_id"], card["version"], kept, deps_hash_map=acknowledged)
        machine.effective_changed(tx, card["artifact_id"])
    return {"id": approval_id, "status": "approved", "deps_hash_map": acknowledged, "events": tx.lines}


def get(workspace: Workspace, approval_id: str) -> dict:
    with workspace.read() as db:
        card = db.execute("SELECT * FROM approval WHERE project_id=? AND id=?", (workspace.project, approval_id)).fetchone()
        if card is None:
            raise StateError(f"없는 승인 카드: {approval_id}")
        return as_dict(card)


def open_cards(workspace: Workspace) -> list[dict]:
    """사람을 기다리는 카드(pending, drifted). 인박스의 approval 태그가 여기서 나온다."""
    with workspace.read() as db:
        rows = db.execute(
            "SELECT * FROM approval WHERE project_id=? AND status IN (?, ?) ORDER BY created_at, rowid",
            (workspace.project, *machine.OPEN_CARD),
        ).fetchall()
        return [as_dict(row) for row in rows]
