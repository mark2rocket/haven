"""근거 변경(drifted) 카드가 보여 줄 차이: 카드가 기록한 상위 필드 값과 지금 유효 버전의 값."""
from __future__ import annotations

from ..contracts import artifact_types, store
from ..state import artifacts, hashing
from ..state.workspace import Workspace
from . import cards


def diff(workspace: Workspace, approval_id: str) -> list[dict]:
    """카드의 deps_hash_map 가운데 지금 해시가 달라진 필드마다 {key, artifact_id, pointer, before, after, …}.
    before 는 카드가 기록한 해시와 같은 필드를 가진 상위 버전에서 찾는다(버전은 불변이라 남아 있다)."""
    card = cards.get(workspace, approval_id)
    contracts = store.load(workspace.project)
    changes = []
    with workspace.read() as db:
        for key, recorded in sorted(card["deps_hash_map"].items()):
            artifact_id, _, pointer = key.partition("#")
            upstream = artifacts.artifact_row(db, workspace.project, artifact_id)
            schema = artifact_types.schema_for(upstream["type"], contracts)

            def field(version: int) -> tuple[str | None, object]:
                data = artifacts.read_data(workspace.project, upstream["type"], artifact_id, version)
                try:
                    return hashing.field_hash(data, pointer, schema), hashing.resolve(data, pointer)
                except hashing.PointerMissing:
                    return None, None

            after_hash, after = field(upstream["effective_version"]) if upstream["effective_version"] else (None, None)
            if after_hash == recorded:
                continue
            versions = [row["version"] for row in db.execute(
                "SELECT version FROM artifact_version WHERE project_id=? AND artifact_id=? ORDER BY version DESC",
                (workspace.project, artifact_id),
            )]
            before_version, before = next(
                ((version, value) for version in versions for found, value in [field(version)] if found == recorded),
                (None, None),
            )
            changes.append({
                "key": key, "artifact_id": artifact_id, "pointer": pointer,
                "before_version": before_version, "before": before,
                "after_version": upstream["effective_version"], "after": after,
            })
    return changes
