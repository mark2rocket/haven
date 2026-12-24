"""CMO 검수 색인(6단계). 원본은 state_log 의 `review.opened`·`review.decided`·`review.closed` 줄이다.

검수 하나는 실행 하나의 한 판(올라갈 버전 묶음)에 묶인다. 다시 요청 횟수는 그 실행의 `returned` 결정 수이고,
리듀서가 한도(transitions.REVIEW_REDO_LIMIT)를 넘는 줄을 거부한다. 사람의 수정 요청·재시도는 이 표를 건드리지 않는다.
검수 줄은 승인 카드·버전 상태를 바꾸지 않는다(그 표는 approval.*·artifact.* 줄만 바꾼다).
"""
from __future__ import annotations

import json
import sqlite3

from .. import enums
from . import transitions

SCHEMA = """
CREATE TABLE review (
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    round INTEGER NOT NULL,
    versions TEXT NOT NULL,
    reviewer TEXT,
    self_review INTEGER NOT NULL,
    task_id TEXT,
    status TEXT NOT NULL,
    verdict TEXT,
    outcome TEXT,
    comment TEXT,
    refusal TEXT,
    close_reason TEXT,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    PRIMARY KEY (project_id, id)
);
CREATE INDEX review_by_run ON review (project_id, run_id, round);
CREATE INDEX review_by_task ON review (project_id, task_id);
"""


class Rejected(Exception):
    """검수 줄이 표·Enum 에 맞지 않는다. index 가 RejectedLine 으로 바꾼다."""


def _row(db: sqlite3.Connection, project: str, review_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM review WHERE project_id=? AND id=?", (project, review_id)).fetchone()
    if row is None:
        raise Rejected(f"없는 검수: {review_id}")
    return row


def redo_used(db: sqlite3.Connection, project: str, run_id: str) -> int:
    return db.execute("SELECT COUNT(*) FROM review WHERE project_id=? AND run_id=? AND outcome='returned'",
                      (project, run_id)).fetchone()[0]


def check_comment(comment: object) -> str:
    """의견 글: 빈 글과 상한을 넘는 글은 받지 않는다. 앞뒤 공백만 뺀다."""
    if not isinstance(comment, str) or not comment.strip():
        raise ValueError("검수 의견 글이 비어 있다. 판정의 까닭을 글로 남긴다")
    text = comment.strip()
    if len(text) > transitions.REVIEW_COMMENT_LIMIT:
        raise ValueError(f"검수 의견은 {transitions.REVIEW_COMMENT_LIMIT}자 이내다 (지금 {len(text)}자)")
    return text


def opened(db: sqlite3.Connection, project: str, line: dict) -> None:
    detail, review_id = line["detail"], line["target"]["id"]
    run = db.execute("SELECT status FROM run WHERE project_id=? AND id=?", (project, detail.get("run_id"))).fetchone()
    if run is None:
        raise Rejected(f"없는 실행의 검수: {detail.get('run_id')}")
    if db.execute("SELECT 1 FROM review WHERE project_id=? AND run_id=? AND status='open'",
                  (project, detail["run_id"])).fetchone():
        raise Rejected(f"실행 {detail['run_id']} 에 이미 열린 검수가 있다")
    versions = detail.get("versions")
    if not isinstance(versions, list) or not versions:
        raise Rejected("검수할 버전이 없다")
    count = db.execute("SELECT COUNT(*) FROM review WHERE project_id=? AND run_id=?", (project, detail["run_id"])).fetchone()[0]
    db.execute(
        "INSERT INTO review (project_id, id, run_id, round, versions, reviewer, self_review, task_id, status, opened_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
        (project, review_id, detail["run_id"], count + 1, json.dumps(versions, ensure_ascii=False, sort_keys=True),
         detail.get("reviewer"), 1 if detail.get("self_review") else 0, detail.get("task_id"), line["ts"]),
    )


def decided(db: sqlite3.Connection, project: str, line: dict) -> None:
    detail, review_id = line["detail"], line["target"]["id"]
    row = _row(db, project, review_id)
    if row["status"] != "open":
        raise Rejected(f"검수 {review_id} 는 {row['status']} 상태라 판정할 수 없다")
    if line["actor"] != "agent":  # 판정은 검수 세션(CMO 프로필의 작업자)만 낸다. 사람의 결정은 승인 카드에서 한다
        raise Rejected(f"검수 판정은 에이전트만 낸다 (actor={line['actor']})")
    verdict, outcome = detail.get("verdict"), detail.get("outcome")
    if verdict not in enums.values("review_verdict") or outcome not in enums.values("review_outcome"):
        raise Rejected(f"검수 판정 값이 아니다: {verdict!r}/{outcome!r}")
    if outcome == "returned" and (verdict != "redo" or redo_used(db, project, row["run_id"]) >= transitions.REVIEW_REDO_LIMIT):
        raise Rejected(f"실행 {row['run_id']} 은 다시 요청을 더 할 수 없다")
    try:
        comment = check_comment(detail.get("comment"))
    except ValueError as refused:
        raise Rejected(str(refused)) from refused
    db.execute(
        "UPDATE review SET status='decided', verdict=?, outcome=?, comment=?, refusal=?, closed_at=? WHERE project_id=? AND id=?",
        (verdict, outcome, comment, detail.get("refusal"), line["ts"], project, review_id),
    )


def closed(db: sqlite3.Connection, project: str, line: dict) -> None:
    detail, review_id = line["detail"], line["target"]["id"]
    row = _row(db, project, review_id)
    status, reason = detail.get("status"), detail.get("reason") or {}
    if row["status"] != "open" or status not in ("lapsed", "cancelled"):
        raise Rejected(f"검수 {review_id} 는 {row['status']} 상태라 {status} 로 닫을 수 없다")
    if reason.get("kind") not in enums.values("review_close_reason"):
        raise Rejected(f"review_close_reason 에 없는 값: {reason.get('kind')!r}")
    db.execute("UPDATE review SET status=?, outcome=?, close_reason=?, closed_at=? WHERE project_id=? AND id=?",
               (status, "forwarded" if status == "lapsed" else None, json.dumps(reason, ensure_ascii=False, sort_keys=True),
                line["ts"], project, review_id))


# ---- 읽기 ----


def as_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "run_id": row["run_id"], "round": row["round"], "versions": json.loads(row["versions"]),
        "reviewer": row["reviewer"], "self_review": bool(row["self_review"]), "task_id": row["task_id"], "status": row["status"],
        "verdict": row["verdict"], "outcome": row["outcome"], "comment": row["comment"], "refusal": row["refusal"],
        "close_reason": json.loads(row["close_reason"]) if row["close_reason"] else None,
        "opened_at": row["opened_at"], "closed_at": row["closed_at"],
    }


def of_run(db: sqlite3.Connection, project: str, run_id: str) -> list[dict]:
    return [as_dict(row) for row in db.execute(
        "SELECT * FROM review WHERE project_id=? AND run_id=? ORDER BY round", (project, run_id))]


def open_for_task(db: sqlite3.Connection, project: str, task_id: str) -> dict | None:
    row = db.execute("SELECT * FROM review WHERE project_id=? AND task_id=? AND status='open'", (project, task_id)).fetchone()
    return as_dict(row) if row else None


def summary(reviews: list[dict], artifact_id: str | None = None, version: int | None = None, *, redo_open: bool) -> dict:
    """읽기 응답의 `review`. 기록만으로 만든다: 없으면 recorded=false("검수 기록 없음"), 지어내지 않는다.

    artifact_id·version 을 주면 그 판의 요약이다: recorded·current 는 그 판을 담은 검수만 본다(옛 판에 검수가 없으면 false).
    redo: 이 실행에서 다시 요청으로 돌려보낸 검수(있으면). 판이 달라도 다시 요청의 의견은 실행의 사실이라 함께 준다.
    redo_left: 지금 실제로 받을 수 있는 다시 요청 수. redo_open(돌아갈 판단 단계가 있고 실행이 끝나지 않았다)이 거짓이면 0."""
    if artifact_id is not None:
        mine = [item for item in reviews
                if any(ref["artifact_id"] == artifact_id and ref["version"] == version for ref in item["versions"])]
    else:
        mine = reviews
    returned = [item for item in reviews if item["outcome"] == "returned"]
    used = len(returned)
    return {
        "recorded": bool(mine), "current": mine[-1] if mine else None, "redo": returned[-1] if returned else None,
        "redo_used": used, "redo_left": max(transitions.REVIEW_REDO_LIMIT - used, 0) if redo_open else 0,
    }
