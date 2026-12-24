"""팀 흐름 색인. 실시간 쓰기와 재생 모두 상태 줄의 같은 부분만 투영한다."""
from __future__ import annotations

import json
import sqlite3

SCHEMA = """
CREATE TABLE team_event (
    project_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ts TEXT NOT NULL,
    agent TEXT,
    run_id TEXT,
    artifact_id TEXT,
    version INTEGER,
    payload TEXT NOT NULL,
    PRIMARY KEY (project_id, seq, kind)
);
CREATE INDEX team_time ON team_event (project_id, ts, seq, kind);
CREATE INDEX team_agent ON team_event (project_id, agent, ts, seq, kind);
CREATE INDEX team_run ON team_event (project_id, run_id, ts, seq, kind);
CREATE INDEX team_artifact ON team_event (project_id, artifact_id, ts, seq, kind);
CREATE INDEX team_result ON team_event (project_id, artifact_id, version, seq) WHERE kind='result';
CREATE INDEX versions_by_artifact ON artifact_version (project_id, artifact_id, run_id);
CREATE INDEX versions_by_run ON artifact_version (project_id, run_id, artifact_id, version);
"""


def apply(db: sqlite3.Connection, project: str, line: dict) -> None:
    action, target, detail = line["action"], line["target"], line["detail"]
    run_id, ts = line["run_id"], line["ts"]
    artifact_id = version = None
    if action == "run.updated":
        if detail["cause"] == "step_changed" and detail["from"] == detail["to"]:
            return
        run_id = target["id"]
    elif action in ("artifact.version_created", "artifact.status_changed", "approval.created"):
        artifact_id = detail["artifact_id"] if action == "approval.created" else target["id"]
        version = detail["version"] if action == "approval.created" else target["version"]
        # 승인·대체는 다른 실행 또는 사람이 일으켜도 그 버전을 만든 실행으로 찾는다.
        source = db.execute(
            "SELECT run_id FROM artifact_version WHERE project_id=? AND artifact_id=? AND version=?",
            (project, artifact_id, version),
        ).fetchone()
        run_id = source["run_id"] if source else run_id
    elif action.startswith("review."):
        run_id = detail["run_id"]
    elif action == "thread.linked" and detail.get("reply"):
        ts = detail["reply"]["ts"]
    else:
        return

    run = db.execute("SELECT agent FROM run WHERE project_id=? AND id=?", (project, run_id)).fetchone()
    agent = run["agent"] if run else None

    def add(kind: str, **payload) -> None:
        db.execute(
            "INSERT INTO team_event (project_id, seq, kind, ts, agent, run_id, artifact_id, version, payload)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (project, line["seq"], kind, ts or "", agent, run_id, artifact_id, version,
             json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )

    if action == "run.updated":
        status = detail["to"]
        if detail["cause"] == "created":
            add("delegation", **{"from": line["agent"] or line["actor"]}, to=agent, status=status,
                playbook_id=detail["playbook_id"], title=detail.get("title"), request=detail["args"].get("request"),
                origin=detail.get("origin"), session_id=detail.get("session_id"))
        else:
            add("progress", status=status, step=detail.get("current_step"), cause=detail["cause"])
        if status in ("waiting_human", "interrupted") and (detail.get("reason") or {}).get("kind") != "approval":
            add("inbox", tag="input_needed", ref={"kind": "run", "id": run_id})
    elif action.startswith("review."):
        # CMO 검수(6단계): 기록된 것만 싣는다. 판정·의견·의견 없음의 까닭, 1인 모드 여부(self_review).
        row = db.execute("SELECT * FROM review WHERE project_id=? AND id=?", (project, target["id"])).fetchone()
        add("review", review_id=target["id"], status=row["status"], round=row["round"], verdict=row["verdict"],
            outcome=row["outcome"], comment=row["comment"], refusal=row["refusal"],
            close_reason=json.loads(row["close_reason"]) if row["close_reason"] else None, self_review=bool(row["self_review"]),
            reviewer=row["reviewer"], versions=json.loads(row["versions"]))
    elif action == "thread.linked":
        add("reply", session_id=target["id"], text=detail["reply"]["text"])
    elif action == "approval.created":
        add("inbox", tag="approval", ref={"kind": "approval", "id": target["id"]})
    elif action == "artifact.version_created":
        add("result", status="draft", differences=detail.get("differences", []))
    else:
        add("result", status=detail["to"])


def page(db: sqlite3.Connection, project: str, *, agent: str | None, artifact_id: str | None,
         run_id: str | None, limit: int, cursor: str | None) -> dict:
    conditions = ["project_id=:project"]
    params = {"project": project, "limit": limit + 1, "agent": agent, "run": run_id, "artifact": artifact_id}
    if agent is not None:
        conditions.append("agent=:agent")
    if run_id is not None:
        conditions.append("run_id=:run")
    if cursor is not None:
        seq, _, kind = cursor.partition(".")
        anchor = db.execute(
            "SELECT ts, seq, kind FROM team_event WHERE project_id=? AND seq=? AND kind=?",
            (project, seq, kind),
        ).fetchone()
        if not anchor or cursor != f"{anchor['seq']}.{anchor['kind']}":
            raise ValueError("팀 흐름 커서가 올바르지 않다")
        conditions.append("(ts, seq, kind) < (:ts, :seq, :kind)")
        params.update(dict(anchor))
    where = " AND ".join(conditions)
    query = f"SELECT * FROM team_event WHERE {where}"
    if artifact_id is not None:
        # OR로 합치면 프로젝트의 시간 색인 전체를 훑는다. 버전 사건과 실행 사건은 서로 겹치지 않는다.
        query += f""" AND artifact_id=:artifact
            UNION ALL
            SELECT * FROM team_event INDEXED BY team_run WHERE {where} AND artifact_id IS NULL
            AND run_id IN (SELECT run_id FROM artifact_version WHERE project_id=:project AND artifact_id=:artifact)"""
    rows = db.execute(query + " ORDER BY ts DESC, seq DESC, kind DESC LIMIT :limit", params).fetchall()
    items, refs = [], {None: []}
    for row in rows[:limit]:
        item = dict(row)
        del item["project_id"]
        item.update(json.loads(item.pop("payload")))
        item["ts"] = item["ts"] or None
        rid = item["run_id"]
        if rid not in refs:
            refs[rid] = [dict(ref) for ref in db.execute(
                "SELECT artifact_id, version FROM artifact_version WHERE project_id=? AND run_id=? ORDER BY artifact_id, version",
                (project, rid))]
        item["artifacts"] = refs[rid]
        if item["kind"] == "result" and "differences" not in item:
            created = db.execute(
                "SELECT payload FROM team_event WHERE project_id=? AND artifact_id=? AND version=?"
                " AND kind='result' ORDER BY seq LIMIT 1", (project, item["artifact_id"], item["version"]),
            ).fetchone()
            item["differences"] = json.loads(created["payload"]).get("differences", [])
        items.append(item)
    last = items[-1] if len(rows) > limit else None
    return {"items": items, "next_cursor": f"{last['seq']}.{last['kind']}" if last else None}
