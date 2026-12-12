"""이벤트 스트림의 원천(부록 F): 각 프로젝트의 state_log 를 따라 읽어 이벤트 봉투로 만든다."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .state import layout

# 이 줄이 나가면 인박스가 바뀌었을 수 있다.
_INBOX_ACTIONS = frozenset({"approval.created", "approval.resolved", "run.updated", "task.stalled"})


def _envelope(event_type: str, project_id: str, ts: str, payload: dict) -> dict:
    """이벤트 봉투(부록 F)."""
    return {"type": event_type, "project_id": project_id, "ts": ts, "payload": payload}


class LogTail:
    """모든 프로젝트의 state_log 를 따라 읽는다. 연결한 뒤에 붙은 줄만 낸다.

    실행은 다른 프로세스(담당 프로필의 작업자)에서도 돌기 때문에 메모리 안의 큐가 아니라 로그 파일을 본다.
    줄은 통째로 붙고 디스크에 내려진 뒤에 보이므로, 줄바꿈으로 끝난 줄만 읽으면 반쪽 줄을 내지 않는다."""

    def __init__(self) -> None:
        self._offsets = {slug: self._size(slug) for slug in self._slugs()}

    @staticmethod
    def _slugs() -> list[str]:
        root = layout.workspaces_dir()
        return sorted(path.name for path in root.iterdir() if path.is_dir()) if root.is_dir() else []

    @staticmethod
    def _size(slug: str) -> int:
        path = layout.state_log_file(slug)
        return path.stat().st_size if path.is_file() else 0

    def poll(self) -> list[dict]:
        events: list[dict] = []
        for slug in self._slugs():
            offset = self._offsets.get(slug, 0)  # 연결 뒤에 생긴 프로젝트는 처음부터
            size = self._size(slug)
            if size < offset:  # 로그가 줄었다(재색인 등): 끝에서 다시 따라간다
                self._offsets[slug] = size
                continue
            if size == offset:
                continue
            with layout.state_log_file(slug).open("rb") as file:
                file.seek(offset)
                chunk = file.read(size - offset)
            complete = chunk[: chunk.rfind(b"\n") + 1]
            self._offsets[slug] = offset + len(complete)
            touched_inbox = False
            for raw in complete.splitlines():
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                events.append(_envelope(line["action"], slug, line["ts"], line))
                touched_inbox = touched_inbox or line["action"] in _INBOX_ACTIONS
            if touched_inbox:
                events.append(_envelope("inbox.changed", slug, datetime.now(timezone.utc).isoformat(timespec="milliseconds"), {}))
        return events
