"""한 프로젝트의 상태를 읽고 쓰는 문.

쓰기 한 번의 순서(부록 A·G·J):
  프로젝트 잠금 → DB 를 로그 끝까지 따라잡고 끊긴 꼬리를 자름 → (호출자가 검증하고 파일을 쓰고 줄을 냄)
  → 줄 묶음을 state_log 에 붙이고 디스크에 내림(여기가 확정 지점) → DB 커밋.
로그에 붙기 전에 실패하면 DB 는 되돌리고 그 사이 만든 파일은 치운다. 붙은 뒤에 죽으면 다음 접근이 로그에서 따라잡는다.
"""
from __future__ import annotations

import os
import sqlite3
import stat
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from . import index, layout, lock, log


class StateError(Exception):
    """호출자에게 그대로 돌려줄 거부 사유(없는 대상, 허용되지 않는 전이 등)."""


class AttemptMoved(StateError):
    """쓰기 전에 실행이 다른 시도로 넘어갔다."""


def guard_path(path: Path):
    if ".." in path.parts or not path.is_relative_to(layout.haven_home()) or any(p.is_symlink() for p in (path, *path.parents)):
        raise StateError("허용되지 않은 경로이거나 심볼릭 링크가 있다")


def read_regular(path: Path, maximum: int | None = None) -> bytes:
    guard_path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise StateError("일반 파일만 읽을 수 있다")
            data = stream.read(maximum + 1 if maximum is not None else -1)
    except OSError:
        raise StateError("없는 파일이거나 열 수 없는 파일이다") from None
    if maximum is not None and len(data) > maximum:
        raise StateError("파일 크기 상한을 넘었다")
    return data


@dataclass(frozen=True)
class Ctx:
    """누가, 어떤 경로로 일으킨 변화인가. 모든 로그 줄에 실린다(부록 J)."""

    actor: str = "system"  # agent | user | system
    origin: str = "user"  # user | routine | proactive | sample(설치가 샘플 프로젝트를 만들 때만)
    agent: str | None = None  # actor 가 agent 일 때의 프로필 이름
    run_id: str | None = None
    attempt_seq: int | None = None  # 쓰기 전제다. 로그에는 싣지 않는다.


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Tx:
    """열려 있는 쓰기 하나. emit 한 줄은 곧바로 DB(아직 커밋 전)에 적용돼 뒤따르는 검증이 그 결과를 본다."""

    def __init__(self, project: str, db: sqlite3.Connection, ctx: Ctx, last_seq: int) -> None:
        self.project = project
        self.db = db
        self.ctx = ctx
        self.ts = log.now()
        self.lines: list[dict] = []
        self._next_seq = last_seq + 1
        self._undo: list[Callable[[], None]] = []

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """쓰기 안에서 같은 읽기 검증을 실행할 때는 현재 트랜잭션의 연결을 쓴다."""
        yield self.db

    def emit(
        self, action: str, target: dict, *, hashes: dict | None = None, detail: dict | None = None, result: str = "ok"
    ) -> dict:
        line = log.build_line(
            seq=self._next_seq, ts=self.ts, actor=self.ctx.actor, agent=self.ctx.agent, origin=self.ctx.origin,
            action=action, target=target, run_id=self.ctx.run_id, hashes=hashes, result=result, detail=detail,
        )
        try:
            index.apply(self.db, self.project, line)
        except index.RejectedLine as rejected:
            raise StateError(str(rejected)) from rejected
        self._next_seq += 1
        self.lines.append(line)
        return line

    def on_rollback(self, undo: Callable[[], None]) -> None:
        """로그에 붙기 전에 실패하면 되돌릴 일(만든 파일 치우기)."""
        self._undo.append(undo)

    def rollback_files(self) -> None:
        for undo in reversed(self._undo):
            undo()


def needs_folder(line):
    return (line["action"] in {"project.created", "project.updated", "artifact.version_created", "artifact.status_changed",
                               "review.opened", "review.closed", "review.decided"}
            or line["action"] == "run.updated" and line["detail"].get("cause") == "completed")


class Workspace:
    def __init__(self, project: str) -> None:
        self.project = layout.check_id(project, "프로젝트")

    @contextmanager
    def write(self, ctx: Ctx, *, creating: bool = False) -> Iterator[Tx]:
        log_path = layout.state_log_file(self.project)
        if not creating and not layout.project_file(self.project).is_file():
            raise StateError(f"없는 프로젝트: {self.project}")
        with lock.locked(layout.workspace_dir(self.project)):
            db = index.connect()
            tx: Tx | None = None
            appended = False
            try:
                db.execute("BEGIN IMMEDIATE")
                try:
                    if creating and not log_path.exists():
                        index.forget(db, self.project)  # 지워진 프로젝트의 행이 남아 있으면 같은 이름으로 다시 만들 수 없다
                    last_seq, end = index.catch_up(db, self.project)
                    log.truncate(log_path, end)
                    tx = Tx(self.project, db, ctx, last_seq)
                    if ctx.attempt_seq is not None:
                        row = db.execute("SELECT attempt_seq FROM run WHERE project_id=? AND id=?",
                                         (self.project, ctx.run_id)).fetchone()
                        if row is None or row["attempt_seq"] != ctx.attempt_seq:
                            raise AttemptMoved("실행이 다른 시도로 넘어갔다")
                    yield tx
                    if tx.lines:
                        size = log.append(log_path, tx.lines)
                        appended = True
                        index.set_cursor(db, self.project, tx.lines[-1]["seq"], size)
                    db.execute("COMMIT")
                except BaseException:
                    if db.in_transaction:
                        db.execute("ROLLBACK")
                    if tx is not None and not appended:
                        tx.rollback_files()
                    raise
            finally:
                db.close()

        # 로그·색인 확정과 잠금 해제 뒤에만 파생 사본을 만든다. 설치 중인 샘플은 기동 때 채운다.
        if ctx.origin != "sample" and any(needs_folder(line) for line in tx.lines):
            from .. import folders
            if any(line["action"].startswith("project.") for line in tx.lines):
                folders.refresh(self.project)
            else:
                folders.schedule(self.project)

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """이 프로젝트의 로그 끝까지 따라잡은 DB 연결."""
        db = index.connect()
        try:
            log_path = layout.state_log_file(self.project)
            size = log_path.stat().st_size if log_path.exists() else 0
            if size != index.cursor(db, self.project)[1]:
                db.execute("BEGIN IMMEDIATE")
                try:
                    index.catch_up(db, self.project)
                    db.execute("COMMIT")
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
            yield db
        finally:
            db.close()
