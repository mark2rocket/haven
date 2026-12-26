"""불변 산출물 버전(부록 B·C.2): 저장, 검사 통과, 읽음, 보관, 조회, 파일 대조.

버전은 저장한 순간부터 내용이 바뀌지 않는다(초안도 덮어쓰지 않는다). 고친 내용은 새 버전이다.
저장은 그 유형의 JSON 스키마와 어휘 계약을 통과해야 한다(contracts/artifact_types.py).
"""
from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from contextlib import nullcontext

from .. import enums
from ..contracts import artifact_types, store
from ..evidence import store as evidence_store
from . import artifacts, hashing, layout, machine
from .atomic import sync_dir, write_durable
from .workspace import Ctx, StateError, Tx, Workspace, guard_path, new_id

_RESERVED_FILES = ("data.json", "view.md")


def _write_version_folder(tx, artifact_type: str, artifact_id: str, version: int, data: dict,
                          view_md: str | None, attachments: dict[str, bytes]) -> None:
    """임시 폴더에 다 쓴 뒤 v<n> 으로 이름을 바꾼다. 로그에 없는 v<n> 은 쓰다 끊긴 흔적이라 치운다."""
    folder = layout.version_dir(tx.project, artifact_type, artifact_id, version)
    temporary = folder.with_name(f".{folder.name}.haven-tmp")
    if artifact_type == "asset":
        guard_path(folder)
        guard_path(temporary)
    for leftover in (temporary, folder):
        if leftover.exists():
            shutil.rmtree(leftover)
    temporary.mkdir(parents=True)
    files = {"data.json": (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"), **attachments}
    if view_md is not None:
        files["view.md"] = view_md.encode("utf-8")
    for name, content in files.items():
        write_durable(temporary / name, content)
    sync_dir(temporary)
    os.rename(temporary, folder)
    sync_dir(folder.parent)
    tx.on_rollback(lambda: shutil.rmtree(folder, ignore_errors=True))


def _check_attachments(data: dict, attachments: dict[str, bytes]) -> None:
    for name in attachments:
        if name in _RESERVED_FILES or name != os.path.basename(name) or name.startswith("."):
            raise StateError(f"첨부 파일 이름으로 쓸 수 없다: {name!r}")
    hashes = {name: hashing.sha256_hex(content) for name, content in attachments.items()}
    if (data.get("attachments") or {}) != hashes:  # 파일 없이 해시만 적은 것도 거부한다
        raise StateError("data.json 의 attachments 는 함께 저장하는 첨부 파일의 바이트 해시와 같아야 한다 (부록 D)")


def _require_current(changed: list[str]) -> None:
    if changed:
        raise StateError(f"작성 중 상위 근거가 바뀌었다 ({', '.join(changed)}). 상위를 다시 읽고 처음부터 실행한다")


def save_draft(
    workspace: Workspace,
    ctx: Ctx,
    *,
    artifact_type: str,
    data: dict,
    title: str | None = None,
    artifact_id: str | None = None,
    deps: tuple[str, ...] | list[str] = (),
    view_md: str | None = None,
    attachments: dict[str, bytes] | None = None,
    origin_kind: str = "generated",
    basis: dict[str, str | None] | None = None,
    expected_version: int | None = None,
    fixed: tuple[str, ...] = (),
    recheck: Callable[[Tx], None] | None = None,
    differences: list[dict] | None = None,
    _tx=None,  # 소재 묶음 전체를 한 잠금과 로그 쓰기로 확정한다
) -> dict:
    """새 버전을 초안으로 저장한다. artifact_id 가 없거나 처음 보는 ID 면 새 산출물의 v1 이다.

    data 에는 schema_version, playbook_version 이 있어야 하고 contract_versions 는 여기서 채운다.
    deps 는 이 버전이 읽은 상위 산출물 필드(`<artifact_id>#<json_pointer>`)이다. basis 가 없는 키는 현재 유효 버전에서 읽는다.
    basis 는 읽은 때의 해시다. 유효 근거와 다르면 비게이트는 저장을 거부하고 게이트는 근거 낡음을 표시한다.
    expected_version 을 주면 새 버전의 번호가 그것일 때만 저장한다(그 사이 다른 버전이 생겼으면 StateError, 아무것도 남기지 않는다).
    fixed 는 그 산출물의 앞 버전과 값이 같아야 하는 최상위 필드다(다르면 StateError). 번호를 매기는 잠금 안에서 견준다.
    스키마·계약 위반이면 ContractViolation(위반 필드와 허용 목록)으로 거부하고 아무것도 남기지 않는다.
    """
    enums.require("artifact_type", artifact_type)
    enums.require("origin_kind", origin_kind)
    if not isinstance(data, dict):
        raise StateError("data 는 JSON 객체여야 한다")
    attachments = attachments or {}

    with (nullcontext(_tx) if _tx is not None else workspace.write(ctx)) as tx:
        # 계약은 잠금 안에서 읽는다: 검사한 계약과 저장 사이에 계약이 바뀌는 틈이 없다.
        contracts = store.load(workspace.project)
        data = {**data, "contract_versions": contracts.versions()}
        spec = artifact_types.TYPES.get(artifact_type)
        if spec and spec.assign_id:
            artifact_id = spec.assign_id(tx, contracts, data, artifact_id, origin_kind)
            data["creative_code"] = artifact_id
        vocab_refs = artifact_types.check(
            artifact_type, data, contracts, evidence=lambda evidence_id: evidence_store.for_check(tx.db, tx.project, evidence_id))
        _check_attachments(data, attachments)
        number_scales = hashing.scale_schema(artifact_types.schema_for(artifact_type, contracts))
        content_hash = hashing.json_hash(data, number_scales)

        artifact = artifacts.artifact_row(tx.db, tx.project, artifact_id) if artifact_id else None
        if artifact is None:
            artifact_id = layout.check_id(artifact_id, "산출물 ID") if artifact_id else new_id("art")
            if not isinstance(title, str) or not title.strip():
                raise StateError("새 산출물에는 제목이 필요하다")
            title, version = title.strip(), 1
        else:
            if artifact["type"] != artifact_type:
                raise StateError(f"{artifact_id} 는 {artifact['type']} 유형이다 ({artifact_type} 로 저장할 수 없다)")
            title = artifact["title"]
            version = 1 + tx.db.execute(
                "SELECT MAX(version) FROM artifact_version WHERE project_id=? AND artifact_id=?", (tx.project, artifact_id)
            ).fetchone()[0]
        if fixed and version > 1:
            previous = artifacts.version_row(tx.db, tx.project, artifact_id, version - 1)
            before = artifacts.read_data(tx.project, artifact_type, previous)
            for key in fixed:
                if before.get(key) != data.get(key):
                    raise StateError(f"{artifact_id} 의 {key} 는 새 버전에서 바꿀 수 없다: {before.get(key)!r} (받은 값 {data.get(key)!r})."
                                     " 다른 값이면 새 산출물로 만든다")
        if expected_version is not None and version != expected_version:
            # 번호를 매기는 이 잠금 안에서 견준다: 같은 버전을 보고 고친 두 요청 가운데 늦은 쪽은 여기서 멈춘다.
            raise StateError(f"{artifact_id} 의 가장 최근 버전은 v{version - 1} 이다(v{expected_version - 1} 이 아니다). 최근 버전을 다시 읽고 고친다")

        for key in deps:
            upstream_id, mark, pointer = key.partition("#")
            upstream = artifacts.artifact_row(tx.db, tx.project, upstream_id)
            if not mark or upstream_id == artifact_id or (pointer and not pointer.startswith("/")):
                raise StateError(f"deps 는 다른 산출물의 `<artifact_id>#<json_pointer>` 여야 한다: {key!r}")
            if upstream is not None and upstream["type"] == "custom_result":
                raise StateError("내 작업 결과는 선행 자료로 쓸 수 없습니다.")
            if upstream is None or upstream["effective_version"] is None:
                raise StateError(f"상위 산출물 {upstream_id} 의 유효 버전이 없다")
        current = machine.current_basis(tx, dict.fromkeys(deps))
        basis = basis or {}
        if extra := basis.keys() - current.keys():
            raise StateError(f"basis 에 deps 에 없는 키가 있다: {sorted(extra)}")
        changed = sorted(key for key, value in basis.items() if current[key] != value)
        if not enums.is_gate_type(artifact_type):
            _require_current(changed)
        deps_hash_map = {**current, **basis}

        if recheck:
            recheck(tx)
        _write_version_folder(tx, artifact_type, artifact_id, version, data, view_md, attachments)
        tx.emit(
            "artifact.version_created", {"kind": "artifact", "id": artifact_id, "version": version},
            hashes={"content_hash": content_hash, "deps_hash_map": deps_hash_map},
            detail={"type": artifact_type, "title": title, "origin_kind": origin_kind, "vocab_refs": vocab_refs,
                    "number_scales": number_scales, **({"differences": differences} if differences else {})},
        )
        if changed:
            machine.set_stale(tx, artifact_id, version, [f"upstream:{key}" for key in changed])
        # 새 버전을 만들면 이전 버전의 근거 낡음이 꺼진다. 유효 버전의 것은 그 버전이 대체될 때까지 남는다(부록 C.2).
        stale = tx.db.execute(
            "SELECT version FROM artifact_version WHERE project_id=? AND artifact_id=? AND version<? AND stale=1"
            " AND version IS NOT (SELECT effective_version FROM artifact WHERE project_id=? AND id=?) ORDER BY version",
            (tx.project, artifact_id, version, tx.project, artifact_id),
        ).fetchall()
        for row in stale:
            machine.set_stale(tx, artifact_id, row["version"], [])
    return {"artifact_id": artifact_id, "version": version, "status": "draft", "content_hash": content_hash,
            "deps_hash_map": deps_hash_map, "events": tx.lines}


def mark_checked(workspace: Workspace, ctx: Ctx, artifact_id: str, version: int, *,
                 recheck: Callable[[Tx], None] | None = None) -> dict:
    """모든 코드 검사를 통과했다(draft → checked). 게이트가 없는 유형은 이 순간 유효 버전이 된다."""
    with workspace.write(ctx) as tx:
        artifact, row = artifacts.require(tx.db, tx.project, artifact_id, version)
        if artifact_types.TYPES[artifact["type"]].reads_evidence:
            data = artifacts.read_data(tx.project, artifact["type"], row)
            artifact_types.check(artifact["type"], data, store.load(tx.project),
                                 evidence=lambda eid: evidence_store.for_check(tx.db, tx.project, eid))
        becomes_effective = not enums.is_gate_type(artifact["type"])
        if becomes_effective:
            _require_current(machine.changed_basis(tx, json.loads(row["deps_hash_map"])))
        if recheck:
            recheck(tx)
        machine.move_version(tx, artifact_id, version, "checks_passed")
        if becomes_effective:
            machine.effective_changed(tx, artifact_id)
    return {"artifact_id": artifact_id, "version": version, "status": "checked", "events": tx.lines}


def mark_read(workspace: Workspace, ctx: Ctx, artifact_id: str, version: int) -> dict:
    """읽음 처리. 이미 읽은 버전이면 아무것도 남기지 않는다."""
    with workspace.write(ctx) as tx:
        _, row = artifacts.require(tx.db, tx.project, artifact_id, version)
        if row["read_at"] is None:
            tx.emit("artifact.read", {"kind": "artifact", "id": artifact_id, "version": version})
    return {"artifact_id": artifact_id, "version": version, "events": tx.lines}


def set_archived(workspace: Workspace, ctx: Ctx, artifact_id: str, archived: bool = True) -> dict:
    with workspace.write(ctx) as tx:
        artifact = artifacts.artifact_row(tx.db, tx.project, artifact_id)
        if artifact is None:
            raise StateError(f"없는 산출물: {artifact_id}")
        if bool(artifact["archived"]) != archived:
            tx.emit("artifact.archived", {"kind": "artifact", "id": artifact_id}, detail={"archived": archived})
    return {"artifact_id": artifact_id, "archived": archived, "events": tx.lines}


def get(workspace: Workspace, artifact_id: str, version: int | None = None) -> dict:
    """버전 한 개의 상태. version 을 주지 않으면 유효 버전이다."""
    with workspace.read() as db:
        artifact = artifacts.artifact_row(db, workspace.project, artifact_id)
        if artifact is None:
            raise StateError(f"없는 산출물: {artifact_id}")
        version = artifact["effective_version"] if version is None else version
        if version is None:
            raise StateError(f"{artifact_id} 에는 아직 유효 버전이 없다")
        artifact, row = artifacts.require(db, workspace.project, artifact_id, version)
        return artifacts.as_dict(artifact, row)


def read_fields(workspace: Workspace, artifact_id: str, version: int, pointers) -> tuple[dict, dict[str, str | None]]:
    """버전의 내용과, 그 내용에서 읽은 필드들의 해시(`<artifact_id>#<pointer>` → 해시. deps_hash_map 과 같은 규격).
    상위 산출물을 읽은 쪽이 이 해시를 `save_draft` 의 basis 로 넘기면 "읽은 시점의 근거"가 남는다."""
    with workspace.read() as db:
        artifact, row = artifacts.require(db, workspace.project, artifact_id, version)
        artifact_type, scales = artifact["type"], artifacts.scales(row)
    data = artifacts.read_data(workspace.project, artifact_type, row)
    return data, {f"{artifact_id}#{pointer}": hashing.field_hash(data, pointer, scales) for pointer in pointers}


def read_data(workspace: Workspace, artifact_id: str, version: int | None = None) -> dict:
    """버전의 내용(data.json). version 을 주지 않으면 유효 버전이다. 하위 산출물은 상위의 유효 버전을 읽는다."""
    found = get(workspace, artifact_id, version)
    return artifacts.read_data(workspace.project, found["type"], found)


def list_versions(workspace: Workspace, artifact_id: str | None = None) -> list[dict]:
    """프로젝트의 버전 전부(또는 한 산출물의 버전), 산출물 ID·버전 순."""
    with workspace.read() as db:
        rows = db.execute(
            artifacts.VERSION_QUERY + " AND (? IS NULL OR v.artifact_id=?) ORDER BY v.artifact_id, v.version",
            (workspace.project, artifact_id, artifact_id),
        ).fetchall()
        return [artifacts.as_dict(artifacts.artifact_row(db, workspace.project, row["artifact_id"]), row) for row in rows]


def verify(workspace: Workspace) -> list[str]:
    """버전 폴더의 파일이 기록한 해시와 같은지 본다. 다르거나 없는 것의 목록을 돌려준다(없으면 빈 목록).
    수의 표기는 버전을 저장할 때 남긴 자릿수 선언을 따르므로, 그 뒤에 스키마가 바뀌어도 결과가 같다."""
    with workspace.read() as db:
        rows = db.execute(
            "SELECT v.*, a.type FROM artifact_version v JOIN artifact a ON a.project_id=v.project_id AND a.id=v.artifact_id"
            " WHERE v.project_id=? ORDER BY v.artifact_id, v.version", (workspace.project,),
        ).fetchall()
    problems = []
    for row in rows:
        label = f"{row['artifact_id']} v{row['version']}"
        if row["type"] == "asset":
            from .images import read_version
            try:
                read_version(workspace.project, row)
            except StateError as error:
                problems.append(f"{label}: {error}")
            continue
        folder = layout.version_dir(workspace.project, row["type"], row["artifact_id"], row["version"])
        try:
            data = json.loads((folder / "data.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            problems.append(f"{label}: data.json 을 읽을 수 없다")
            continue
        try:
            same = hashing.json_hash(data, artifacts.scales(row)) == row["content_hash"]
        except hashing.HashError:
            same = False
        if not same:
            problems.append(f"{label}: data.json 이 기록한 content_hash 와 다르다")
        for name, expected in (data.get("attachments") or {}).items():
            file = folder / name
            if not file.is_file() or hashing.file_hash(file) != expected:
                problems.append(f"{label}: 첨부 파일 {name} 이 없거나 기록한 해시와 다르다")
    return problems
