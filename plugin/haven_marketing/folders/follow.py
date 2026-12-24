"""디스크에 확정된 프로젝트 로그와 마지막으로 사본을 시도한 위치를 대조한다."""
from __future__ import annotations

import logging
import threading

from .. import settings
from ..state import layout, log
from ..state.workspace import StateError, needs_folder
from . import records

logger = logging.getLogger("haven_marketing")
_monitor = None


def _needs_copy(slug, entry):
    seq, offset = entry.get("cursor", (0, 0))
    lines, _ = log.read_from(layout.state_log_file(slug), offset, seq)
    return any(needs_folder(line) for line in lines)


def pending(slug, entry):
    try:
        return _needs_copy(slug, entry)
    except (OSError, log.LogCorrupt):
        return True


def _listen(stopped, schedule):
    # 읽은 위치를 처리한 위치로 보지 않는다. 사본 기록이 따라온 로그만 다음 확인에서 건너뛴다.
    checked = {}
    while not stopped.wait(1):
        try:
            root = settings.folder_root()
            changes = {}
            for project in layout.workspaces_dir().glob("*/project.json"):
                slug = project.parent.name
                try:
                    size = layout.state_log_file(slug).stat().st_size
                    if checked.get(slug) != (root, size):
                        changes[slug] = size
                except OSError:
                    continue
            if not changes:
                continue
            with records.catalog(root) as (_, entries):
                positions = {slug: entries.get(slug, {}) for slug in changes}
            for slug, size in changes.items():
                try:
                    if _needs_copy(slug, positions[slug]):
                        schedule(slug)
                    else:
                        checked[slug] = root, size
                except (OSError, log.LogCorrupt, StateError, ValueError):
                    # 다음 주기에 이 프로젝트만 다시 확인한다.
                    continue
        except Exception:
            logger.exception("다른 작업자가 확정한 프로젝트 기록을 읽지 못했습니다.")


def start(schedule):
    global _monitor
    if _monitor is not None:
        return
    stopped = threading.Event()
    watcher = threading.Thread(target=_listen, args=(stopped, schedule),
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
