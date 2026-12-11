"""채팅 세션과 프로젝트·산출물·실행의 연결(부록 B의 ThreadLink). 채팅의 프로젝트 축과 산출물 축이다.

Hermes 세션에는 Haven 프로젝트가 없다(Hermes의 project 는 다른 개념이다). 그래서 연결은 Haven이 남긴다:
화면이 프로젝트 안에서 세션을 만들 때, 그리고 에이전트가 그 세션에서 Haven 도구로 프로젝트의 것을 읽거나 실행을 시작할 때.
"""
from __future__ import annotations

from ..state import layout, log, projects
from ..state.workspace import Ctx, Workspace

MAX_NOTED = 5000
_noted: dict[str, str] = {}  # 이 프로세스가 본 세션 → 처음 본 때


def note_session(session_id: str | None) -> None:
    """세션을 처음 본 때를 적어 둔다(Hermes 의 세션 시작 알림, 그 세션의 도구 호출). 예외를 내지 않는다."""
    if isinstance(session_id, str) and session_id and session_id not in _noted:
        if len(_noted) >= MAX_NOTED:
            _noted.pop(next(iter(_noted)))
        _noted[session_id] = log.now()


def session_started(project: str, session_id: str | None) -> str | None:
    """그 세션의 시작: Haven 이 그 세션을 처음 본 때와 그 프로젝트에 처음 이어진 때 가운데 이른 것(부록 B).
    처음 보는 세션은 지금 시작한 것이다. 세션을 알 수 없으면(ID 없음) None."""
    if not isinstance(session_id, str) or not session_id:
        return None
    note_session(session_id)
    return min(stamp for stamp in (_noted.get(session_id), first_seen(project, session_id)) if stamp)


def link(project: str, session_id: str | None, ctx: Ctx, *, artifact_id: str | None = None, version: int | None = None) -> list[dict]:
    """세션을 프로젝트(와 산출물 버전, ctx 의 실행)에 잇는다. 같은 연결이 이미 있으면 아무것도 쓰지 않는다."""
    if not session_id:
        return []
    with Workspace(project).write(ctx) as tx:
        same = tx.db.execute(
            "SELECT 1 FROM thread_link WHERE project_id=? AND session_id=? AND artifact_id IS ? AND version IS ? AND run_id IS ?",
            (project, session_id, artifact_id, version, ctx.run_id),
        ).fetchone()
        if same is None:
            tx.emit("thread.linked", {"kind": "thread", "id": session_id},
                    detail={"agent": ctx.agent, "artifact_id": artifact_id, "version": version})
    return tx.lines


def list_links(project: str) -> list[dict]:
    with Workspace(project).read() as db:
        rows = db.execute(
            "SELECT session_id, agent, artifact_id, version, run_id, created_at FROM thread_link WHERE project_id=? ORDER BY rowid",
            (project,)
        ).fetchall()
    return [dict(row) for row in rows]


def first_seen(project: str, session_id: str | None) -> str | None:
    """그 세션이 이 프로젝트에 처음 이어진 때. 이어진 적이 없으면 None. 프로세스가 다시 떠도 남는 세션의 흔적이다."""
    if not session_id:
        return None
    with Workspace(project).read() as db:
        row = db.execute("SELECT MIN(created_at) AS first FROM thread_link WHERE project_id=? AND session_id=?",
                         (project, session_id)).fetchone()
    return row["first"]


def project_of(session_id: str | None) -> str | None:
    """그 세션이 이어진 프로젝트. 여러 프로젝트에 이어졌으면 가장 최근에 로그가 바뀐 프로젝트다."""
    if not session_id:
        return None
    found = []
    for meta in projects.list_all():
        with Workspace(meta["slug"]).read() as db:
            if db.execute("SELECT 1 FROM thread_link WHERE project_id=? AND session_id=?", (meta["slug"], session_id)).fetchone():
                found.append(meta["slug"])
    return max(found, key=lambda slug: layout.state_log_file(slug).stat().st_mtime) if found else None
