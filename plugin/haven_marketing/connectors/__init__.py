"""연동 목록, 권한표, 상태 점검 (PRD §4.4)."""
from __future__ import annotations

from ..state import projects
from ..state.workspace import Ctx, Workspace


def record(ctx: Ctx, action: str, target: dict, detail: dict, *, result: str = "ok") -> list[dict]:
    """연동·권한의 변화는 프로젝트에 속하지 않는다. 전역 로그는 없으므로 프로젝트마다 그 로그에 감사 줄로 남긴다(부록 J).
    프로젝트가 하나도 없으면 남길 곳이 없고, 설정 파일의 `updated_at`·`last_checked_at` 만 남는다."""
    lines: list[dict] = []
    for meta in projects.list_all():
        with Workspace(meta["slug"]).write(ctx) as tx:
            tx.emit(action, target, detail=detail, result=result)
        lines += tx.lines
    return lines
