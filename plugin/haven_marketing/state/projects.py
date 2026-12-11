"""프로젝트(부록 A·B). 내용의 원본은 workspaces/<slug>/project.json 이고, 인덱스 행은 로그 줄에서 만든다.

MVP 에서 프로젝트 `id` 는 `slug`(폴더 이름)와 같고 바꿀 수 없다.
"""
from __future__ import annotations

import json

from .. import enums
from . import layout
from .atomic import atomic_write
from .workspace import Ctx, StateError, Workspace

_FIELDS = ("name", "status", "market", "currency", "timezone")


def _write_file(meta: dict) -> None:
    atomic_write(
        layout.project_file(meta["slug"]), (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )


def load(slug: str) -> dict:
    path = layout.project_file(layout.check_id(slug, "프로젝트"))
    if not path.is_file():
        raise StateError(f"없는 프로젝트: {slug}")
    return json.loads(path.read_text(encoding="utf-8"))


def create(
    slug: str, name: str, ctx: Ctx, *, market: str = "KR", currency: str = "KRW", timezone: str = "Asia/Seoul"
) -> dict:
    """프로젝트 폴더와 project.json 을 만든다. 통화·시장의 기본값은 KRW·한국(PRD §0.2-4)."""
    workspace = Workspace(slug)
    if not isinstance(name, str) or not name.strip():
        raise StateError("프로젝트 이름이 비었다")
    with workspace.write(ctx, creating=True) as tx:
        if layout.project_file(slug).exists():
            raise StateError(f"이미 있는 프로젝트: {slug}")
        meta = {
            "id": slug, "slug": slug, "name": name.strip(), "status": "active", "market": market,
            "currency": currency, "timezone": timezone, "created_at": tx.ts, "settings": {},
        }
        _write_file(meta)
        tx.on_rollback(lambda: layout.project_file(slug).unlink(missing_ok=True))
        tx.emit("project.created", {"kind": "project", "id": slug}, detail={field: meta[field] for field in _FIELDS})
    return meta


def update(slug: str, changes: dict, ctx: Ctx) -> dict:
    """메타(name, status, market, currency, timezone)와 설정 덮어쓰기(settings)를 고친다."""
    unknown = set(changes) - {*_FIELDS, "settings"}
    if unknown:
        raise StateError(f"고칠 수 없는 항목: {', '.join(sorted(unknown))}")
    if "status" in changes:
        try:
            enums.require("project_status", changes["status"])
        except ValueError as error:
            raise StateError(str(error)) from error
    with Workspace(slug).write(ctx) as tx:
        before = load(slug)
        meta = {**before, **changes}
        _write_file(meta)
        tx.on_rollback(lambda: _write_file(before))
        tx.emit("project.updated", {"kind": "project", "id": slug}, detail={field: meta[field] for field in _FIELDS})
    return meta
