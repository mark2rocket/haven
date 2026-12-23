"""인덱스 DB(부록 B). state_log 의 줄을 순서대로 적용해 만든다. 지워도 로그에서 같은 내용으로 돌아온다.

DB 에 쓰는 길은 하나다: 로그의 줄 → REDUCERS. 실시간 쓰기도 재생도 같은 함수를 지난다.
리듀서는 줄에 적힌 것만 쓴다. 시계, 새 ID, 지금의 파일·계약을 읽지 않는다.
리듀서는 줄이 전이 표(transitions.py)와 Enum 에 맞는지도 본다. 맞지 않으면 RejectedLine 이다:
실시간 쓰기에서는 그 쓰기가 거부되고, 재생에서는 깨진 로그다. 그래서 `Tx.emit` 으로 줄을 직접 내도 표 밖 상태는 생기지 않는다.
리듀서가 없는 action 은 감사 기록으로만 남는다. 다른 노드는 자기 표와 리듀서를 SCHEMA·REDUCERS 에 더한다.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Callable

from .. import enums
from . import layout, lock, log, reviews, team_flow, transitions

# 표 모양을 바꾸면 올린다. 다르면 DB 를 비우고 로그에서 다시 만든다.
SCHEMA_VERSION = 14

SCHEMA = """
CREATE TABLE log_cursor (
    project_id TEXT PRIMARY KEY,
    last_seq INTEGER NOT NULL,
    offset INTEGER NOT NULL
);
CREATE TABLE project (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    market TEXT,
    currency TEXT,
    timezone TEXT,
    created_at TEXT NOT NULL,
    sample TEXT
);
CREATE TABLE artifact (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    effective_version INTEGER,
    archived INTEGER NOT NULL DEFAULT 0,
    origin_kind TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id)
);
CREATE TABLE artifact_version (
    project_id TEXT NOT NULL,
    artifact_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    stale INTEGER NOT NULL DEFAULT 0,
    stale_reason TEXT NOT NULL DEFAULT '[]',
    content_hash TEXT NOT NULL,
    deps_hash_map TEXT NOT NULL,
    vocab_refs TEXT NOT NULL,
    number_scales TEXT NOT NULL DEFAULT '{}',
    run_id TEXT,
    approved_by TEXT,
    read_at TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, artifact_id, version)
);
CREATE TABLE approval (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    artifact_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    batch_id TEXT,
    status TEXT NOT NULL,
    deps_hash_map TEXT NOT NULL,
    origin TEXT NOT NULL,
    comment TEXT,
    decided_by TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    PRIMARY KEY (project_id, id)
);
CREATE INDEX approval_by_artifact ON approval (project_id, artifact_id, status);
CREATE TABLE evidence (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    via TEXT,
    sensitive INTEGER NOT NULL DEFAULT 0,
    captured_at TEXT NOT NULL,
    snapshot_path TEXT NOT NULL,
    content_hash TEXT,
    level TEXT NOT NULL,
    title TEXT,
    PRIMARY KEY (project_id, id)
);
CREATE TABLE thread_link (
    project_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    agent TEXT,
    artifact_id TEXT,
    version INTEGER,
    run_id TEXT,
    created_at TEXT,
    direct INTEGER NOT NULL
);
CREATE UNIQUE INDEX thread_link_once ON thread_link (
    project_id, session_id, COALESCE(agent, ''), COALESCE(artifact_id, ''), COALESCE(version, 0), COALESCE(run_id, '')
);
CREATE TABLE run (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    playbook_id TEXT NOT NULL,
    playbook_version TEXT NOT NULL,
    pipeline_id TEXT,
    definition_revision INTEGER,
    instruction_revision INTEGER,
    args_json TEXT NOT NULL,
    request_origin TEXT,
    origin TEXT NOT NULL,
    agent TEXT,
    status TEXT NOT NULL,
    current_step TEXT,
    reason TEXT,
    kanban_task_id TEXT,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    ended_at TEXT,
    active_at TEXT,
    attempt_seq INTEGER NOT NULL,
    pending_review TEXT,
    PRIMARY KEY (project_id, id)
);
CREATE TABLE step_result (
    project_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    step_key TEXT NOT NULL,
    type TEXT NOT NULL,
    status TEXT NOT NULL,
    agent TEXT,
    input_hash TEXT,
    output_path TEXT,
    attempt INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    PRIMARY KEY (project_id, run_id, step_key)
);
CREATE TABLE task_extra (
    project_id TEXT NOT NULL,
    kanban_task_id TEXT NOT NULL,
    run_id TEXT,
    stage TEXT,
    artifact_ids TEXT NOT NULL DEFAULT '[]',
    approval_id TEXT,
    stalled_since TEXT,
    stall_retry_done INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project_id, kanban_task_id)
);
""" + reviews.SCHEMA + team_flow.SCHEMA


class RejectedLine(Exception):
    """전이 표나 Enum 에 맞지 않는 줄. 인덱스에 반영하지 않는다."""


def _enum(name: str, value: object) -> None:
    if value not in enums.values(name):
        raise RejectedLine(f"{name} 에 없는 값: {value!r}")


_PROJECT_TABLES = ("project", "artifact", "artifact_version", "evidence", "approval", "thread_link", "run", "step_result",
                   "task_extra", "review", "team_event", "log_cursor")


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def connect() -> sqlite3.Connection:
    """인덱스 DB 를 연다. 없거나 표 모양이 다르면 비어 있는 새 DB 로 만든다(내용은 catch_up 이 채운다)."""
    path = layout.db_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        connection.execute("BEGIN EXCLUSIVE")
        try:
            # 기다리는 사이에 다른 프로세스가 이미 만들었을 수 있다.
            if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                    connection.execute(f'DROP TABLE "{name}"')
                for statement in SCHEMA.split(";"):  # executescript 는 열린 트랜잭션을 먼저 커밋해 버린다
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
    return connection


def _sample_state(connection: sqlite3.Connection, project_id: str) -> str | None:
    row = connection.execute("SELECT sample FROM project WHERE id=?", (project_id,)).fetchone()
    return row["sample"] if row else None


def _human_only(connection: sqlite3.Connection, project_id: str, line: dict, what: str) -> None:
    """사람만 하는 결정(부록 C.3). 예외는 하나다: 설치가 샘플 프로젝트를 만드는 동안(`seeding`) 낸 `actor=system, origin=sample` 줄.
    다 만든 뒤(`seeded`)와 다른 프로젝트에서는 그 조합도 거부한다."""
    if line["actor"] == "user":
        return
    if line["actor"] == "system" and line["origin"] == "sample" and _sample_state(connection, project_id) == "seeding":
        return
    raise RejectedLine(f"{what} 는 사람만 한다 (actor={line['actor']})")


# ---- 리듀서: (connection, project_id, line) ----


def _project(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail = line["detail"]
    _enum("project_status", detail["status"])
    # 샘플 표시는 만들 때만, 설치 절차의 줄로만 붙는다. 뒤의 줄(project.updated)은 그 표시를 바꾸지 못한다.
    seeding = line["action"] == "project.created" and detail.get("sample") is True
    if "sample" in detail and not seeding:
        raise RejectedLine("sample 표시는 project.created 줄에만 true 로 온다")
    if seeding != (line["action"] == "project.created" and line["origin"] == "sample") or (seeding and line["actor"] != "system"):
        raise RejectedLine("샘플 프로젝트는 설치 절차(actor=system, origin=sample)만 만든다")
    connection.execute(
        "INSERT INTO project (id, slug, name, status, market, currency, timezone, created_at, sample)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(id) DO UPDATE SET name=excluded.name, status=excluded.status, market=excluded.market,"
        " currency=excluded.currency, timezone=excluded.timezone",
        (project_id, project_id, detail["name"], detail["status"], detail["market"], detail["currency"],
         detail["timezone"], line["ts"], "seeding" if seeding else None),
    )


def _sample_seeded(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    """샘플을 다 만들었다. 이 줄 뒤로는 설치 절차의 결정 예외(_human_only)가 닫힌다."""
    if line["actor"] != "system" or _sample_state(connection, project_id) != "seeding":
        raise RejectedLine("sample.seeded 는 만드는 중인 샘플 프로젝트에 설치 절차가 한 번만 낸다")
    connection.execute("UPDATE project SET sample='seeded' WHERE id=?", (project_id,))


def _version_created(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    target, detail, hashes = line["target"], line["detail"], line["hashes"]
    _enum("artifact_type", detail["type"])
    _enum("origin_kind", detail["origin_kind"])
    latest = connection.execute(
        "SELECT MAX(version) FROM artifact_version WHERE project_id=? AND artifact_id=?", (project_id, target["id"])
    ).fetchone()[0]
    if target["version"] != (latest or 0) + 1:
        raise RejectedLine(f"{target['id']} 의 다음 버전은 v{(latest or 0) + 1} 이다 (v{target['version']} 은 만들 수 없다)")
    connection.execute(
        "INSERT OR IGNORE INTO artifact (project_id, id, type, title, origin_kind, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (project_id, target["id"], detail["type"], detail["title"], detail["origin_kind"], line["ts"]),
    )
    connection.execute(
        "INSERT INTO artifact_version (project_id, artifact_id, version, status, content_hash, deps_hash_map,"
        " vocab_refs, number_scales, run_id, created_at) VALUES (?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?)",
        (project_id, target["id"], target["version"], hashes["content_hash"], _dump(hashes["deps_hash_map"]),
         _dump(detail["vocab_refs"]), _dump(detail.get("number_scales") or {}), line["run_id"], line["ts"]),
    )


def _status_changed(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    target, detail = line["target"], line["detail"]
    current = connection.execute(
        "SELECT status FROM artifact_version WHERE project_id=? AND artifact_id=? AND version=?",
        (project_id, target["id"], target.get("version")),
    ).fetchone()
    if current is None:
        raise RejectedLine(f"없는 산출물 버전: {target['id']} v{target.get('version')}")
    cause = detail.get("cause")
    if cause not in transitions.VERSION_TRANSITIONS:
        raise RejectedLine(f"version_cause 에 없는 값: {cause!r}")
    sources, to = transitions.VERSION_TRANSITIONS[cause]
    if current["status"] not in sources or detail.get("from") != current["status"] or detail.get("to") != to:
        raise RejectedLine(
            f"{target['id']} v{target['version']} 은 {current['status']} 상태라 {detail.get('to')} 로 바꿀 수 없다"
            f" ({cause}: {' · '.join(sorted(sources))} → {to})"
        )
    if cause in transitions.HUMAN_CAUSES:
        _human_only(connection, project_id, line, cause)
    connection.execute(
        "UPDATE artifact_version SET status=? WHERE project_id=? AND artifact_id=? AND version=?",
        (to, project_id, target["id"], target["version"]),
    )
    if to == "approved":  # 승인한 주체: 사람은 user, 샘플을 만든 설치 절차는 system
        connection.execute(
            "UPDATE artifact_version SET approved_by=? WHERE project_id=? AND artifact_id=? AND version=?",
            (line["actor"], project_id, target["id"], target["version"]),
        )
    # 유효 버전(부록 C.2): 게이트 유형은 가장 최근 approved, 그 밖은 가장 최근 checked.
    row = connection.execute("SELECT type FROM artifact WHERE project_id=? AND id=?", (project_id, target["id"])).fetchone()
    effective_status = "approved" if enums.is_gate_type(row["type"]) else "checked"
    connection.execute(
        "UPDATE artifact SET effective_version=(SELECT MAX(version) FROM artifact_version"
        " WHERE project_id=? AND artifact_id=? AND status=?) WHERE project_id=? AND id=?",
        (project_id, target["id"], effective_status, project_id, target["id"]),
    )


def _read(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    target = line["target"]
    connection.execute(
        "UPDATE artifact_version SET read_at=? WHERE project_id=? AND artifact_id=? AND version=?",
        (line["ts"], project_id, target["id"], target["version"]),
    )


def _stale(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    target, detail = line["target"], line["detail"]
    key = (project_id, target["id"], target["version"])
    connection.execute(
        "UPDATE artifact_version SET stale=?, stale_reason=? WHERE project_id=? AND artifact_id=? AND version=?",
        (1 if detail["stale"] else 0, _dump(detail["reasons"]), *key),
    )
    if "deps_hash_map" in line["hashes"]:  # 그대로 승인: 근거를 새 해시로 다시 적는다
        connection.execute(
            "UPDATE artifact_version SET deps_hash_map=? WHERE project_id=? AND artifact_id=? AND version=?",
            (_dump(line["hashes"]["deps_hash_map"]), *key),
        )


def _archived(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    connection.execute(
        "UPDATE artifact SET archived=? WHERE project_id=? AND id=?",
        (1 if line["detail"]["archived"] else 0, project_id, line["target"]["id"]),
    )


def _evidence_saved(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail, evidence_id = line["detail"], line["target"]["id"]
    _enum("evidence_source_type", detail.get("source_type"))
    _enum("evidence_level", detail.get("level"))
    if detail.get("event") not in ("saved", "failed"):
        raise RejectedLine(f"증거를 만드는 사건은 saved 또는 failed 다: {detail.get('event')!r}")
    if detail.get("via") is not None:
        _enum("evidence_via", detail["via"])
    if connection.execute("SELECT 1 FROM evidence WHERE project_id=? AND id=?", (project_id, evidence_id)).fetchone():
        raise RejectedLine(f"이미 있는 증거: {evidence_id}")
    connection.execute(
        "INSERT INTO evidence (project_id, id, source_type, source_uri, via, sensitive, captured_at, snapshot_path,"
        " content_hash, level, title) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (project_id, evidence_id, detail["source_type"], detail["source_uri"], detail.get("via"), 1 if detail.get("sensitive") else 0,
         line["ts"], detail["snapshot_path"], line["hashes"].get("content_hash"), detail["level"], detail.get("title")),
    )


def _evidence_level_changed(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    """등급은 사건으로만, 위로만 바뀐다. 사람 확인(confirmed)은 사람만 한다(부록 B)."""
    detail, evidence_id = line["detail"], line["target"]["id"]
    row = connection.execute("SELECT level FROM evidence WHERE project_id=? AND id=?", (project_id, evidence_id)).fetchone()
    if row is None:
        raise RejectedLine(f"없는 증거: {evidence_id}")
    _enum("evidence_level", detail.get("to"))
    levels = enums.values("evidence_level")
    if detail.get("event") not in ("matched", "confirmed"):
        raise RejectedLine(f"등급을 올리는 사건은 matched 또는 confirmed 다: {detail.get('event')!r}")
    if detail.get("from") != row["level"] or levels.index(detail["to"]) <= levels.index(row["level"]):
        raise RejectedLine(f"증거 {evidence_id} 는 {row['level']} 등급이라 {detail.get('to')} 로 바꿀 수 없다")
    if detail["event"] == "confirmed" and line["actor"] != "user":
        raise RejectedLine(f"확인함은 사람만 한다 (actor={line['actor']})")
    connection.execute("UPDATE evidence SET level=? WHERE project_id=? AND id=?", (detail["to"], project_id, evidence_id))


def _approval_created(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail = line["detail"]
    version = connection.execute(
        "SELECT status FROM artifact_version WHERE project_id=? AND artifact_id=? AND version=?",
        (project_id, detail["artifact_id"], detail["version"]),
    ).fetchone()
    if version is None or version["status"] != "in_review":
        raise RejectedLine(f"승인 카드는 검토 중(in_review)인 버전에만 만든다: {detail['artifact_id']} v{detail['version']}")
    connection.execute(
        "INSERT INTO approval (project_id, id, artifact_id, version, batch_id, status, deps_hash_map, origin, created_at)"
        " VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
        (project_id, line["target"]["id"], detail["artifact_id"], detail["version"], detail["batch_id"],
         _dump(line["hashes"]["deps_hash_map"]), line["origin"], line["ts"]),
    )


def _approval_resolved(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail = line["detail"]
    key = (project_id, line["target"]["id"])
    card = connection.execute("SELECT status FROM approval WHERE project_id=? AND id=?", key).fetchone()
    if card is None:
        raise RejectedLine(f"없는 승인 카드: {line['target']['id']}")
    event = detail.get("event")
    if event not in transitions.APPROVAL_TRANSITIONS:
        raise RejectedLine(f"approval_event 에 없는 값: {event!r}")
    sources, status = transitions.APPROVAL_TRANSITIONS[event]
    if card["status"] not in sources or detail.get("status") != status:
        raise RejectedLine(
            f"승인 카드 {line['target']['id']} 는 {card['status']} 상태라 {detail.get('status')} 로 바꿀 수 없다 ({event})"
        )
    if event in transitions.HUMAN_EVENTS:
        _human_only(connection, project_id, line, event)
        connection.execute("UPDATE approval SET decided_by=? WHERE project_id=? AND id=?", (line["actor"], *key))
    # drifted 는 아직 열려 있는 카드다. 닫힌 시각은 그 밖의 결정에만 적는다.
    resolved_at = None if detail["status"] == "drifted" else line["ts"]
    connection.execute(
        "UPDATE approval SET status=?, comment=?, resolved_at=? WHERE project_id=? AND id=?",
        (detail["status"], detail.get("comment"), resolved_at, *key),
    )
    if "deps_hash_map" in line["hashes"]:
        connection.execute(
            "UPDATE approval SET deps_hash_map=? WHERE project_id=? AND id=?", (_dump(line["hashes"]["deps_hash_map"]), *key)
        )


def direct_thread(actor: str, agent: str | None, artifact_id: str | None, version: int | None, run_id: str | None) -> bool:
    return actor == "user" and bool(agent) and artifact_id is None and version is None and run_id is None


def _thread_linked(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail = line["detail"]
    agent, artifact, version = detail.get("agent"), detail.get("artifact_id"), detail.get("version")
    direct = direct_thread(line["actor"], agent, artifact, version, line["run_id"])
    connection.execute(
        "INSERT INTO thread_link (project_id, session_id, agent, artifact_id, version, run_id, created_at, direct)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT DO UPDATE SET direct=MAX(thread_link.direct, excluded.direct)",
        (project_id, line["target"]["id"], agent, artifact, version, line["run_id"], line["ts"], direct),
    )


def _run_updated(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail, run_id = line["detail"], line["target"]["id"]
    cause = detail.get("cause")
    if cause not in transitions.RUN_TRANSITIONS:
        raise RejectedLine(f"run_cause 에 없는 값: {cause!r}")
    sources, to = transitions.RUN_TRANSITIONS[cause]
    row = connection.execute("SELECT status FROM run WHERE project_id=? AND id=?", (project_id, run_id)).fetchone()
    current = row["status"] if row else None
    if current not in sources or detail.get("from") != current or detail.get("to") != to:
        raise RejectedLine(f"실행 {run_id} 은 {current or '없음'} 상태라 {detail.get('to')} 로 바꿀 수 없다 ({cause})")
    reason = detail.get("reason")
    if reason is not None:
        _enum("run_reason", reason.get("kind") if isinstance(reason, dict) else None)
    if current is None:
        _enum("origin", line["origin"])
        connection.execute(
            "INSERT INTO run (project_id, id, playbook_id, playbook_version, args_json, origin, request_origin, agent, status,"
            " current_step, started_at, updated_at, pipeline_id, definition_revision, instruction_revision, attempt_seq)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (project_id, run_id, detail["playbook_id"], detail["playbook_version"], _dump(detail["args"]), line["origin"],
             _dump(detail.get("origin")), detail.get("agent"), to, detail.get("current_step"), line["ts"], line["ts"],
             detail.get("pipeline_id"), detail.get("definition_revision"), detail.get("instruction_revision"), line["seq"]),
        )
        return
    # 검수 판정은 항상 잇는다. 이후 사람의 결정·재시도도 해당 전이에 잇기가 명시되면 같은 방식으로 복구한다.
    pending = cause if cause in ("review_forwarded", "review_returned") or detail.get("needs_continuation") else None
    connection.execute(
        "UPDATE run SET status=?, current_step=?, reason=?, updated_at=?, ended_at=?, attempt_seq=?, pending_review=?"
        " WHERE project_id=? AND id=?",
        (to, detail.get("current_step"), None if reason is None else _dump(reason), line["ts"],
         line["ts"] if to in transitions.ENDED_RUN else None, line["seq"], pending, project_id, run_id),
    )
    if "args" in detail:  # 인자를 고쳐 재개
        connection.execute("UPDATE run SET args_json=? WHERE project_id=? AND id=?", (_dump(detail["args"]), project_id, run_id))
    # 실행이 움직였다: 정체 기록을 지운다(부록 C.1).
    connection.execute("UPDATE task_extra SET stalled_since=NULL, stall_retry_done=0 WHERE project_id=? AND run_id=?",
                       (project_id, run_id))


def _step_updated(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail = line["detail"]
    run_id, _, step_key = line["target"]["id"].partition("/")
    _enum("step_type", detail.get("type"))
    _enum("step_status", detail.get("status"))
    if connection.execute("SELECT 1 FROM run WHERE project_id=? AND id=?", (project_id, run_id)).fetchone() is None:
        raise RejectedLine(f"없는 실행의 단계: {line['target']['id']}")
    error = detail.get("error")
    connection.execute(
        "INSERT INTO step_result (project_id, run_id, step_key, type, status, agent, input_hash, output_path, attempt, error)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(project_id, run_id, step_key) DO UPDATE SET type=excluded.type, status=excluded.status,"
        " agent=excluded.agent, input_hash=excluded.input_hash, output_path=excluded.output_path,"
        " attempt=excluded.attempt, error=excluded.error",
        (project_id, run_id, step_key, detail["type"], detail["status"], detail.get("agent"), line["hashes"].get("input_hash"),
         detail.get("output_path"), detail.get("attempt", 0), None if error is None else _dump(error)),
    )
    connection.execute("UPDATE run SET updated_at=?, attempt_seq=?, pending_review=NULL WHERE project_id=? AND id=?",
                       (line["ts"], line["seq"], project_id, run_id))


def _task_linked(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail, task_id = line["detail"], line["target"]["id"]
    connection.execute(
        "INSERT INTO task_extra (project_id, kanban_task_id, run_id, stage, artifact_ids, approval_id) VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(project_id, kanban_task_id) DO UPDATE SET run_id=excluded.run_id, stage=excluded.stage,"
        " artifact_ids=excluded.artifact_ids, approval_id=excluded.approval_id",
        (project_id, task_id, detail.get("run_id"), detail.get("stage"), _dump(detail.get("artifact_ids") or []),
         detail.get("approval_id")),
    )
    if detail.get("run_id"):
        connection.execute(
            "UPDATE run SET kanban_task_id=?, attempt_seq=?, pending_review=NULL WHERE project_id=? AND id=?",
            (task_id, line["seq"], project_id, detail["run_id"])
        )


def _task_stalled(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    detail, task_id = line["detail"], line["target"]["id"]
    changed = connection.execute(
        "UPDATE task_extra SET stalled_since=?, stall_retry_done=? WHERE project_id=? AND kanban_task_id=? AND run_id IS ?",
        (detail.get("stalled_since"), 1 if detail.get("stall_retry_done") else 0, project_id, task_id, detail.get("run_id")),
    ).rowcount
    if not detail.get("stalled_since") or changed != 1:
        raise RejectedLine(f"정체를 적을 카드가 없다: {task_id} (실행 {detail.get('run_id')})")


def _review(reducer: Callable[[sqlite3.Connection, str, dict], None]) -> Callable[[sqlite3.Connection, str, dict], None]:
    def apply_review(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
        try:
            reducer(connection, project_id, line)
        except reviews.Rejected as rejected:
            raise RejectedLine(str(rejected)) from rejected

    return apply_review


REDUCERS: dict[str, Callable[[sqlite3.Connection, str, dict], None]] = {
    "project.created": _project,
    "project.updated": _project,
    "sample.seeded": _sample_seeded,
    "artifact.version_created": _version_created,
    "artifact.status_changed": _status_changed,
    "artifact.read": _read,
    "artifact.stale": _stale,
    "artifact.archived": _archived,
    "evidence.saved": _evidence_saved,
    "evidence.level_changed": _evidence_level_changed,
    "approval.created": _approval_created,
    "approval.resolved": _approval_resolved,
    "thread.linked": _thread_linked,
    "run.updated": _run_updated,
    "step.updated": _step_updated,
    "task.linked": _task_linked,
    "task.stalled": _task_stalled,
    "review.opened": _review(reviews.opened),
    "review.decided": _review(reviews.decided),
    "review.closed": _review(reviews.closed),
}


def apply(connection: sqlite3.Connection, project_id: str, line: dict) -> None:
    # origin=sample 은 설치가 만든 샘플 프로젝트 안에서만 쓴다(부록 J). 리듀서가 없는 줄도 여기서 걸린다.
    if line["origin"] == "sample" and line["action"] != "project.created" and _sample_state(connection, project_id) is None:
        raise RejectedLine("origin=sample 은 샘플 프로젝트 밖에서 쓸 수 없다")
    reducer = REDUCERS.get(line["action"])
    if reducer is not None:
        reducer(connection, project_id, line)
        team_flow.apply(connection, project_id, line)
    if line.get("run_id"):  # 그 실행의 기척(부록 C.1의 정체 판정)
        connection.execute("UPDATE run SET active_at=? WHERE project_id=? AND id=?", (line["ts"], project_id, line["run_id"]))


def cursor(connection: sqlite3.Connection, project_id: str) -> tuple[int, int]:
    """(마지막으로 적용한 줄 번호, 그 줄이 끝나는 바이트 위치)."""
    row = connection.execute("SELECT last_seq, offset FROM log_cursor WHERE project_id=?", (project_id,)).fetchone()
    return (row["last_seq"], row["offset"]) if row else (0, 0)


def set_cursor(connection: sqlite3.Connection, project_id: str, last_seq: int, offset: int) -> None:
    connection.execute(
        "INSERT INTO log_cursor (project_id, last_seq, offset) VALUES (?, ?, ?)"
        " ON CONFLICT(project_id) DO UPDATE SET last_seq=excluded.last_seq, offset=excluded.offset",
        (project_id, last_seq, offset),
    )


def catch_up(connection: sqlite3.Connection, project_id: str) -> tuple[int, int]:
    """로그에서 아직 적용하지 않은 줄을 적용한다. 열린 SQLite 트랜잭션 안에서 부른다.
    (마지막 줄 번호, 완성된 줄이 끝나는 바이트 위치)를 돌려준다."""
    last_seq, offset = cursor(connection, project_id)
    lines, end = log.read_from(layout.state_log_file(project_id), offset, last_seq)
    for line in lines:
        try:
            apply(connection, project_id, line)
        except RejectedLine as rejected:
            raise log.LogCorrupt(
                f"{layout.state_log_file(project_id)}: {line['seq']}번째 줄이 전이 표·Enum 에 맞지 않는다 ({rejected})"
            ) from rejected
    if lines:
        last_seq = lines[-1]["seq"]
        set_cursor(connection, project_id, last_seq, end)
    return last_seq, end


def forget(connection: sqlite3.Connection, project_id: str) -> None:
    """한 프로젝트의 행을 모두 지운다. 다음 catch_up 이 처음부터 다시 만든다."""
    for table in _PROJECT_TABLES:
        column = "id" if table == "project" else "project_id"
        connection.execute(f"DELETE FROM {table} WHERE {column}=?", (project_id,))


def reindex() -> dict:
    """모든 프로젝트의 인덱스를 state_log 에서 다시 만든다(`doctor --reindex`, 부록 G).
    로그에 없는 버전 폴더(쓰다 끊긴 흔적)는 건드리지 않고 보고만 한다."""
    report: dict = {"projects": {}, "unlogged_folders": [], "forgotten": []}
    root = layout.workspaces_dir()
    slugs = sorted(path.name for path in root.iterdir() if path.is_dir()) if root.is_dir() else []
    connection = connect()
    try:
        known = {row[0] for row in connection.execute("SELECT project_id FROM log_cursor UNION SELECT id FROM project")}
        for gone in sorted(known - set(slugs)):  # 폴더가 사라진 프로젝트의 행은 원본이 없다
            connection.execute("BEGIN IMMEDIATE")
            forget(connection, gone)
            connection.execute("COMMIT")
        report["forgotten"] = sorted(known - set(slugs))
        for slug in slugs:
            with lock.locked(layout.workspace_dir(slug)):
                connection.execute("BEGIN IMMEDIATE")
                try:
                    forget(connection, slug)
                    last_seq, end = catch_up(connection, slug)
                    connection.execute("COMMIT")
                except BaseException:
                    connection.execute("ROLLBACK")
                    raise
                log.truncate(layout.state_log_file(slug), end)
                report["projects"][slug] = last_seq
                report["unlogged_folders"] += _unlogged_versions(connection, slug)
    finally:
        connection.close()
    return report


def _unlogged_versions(connection: sqlite3.Connection, slug: str) -> list[str]:
    known = {
        (row["type"], row["artifact_id"], row["version"])
        for row in connection.execute(
            "SELECT a.type, v.artifact_id, v.version FROM artifact_version v JOIN artifact a"
            " ON a.project_id=v.project_id AND a.id=v.artifact_id WHERE v.project_id=?",
            (slug,),
        )
    }
    unlogged = []
    for folder in sorted((layout.workspace_dir(slug) / "artifacts").glob("*/*/*")):
        name = folder.name
        version = int(name[1:]) if name.startswith("v") and name[1:].isdigit() else None
        if folder.is_dir() and (folder.parent.parent.name, folder.parent.name, version) not in known:
            unlogged.append(str(folder.relative_to(layout.workspace_dir(slug))))
    return unlogged
