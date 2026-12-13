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
    slug: str, name: str, ctx: Ctx, *, market: str = "KR", currency: str = "KRW", timezone: str = "Asia/Seoul",
    sample: bool = False,
) -> dict:
    """프로젝트 폴더와 project.json 을 만든다. 통화·시장의 기본값은 KRW·한국(PRD §0.2-4).
    `sample` 은 설치할 때 만드는 샘플 프로젝트의 표시다(부록 A). 설치 절차의 줄(actor=system, origin=sample)로만 만들어진다."""
    workspace = Workspace(slug)
    if not isinstance(name, str) or not name.strip():
        raise StateError("프로젝트 이름이 비었다")
    with workspace.write(ctx, creating=True) as tx:
        if layout.project_file(slug).exists():
            raise StateError(f"이미 있는 프로젝트: {slug}")
        meta = {
            "id": slug, "slug": slug, "name": name.strip(), "status": "active", "market": market,
            "currency": currency, "timezone": timezone, "created_at": tx.ts, "settings": {},
            **({"sample": True} if sample else {}),
        }
        _write_file(meta)
        tx.on_rollback(lambda: layout.project_file(slug).unlink(missing_ok=True))
        tx.emit("project.created", {"kind": "project", "id": slug},
                detail={**{field: meta[field] for field in _FIELDS}, **({"sample": True} if sample else {})})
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
    browser = (changes.get("settings") or {}).get("research_browser") if isinstance(changes.get("settings"), dict) else None
    if browser is not None:
        from ..connectors import registry  # 연동 목록이 프로젝트 메타를 읽으므로 여기서 가져온다

        registry.check_browser_choice(browser)
    with Workspace(slug).write(ctx) as tx:
        before = load(slug)
        meta = {**before, **changes}
        _write_file(meta)
        tx.on_rollback(lambda: _write_file(before))
        tx.emit("project.updated", {"kind": "project", "id": slug}, detail={field: meta[field] for field in _FIELDS})
    return meta


def list_all() -> list[dict]:
    """모든 프로젝트의 메타(project.json). 이름순."""
    root = layout.workspaces_dir()
    slugs = sorted(path.name for path in root.iterdir() if (path / "project.json").is_file()) if root.is_dir() else []
    return [load(slug) for slug in slugs]


def owner_of(table: str, item_id: str, project: str | None = None) -> str:
    """ID 로 그것이 속한 프로젝트를 찾는다(REST 경로에 프로젝트가 없는 것: 산출물, 승인 카드, 실행, 증거)."""
    if table not in ("artifact", "approval", "run", "evidence"):
        raise ValueError(table)
    layout.check_id(item_id, "ID")
    found = None
    for meta in [load(project)] if project is not None else list_all():
        with Workspace(meta["slug"]).read() as db:
            if db.execute(f"SELECT 1 FROM {table} WHERE project_id=? AND id=?", (meta["slug"], item_id)).fetchone():
                if table != "artifact":
                    return meta["slug"]
                if found:
                    raise StateError("여러 프로젝트에 같은 산출물 ID가 있다. project를 지정한다")
                found = meta["slug"]
    if found:
        return found
    label = {"artifact": "산출물", "approval": "승인 카드", "run": "실행", "evidence": "증거"}[table]
    raise StateError(f"없는 {label}: {item_id}")
