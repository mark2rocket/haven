"""뿌리별 목록은 이름 예약과 결과 병합 때만 잠근다. 외부 폴더에 쓰는 동안에는 프로젝트만 잠근다."""
from __future__ import annotations

import json
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path

from ..state import hashing, layout, lock
from ..state.atomic import atomic_write
from ..state.workspace import guard_path, read_regular
from . import storage


def location(root):
    return layout.folder_records_dir() / (hashing.sha256_hex(str(root).encode()) + ".json")


def _valid(entries):
    if not isinstance(entries, dict):
        return False
    for slug, entry in entries.items():
        if slug == "$recovered" and entry is True:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("files", {}), dict):
            return False
        if any(not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
               for digest in entry.get("files", {}).values()):
            return False
        for field in ("preserved", "unmatched"):
            paths = entry.get(field, [])
            if not isinstance(paths, list) or not all(isinstance(key, str) for key in paths):
                return False
        cursor = entry.get("cursor", [0, 0])
        if not isinstance(cursor, list) or len(cursor) != 2 or not all(isinstance(n, int) and n >= 0 for n in cursor):
            return False
        if "inode" in entry and not isinstance(entry["inode"], int):
            return False
        if "recover" in entry and entry["recover"] is not True:
            return False
        failure = entry.get("last_error")
        if failure is not None and (not isinstance(failure, dict) or not all(
                isinstance(failure.get(key), str) for key in ("at", "message"))):
            return False
        for key in ("directory", "reserved"):
            if key in entry and (not isinstance(entry[key], str) or entry[key] in {"", ".", ".."} or "/" in entry[key]):
                return False
    return True


def save(path, entries):
    atomic_write(path, json.dumps(entries, ensure_ascii=False).encode())


def remember(directory, entry):
    # 목록이 깨져도 동명 프로젝트의 폴더와 안내 문서의 시각을 뒤바꾸지 않는다.
    if "directory" in entry:
        binding = {key: entry[key] for key in ("directory", "inode", "filled_at", "signature") if key in entry}
        path = directory / "binding"
        guard_path(path)
        save(path, binding)


def _recover(path):
    entries = {"$recovered": True}
    for binding in path.with_suffix("").glob("*/binding"):
        slug = binding.parent.name
        try:
            guard_path(binding)
            saved = json.loads(read_regular(binding))
            if _valid({slug: saved}) and "directory" in saved:
                entries[slug] = {key: saved.get(key) for key in ("directory", "inode", "filled_at", "signature")}
                entries[slug]["recover"] = True
        except (ValueError, RecursionError, OSError):
            continue
    save(path, entries)
    return entries


@contextmanager
def catalog(root):
    path = location(root)
    guard_path(path)
    with lock.locked(path.parent):
        if path.exists():
            try:
                entries = json.loads(read_regular(path))
                if not _valid(entries):
                    raise ValueError
            except (ValueError, RecursionError):
                path.rename(path.with_suffix(f".{secrets.token_hex(8)}.broken"))
                entries = _recover(path)
        elif any(path.parent.glob(f"{path.stem}.*.broken")):
            entries = _recover(path)
        else:
            entries = {}
        yield path, entries


def name(meta, entries):
    used = {entry[key].casefold() for slug, entry in entries.items()
            if slug not in {"$recovered", meta["slug"]} for key in ("directory", "reserved") if key in entry}
    return storage.unique(meta["name"], used)


def reserve(root, meta):
    slug = meta["slug"]
    with catalog(root) as (path, entries):
        entry = entries.get(slug, {})
        planned = name(meta, entries)
        if planned not in (entry.get("directory"), entry.get("reserved")):
            # 호출자에게는 이전 시도에서 남은 예약만 돌려준다.
            entries[slug] = dict(entry, reserved=planned)
            save(path, entries)
        return entry, planned


class Intent:
    """목록을 저장하기 전 끊긴 쓰기는 미리 기록한 해시와 내용이 일치할 때만 이어받는다."""

    def __init__(self, directory: Path):
        self.directory = directory

    def created(self, name, inode):
        path = self.directory / "created"
        return path.exists() and read_regular(path) == f"{inode} {name}".encode()

    @contextmanager
    def creating(self, name):
        # mkdir 전에 증거를 쓸 파일부터 열어 둔다. 이름 예약만으로 기존 폴더를 이어받지 않는다.
        path = self.directory / "created"
        guard_path(path)
        fd = os.open(path, os.O_WRONLY | os.O_TRUNC | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            def record(inode):
                data = f"{inode} {name}".encode()
                if os.write(fd, data) != len(data):
                    raise OSError("폴더 생성 기록이 불완전합니다.")
                os.fsync(fd)
            yield record
        finally:
            os.close(fd)

    def _path(self, key):
        return self.directory / (hashing.sha256_hex(key.encode()) + ".pending")

    def previous(self, key):
        path = self._path(key)
        if path.exists():
            digest, _, rest = read_regular(path).decode().partition(" ")
            temp, _, rest = rest.partition(" ")
            phase, _, prior = rest.partition(" ")
            if re.fullmatch("[0-9a-f]{64}", digest) and re.fullmatch(r"\.haven-[0-9a-f]{24}", temp):
                return digest, temp, phase or "ready", prior or None
        return None, None, None, None

    def prepare(self, key, digest, temp, phase, prior=None):
        path = self._path(key)
        guard_path(path)
        # 목록 저장과 다음 교체가 연달아 끊겨도, 교체 전 확인한 파일을 알아본다.
        data = f"{digest} {temp} {phase}" + (f" {prior}" if prior else "")
        atomic_write(path, data.encode())

    def cancel(self, key):
        self._path(key).unlink(missing_ok=True)

    def finish(self):
        (self.directory / "created").unlink(missing_ok=True)
        for path in self.directory.glob("*.pending"):
            path.unlink()
