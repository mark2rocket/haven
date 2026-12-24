"""디스크에 확정된 프로젝트 로그와 마지막으로 사본을 시도한 위치를 대조한다."""
from __future__ import annotations

import logging
import threading

from .. import event_stream, settings
from ..state import layout, log
from ..state.workspace import needs_folder
from . import records

logger = logging.getLogger("haven_marketing")
_monitor = None


def pending(slug, entry):
    seq, offset = entry.get("cursor", (0, 0))
    try:
        lines, _ = log.read_from(layout.state_log_file(slug), offset, seq)
    except (OSError, log.LogCorrupt):
        return True
    return any(needs_folder(line) for line in lines)


def _listen(tail, stopped, schedule):
    while not stopped.wait(1):
        try:
            changes = {event["project_id"]: event["payload"]["seq"] for event in tail.poll()
                       if event["type"] != "inbox.changed" and needs_folder(event["payload"])}
            if not changes:
                continue
            with records.catalog(settings.folder_root()) as (_, entries):
                for slug, seq in changes.items():
                    # 이 앱이나 다른 작업자가 이미 처리한 줄로 같은 파일을 또 쓰지 않는다.
                    if seq > entries.get(slug, {}).get("cursor", (0, 0))[0]:
                        schedule(slug)
        except Exception:
            logger.exception("다른 작업자가 확정한 프로젝트 기록을 읽지 못했습니다.")


def start(schedule):
    global _monitor
    if _monitor is not None:
        return
    # 기동 때 채울 프로젝트를 읽기 전에 시작해야 그 사이의 확정도 놓치지 않는다.
    stopped = threading.Event()
    watcher = threading.Thread(target=_listen, args=(event_stream.LogTail(), stopped, schedule),
                               daemon=True, name="haven-folder-events")
    watcher.start()
    _monitor = stopped, watcher


def stop():
    global _monitor
    if _monitor:
        stopped, watcher = _monitor
        stopped.set()
        watcher.join()
        _monitor = None
