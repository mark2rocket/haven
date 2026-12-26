"""산출물 버전의 파일과 인덱스 행 읽기(부록 A·B)."""
from __future__ import annotations

import json
import sqlite3

from . import layout
from .workspace import StateError, read_regular


def artifact_row(db: sqlite3.Connection, project: str, artifact_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM artifact WHERE project_id=? AND id=?", (project, artifact_id)).fetchone()


VERSION_QUERY = (
    "SELECT v.*, r.pipeline_id, r.instruction_revision, CASE WHEN r.playbook_id='custom.run' THEN r.args_json END task_json"
    " FROM artifact_version v"
    " LEFT JOIN run r ON r.project_id=v.project_id AND r.id=v.run_id WHERE v.project_id=?"
)


def version_row(db: sqlite3.Connection, project: str, artifact_id: str, version: int) -> sqlite3.Row | None:
    return db.execute(
        VERSION_QUERY + " AND v.artifact_id=? AND v.version=?", (project, artifact_id, version)
    ).fetchone()


def require(db: sqlite3.Connection, project: str, artifact_id: str, version: int) -> tuple[sqlite3.Row, sqlite3.Row]:
    artifact = artifact_row(db, project, artifact_id)
    row = version_row(db, project, artifact_id, version) if artifact else None
    if artifact is None or row is None:
        raise StateError(f"없는 산출물 버전: {artifact_id} v{version}")
    return artifact, row


def read_data(project: str, artifact_type: str, row: sqlite3.Row | dict) -> dict:
    """버전의 내용. 소재는 버전 행의 해시와 대조한 뒤에만 읽는다."""
    if artifact_type == "asset":
        from .images import metadata
        return metadata(project, row)
    path = layout.version_dir(project, artifact_type, row["artifact_id"], row["version"]) / "data.json"
    return json.loads(read_regular(path))


def scales(row: sqlite3.Row) -> dict:
    """그 버전을 저장할 때의 자릿수 선언(부록 D). 이 버전의 해시는 지금 스키마가 아니라 이것으로 다시 계산한다."""
    return json.loads(row["number_scales"])


def task_info(args: dict) -> dict:
    return {"task_name": args["task"], "task_id": args["task_id"], "task_revision": args["task_revision"],
            "basic_checks_only": True}


def task_fields(item: dict) -> dict:
    if not item.get("basic_checks_only"):
        return {}
    return {key: item[key] for key in ("task_name", "task_id", "task_revision", "basic_checks_only")}


def as_dict(artifact: sqlite3.Row, row: sqlite3.Row) -> dict:
    """ArtifactVersion 한 행을 API 가 돌려주는 모양으로."""
    task = task_info(json.loads(row["task_json"])) if artifact["type"] == "custom_result" and row["task_json"] else {}
    return {
        **task,
        "artifact_id": row["artifact_id"], "type": artifact["type"], "title": task.get("task_name", artifact["title"]),
        "version": row["version"], "status": row["status"], "effective": artifact["effective_version"] == row["version"],
        "stale": bool(row["stale"]), "stale_reason": json.loads(row["stale_reason"]),
        "content_hash": row["content_hash"], "deps_hash_map": json.loads(row["deps_hash_map"]),
        "vocab_refs": json.loads(row["vocab_refs"]), "run_id": row["run_id"], "approved_by": row["approved_by"],
        "pipeline_id": row["pipeline_id"], "instruction_revision": row["instruction_revision"],
        "read_at": row["read_at"],
        "created_at": row["created_at"], "archived": bool(artifact["archived"]), "origin_kind": artifact["origin_kind"],
    }
