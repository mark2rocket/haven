"""앱 기록 → 프로젝트 폴더. 판정은 results, 표시 형식은 documents, 사용자 파일 보호는 storage가 맡는다."""
from __future__ import annotations

import errno
import json
import logging
import threading
from pathlib import Path

from .. import exports, settings
from ..pipeline_definitions import DEFINITIONS
from ..state import artifacts, hashing, images, layout, lock, log, projects
from ..state.atomic import atomic_write
from ..state.workspace import StateError, guard_path, read_regular
from . import documents, storage
from .results import list_results

logger = logging.getLogger("haven_marketing")
DIRECTORIES = {key: f"{i} {pipe.name}" for i, pipe in enumerate(DEFINITIONS.values(), 1) for key in pipe.playbooks}


def _message(error):
    if isinstance(error, StateError):
        return str(error)
    if isinstance(error, OSError):
        return {errno.ENOSPC: "디스크에 여유 공간이 없습니다.", errno.EROFS: "읽기 전용 위치입니다.",
                errno.EACCES: "쓰기 권한이 없습니다.", errno.EPERM: "쓰기 권한이 없습니다.",
                errno.ENOENT: "상위 폴더가 없습니다.", errno.EEXIST: "같은 이름의 항목이 있습니다.",
                errno.ELOOP: "경로에 심볼릭 링크가 있습니다."}.get(error.errno, f"파일을 쓸 수 없습니다. 오류 {error.errno}")
    return f"사본을 만들 수 없습니다. {type(error).__name__}"


def _location(root):
    path = layout.folder_records_dir() / (hashing.sha256_hex(str(root).encode()) + ".json")
    guard_path(path)
    return path


def _read(path):
    return json.loads(read_regular(path)) if path.exists() else {}


def _name(meta, entries):
    used = {entry["directory"].casefold() for slug, entry in entries.items()
            if slug != meta["slug"] and entry.get("directory")}
    return storage.unique(meta["name"], used)


def status(previous=None):
    root = settings.folder_root()
    entries = _read(_location(root))
    items = []
    for meta in projects.list_all():
        slug = meta["slug"]
        entry = entries.get(slug, {})
        path = root / (entry.get("directory") or _name(meta, entries))
        items.append(dict(project=slug, name=meta["name"], path=str(path), filled_at=entry.get("filled_at"),
                          file_count=len(entry.get("files", {})), last_error=entry.get("last_error"),
                          preserved=entry.get("preserved", [])))
    return dict(root=str(root), previous_root=str(previous) if previous else None,
                previous_kept=previous is not None, projects=items)


def _outputs(meta, item, base, kind):
    slug = meta["slug"]
    if kind == "asset":
        _, image = images.read_version(slug, item)
        yield base.with_suffix(".png"), image
        return
    data = exports.without_sensitive(slug, artifacts.read_data(slug, item["type"], item))
    if kind in {"naming_table", "utm_table"}:
        yield base.with_suffix(".csv"), exports.csv_bytes(kind, data)
    yield base.with_suffix(".md"), documents.document(meta["name"], item, kind, data)


def _fill(fd, meta, entry):
    rows, sections, used, stems = [], {}, {}, {}
    changed = False
    entry["preserved"] = []
    errors = []
    for item in list_results(meta):
        kind = "design" if item["playbook_id"] == "lift.design" else item["type"]
        title, task, _ = documents.FORMATS[kind]
        directory = Path(DIRECTORIES[task])
        if kind == "asset":
            directory /= "소재"
        key = directory, item["artifact_id"]
        if key not in stems:
            stems[key] = storage.unique(title, used.setdefault(directory, set()))
        base = directory / f"{stems[key]} v{item['version']}"
        files = []
        if item["confirmed"]:
            try:
                for path, data in _outputs(meta, item, base, kind):
                    changed |= storage.put(fd, path, data, entry)
                    files.append(str(path))
                    sections.setdefault(str(directory), set()).add(title)
            except Exception as error:
                errors.append(error)
        rows.append(documents.row([item["title"], title, f"v{item['version']}", item["label"],
                                   item["maker"], item["date"], " · ".join(files) or "아직 사본 없음"]))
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


def _refresh(slug):
    records = layout.folder_records_dir()
    guard_path(records)
    with lock.locked(records):
        root = settings.folder_root()
        path = _location(root)
        entries = _read(path)
        meta = projects.load(slug)
        if meta["status"] == "archived" and entries.get(slug, {}).get("filled_at"):
            return
        entry = entries.setdefault(slug, {})
        try:
            if not _valid_root(root):
                raise StateError("프로젝트 폴더 위치를 확인해 주세요.")
            with storage.directory(root) as parent:
                storage.project_directory(parent, entry, _name(meta, entries))
                with storage.directory(Path(entry["directory"]), parent) as fd:
                    _fill(fd, meta, entry)
        except Exception as error:
            entry["last_error"] = dict(at=log.now(), message=_message(error))
        atomic_write(path, json.dumps(entries, ensure_ascii=False).encode())


def refresh(slug=None):
    """승인·실행·기동의 성공 여부와 분리한다. 사본 목록 자체도 쓸 수 없다면 로그에 남긴다."""
    try:
        slugs = [slug] if slug else sorted(p.parent.name for p in layout.workspaces_dir().glob("*/project.json"))
        for project in slugs:
            try:
                _refresh(project)
            except Exception:
                logger.exception("프로젝트 사본 기록을 갱신하지 못했습니다.")
    except Exception:
        logger.exception("프로젝트 목록을 읽지 못했습니다.")


def _catch_up():
    try:
        settings.initialize_folder_root()
    except Exception:
        logger.exception("프로젝트 폴더의 기본 위치를 저장하지 못했습니다.")
    refresh()


def startup():
    try:
        worker = threading.Thread(target=_catch_up, daemon=True, name="haven-folders")
        worker.start()
        return worker
    except RuntimeError:
        logger.exception("프로젝트 폴더를 채울 작업을 시작하지 못했습니다.")


def _valid_root(root):
    if root.anchor != "/" or ".." in root.parts or root == Path("/"):
        return False
    return not Path(str(root).casefold()).is_relative_to(str(layout.haven_home()).casefold())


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
