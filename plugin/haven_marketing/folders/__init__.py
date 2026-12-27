"""앱 기록 → 프로젝트 폴더. 판정은 results, 표시 형식은 documents, 사용자 파일 보호는 storage가 맡는다."""
from __future__ import annotations

import errno
import json
import logging
import os
import threading
from functools import partial
from pathlib import Path

from .. import exports, settings
from ..pipeline_definitions import DEFINITIONS
from ..state import artifacts, hashing, images, index, layout, lock, log, projects
from ..state.atomic import atomic_write
from ..state.workspace import StateError, Workspace, guard_path
from . import documents, follow, records, storage
from .results import list_results

logger = logging.getLogger("haven_marketing")
DIRECTORIES = {key: f"{i} {pipe.name}" for i, pipe in enumerate(DEFINITIONS.values(), 1) for key in pipe.playbooks}
DIRECTORIES["custom.run"] = f"{len(DEFINITIONS) + 1} 내 작업"


def _message(error):
    if isinstance(error, StateError):
        return str(error)
    if isinstance(error, OSError):
        return {errno.ENOSPC: "디스크에 여유 공간이 없습니다.", errno.EROFS: "읽기 전용 위치입니다.",
                errno.EACCES: "쓰기 권한이 없습니다.", errno.EPERM: "쓰기 권한이 없습니다.",
                errno.ENOENT: "상위 폴더가 없습니다.", errno.EEXIST: "같은 이름의 항목이 있습니다.",
                errno.ENOTSUP: "이 디스크는 필요한 파일 작업을 지원하지 않습니다. 다른 위치를 선택해 주세요.",
                errno.ELOOP: "경로에 심볼릭 링크가 있습니다."}.get(
                    error.errno, "파일을 쓸 수 없습니다. 디스크 연결과 쓰기 권한을 확인한 뒤 다시 채워 주세요.")
    return "사본을 만들 수 없습니다. 산출물을 확인한 뒤 다시 채워 주세요."


def status(previous=None):
    root = settings.folder_root()
    try:
        with records.catalog(root) as (_, entries):
            recovered = entries.get("$recovered", False)
    except (OSError, StateError):
        entries, recovered = {}, False
    items = []
    for meta in projects.list_all():
        slug = meta["slug"]
        entry = entries.get(slug, {})
        path = str(root / entry["directory"]) if entry.get("directory") else None
        retry = follow.failures.get((records.location(root), slug))
        failure = retry.detail if retry else entry.get("last_error")
        items.append(dict(project=slug, name=meta["name"], path=path, filled_at=entry.get("filled_at"),
                          file_count=len(entry.get("files", {})), last_error=failure,
                          pending=follow.pending(slug, entry), preserved=entry.get("preserved", [])))
    return dict(root=str(root), recovered=recovered, previous_root=str(previous) if previous else None,
                previous_kept=previous is not None, projects=items)


def _outputs(meta, item, base, kind):
    slug = meta["slug"]
    if kind == "asset":
        _, image = images.read_version(slug, item)
        yield base.with_suffix(".png"), image
        return
    data = item.get("data")
    if data is None:
        data = exports.without_sensitive(slug, artifacts.read_data(slug, item["type"], item))
    if kind in {"naming_table", "utm_table"}:
        yield base.with_suffix(".csv"), exports.csv_bytes(kind, data)
    yield base.with_name(base.name + ".md"), documents.document(meta["name"], item, kind, data)


def _fill(fd, meta, entry):
    rows, sections, used, stems = [], {}, {}, {}
    changed = False
    entry["preserved"] = []
    errors = []
    for item in list_results(meta):
        kind = "design" if item["playbook_id"] == "lift.design" else item["type"]
        if kind not in documents.FORMATS:
            continue
        title, task, _ = documents.FORMATS[kind]
        directory = Path(DIRECTORIES[task])
        if kind == "asset":
            directory /= "소재"
        key = directory, item["artifact_id"]
        if key not in stems:
            stem = item["title"] if kind == "custom_result" else title
            stems[key] = storage.unique(stem, used.setdefault(directory, set()))
        base = directory / f"{stems[key]} v{item['version']}"
        files = []
        if "copy_error" in item:
            errors.append(item["copy_error"])
        if item["confirmed"]:
            try:
                for path, data in _outputs(meta, item, base, kind):
                    changed |= storage.put(fd, path, data, entry)
                    if str(path) not in entry["files"]:
                        continue
                    files.append(str(path))
                    sections.setdefault(str(directory), set()).add(title)
            except Exception as error:
                errors.append(error)
        if files:
            rows.append(documents.row([item["title"], title, f"v{item['version']}", item["label"],
                                       item["maker"], item["date"], " · ".join(files)]))
    # 같은 입력을 다시 채우면 시각만 바뀐 문서를 덮어쓰지 않는다.
    signature = hashing.sha256_hex(json.dumps([meta["name"], meta["market"], meta["currency"], rows]).encode())
    when = entry.get("filled_at")
    if not when or changed or signature != entry.get("signature"):
        when = log.now()
    for name, data in documents.guides(meta, rows, when, sections):
        try:
            storage.put(fd, Path(name), data, entry)
        except Exception as error:
            errors.append(error)
    if errors:
        raise errors[0]
    entry.update(filled_at=when, signature=signature, last_error=None)
    entry.pop("recover", None)


def _refresh(root, slug):
    directory = records.location(root).with_suffix("") / layout.check_id(slug, "프로젝트")
    guard_path(directory)
    with lock.locked(directory):
        if settings.folder_root() != root:
            return
        # 읽기 시작 시점까지만 처리했다고 기록한다. 도중에 확정된 판은 다음 갱신이 맡는다.
        with Workspace(slug).read() as db:
            cursor = index.cursor(db, slug)
        meta = projects.load(slug)
        entry, planned = records.reserve(root, meta)
        entry["cursor"] = cursor
        intent = records.Intent(directory)
        try:
            if not _valid_root(root):
                raise StateError("프로젝트 폴더 위치를 확인해 주세요.")
            with storage.directory(root) as parent:
                with storage.project_directory(parent, entry, planned, intent) as fd:
                    entry["intent"] = intent
                    _fill(fd, meta, entry)
        except Exception as error:
            entry["last_error"] = dict(at=log.now(), message=_message(error))
        for transient in ("intent", "reserved"):
            entry.pop(transient, None)
        records.remember(directory, entry)
        with records.catalog(root) as (path, entries):
            entries[slug] = entry
            atomic_write(path, json.dumps(entries, ensure_ascii=False).encode())
        if not entry["last_error"]:
            intent.finish()


def refresh(slug=None):
    """승인·실행·기동의 성공 여부와 분리한다. 사본 목록 자체도 쓸 수 없다면 로그에 남긴다."""
    try:
        slugs = [slug] if slug else sorted(p.parent.name for p in layout.workspaces_dir().glob("*/project.json"))
        for project in slugs:
            root = settings.folder_root()
            key = records.location(root), project
            try:
                _refresh(root, project)
                follow.failures.pop(key, None)
            except Exception as error:
                detail = dict(at=log.now(), message=_message(error))
                follow.failures[key] = follow.Retry(follow.failures.get(key), error,
                                                   "프로젝트 사본 기록을 갱신하지 못했습니다.", detail)
    except Exception:
        logger.exception("프로젝트 목록을 읽지 못했습니다.")


_jobs = {}
_mutex = threading.Lock()


def _run(slug, pending):
    while True:
        pending.clear()
        refresh(slug)
        with _mutex:
            if not pending.is_set():
                del _jobs[slug]
                return


def schedule(slug, *, if_idle=False):
    """한 프로젝트의 연속 사건은 한 작업자가 최신 로그까지 따라잡는다. 응답은 디스크를 기다리지 않는다."""
    with _mutex:
        if slug in _jobs:
            # 주기적인 확인만으로 느린 쓰기 직후에 같은 재시도가 쌓이지 않게 한다.
            if not if_idle:
                _jobs[slug][1].set()
            return
        pending = threading.Event()
        worker = threading.Thread(target=_run, args=(slug, pending), daemon=True, name="haven-folder")
        _jobs[slug] = worker, pending
        try:
            worker.start()
        except RuntimeError:
            del _jobs[slug]
            logger.exception("프로젝트 폴더 갱신을 예약하지 못했습니다.")


def wait():
    """프로세스 안에서 예약된 갱신을 기다린다. 요청 경로에서는 부르지 않는다."""
    with _mutex:
        threads = [thread for thread, _ in _jobs.values()]
    for thread in threads:
        thread.join()


def _catch_up(watch):
    if watch:
        try:
            follow.start(partial(schedule, if_idle=True))
        except Exception:
            logger.exception("프로젝트 폴더 갱신을 위한 로그 확인을 시작하지 못했습니다.")
    refresh()


def startup(*, watch=False):
    try:
        worker = threading.Thread(target=_catch_up, args=(watch,), daemon=True, name="haven-folders")
        worker.start()
        return worker
    except RuntimeError:
        logger.exception("프로젝트 폴더를 채울 작업을 시작하지 못했습니다.")


def _valid_root(root):
    if root.anchor != "/" or ".." in root.parts or root == Path("/"):
        return False
    internal = os.path.realpath(layout.haven_home())
    actual = Path(os.path.realpath(root))
    if Path(str(actual).casefold()).is_relative_to(internal.casefold()):
        return False
    # macOS의 데이터 볼륨과 홈은 realpath 문자열이 달라도 같은 디렉터리일 수 있다.
    for parent in (actual, *actual.parents):
        try:
            if os.path.samefile(parent, internal):
                return False
        except OSError:
            continue
    return True


def change_root(value):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("프로젝트 폴더 위치를 입력해 주세요.")
    root = Path(value).expanduser() if value.startswith("~/") else Path(value)
    if not _valid_root(root):
        raise ValueError("앱 데이터 폴더 밖의 절대 경로를 입력해 주세요.")
    old = settings.folder_root()
    settings.save_folder_root(root)
    refresh()
    return status(old if root != old else None)
