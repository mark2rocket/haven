"""사용자 폴더에서는 구성 요소마다 링크를 거부하고 열린 디렉터리 기준으로만 쓴다."""
from __future__ import annotations

import ctypes
import errno
import hashlib
import os
import re
import secrets
import stat
import sys
import unicodedata
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path

from ..state.workspace import StateError


def safe_name(value: str) -> str:
    text = "".join(" " if c in '/\\:*?"<>|' or unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} else c
                   for c in unicodedata.normalize("NFC", value))
    text = " ".join(text.split()).encode()[:160].decode(errors="ignore").strip(" .") or "이름 없음"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", text.split(".")[0].rstrip(), re.I):
        text = "_" + text
    return text


def unique(value: str, used: set[str]) -> str:
    base = candidate = safe_name(value)
    number = 1
    while candidate.casefold() in used:
        number += 1
        candidate = f"{base} ({number})"
    used.add(candidate.casefold())
    return candidate


def _entry(parent: int, name: str):
    if not name or name in {".", ".."} or "/" in name:
        raise StateError("폴더 안에 쓸 수 없는 이름입니다.")
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        raise StateError("경로에 심볼릭 링크가 있습니다.")
    return info


@contextmanager
def directory(path: Path, parent: int | None = None, *, mode="ensure"):
    """뿌리는 마지막 한 단계만 만든다. 끊긴 외장 경로를 통째로 만들지 않는다."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags) if parent is None else os.dup(parent)
    created = []
    try:
        parts = path.parts[1:] if parent is None else path.parts
        for i, name in enumerate(parts):
            info = _entry(fd, name)
            if mode == "create" and info is not None:
                raise StateError("같은 이름의 폴더가 이미 있습니다.")
            if mode != "open" and info is None and (parent is not None or i == len(parts) - 1):
                os.mkdir(name, 0o700, dir_fd=fd)
                created.append((os.dup(fd), name))
            elif info and not stat.S_ISDIR(info.st_mode):
                raise StateError("같은 이름의 파일이 있어 폴더를 만들 수 없습니다.")
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)
        for parent_fd, name in reversed(created):
            with suppress(OSError):
                os.rmdir(name, dir_fd=parent_fd)  # 이 호출이 만든 빈 폴더만 사라진다.
            os.close(parent_fd)


@contextmanager
def project_directory(root, entry, name, intent):
    old = entry.get("directory")
    current = _entry(root, old) if old else None
    inode = entry.get("inode", (entry.pop("identity", None) or [None])[-1])
    if current and (not stat.S_ISDIR(current.st_mode) or current.st_ino != inode):
        raise StateError("기존 프로젝트 폴더가 다른 항목으로 바뀌었습니다. 그 폴더를 다른 곳으로 옮기거나 이름을 바꾼 뒤 다시 채우기를 실행해 주세요.")
    other = _entry(root, name)
    if other and not stat.S_ISDIR(other.st_mode):
        raise StateError("같은 이름의 파일이 있어 폴더를 만들 수 없습니다.")
    if current and old != name:
        if other and other.st_ino != inode:
            raise StateError("같은 이름의 폴더가 이미 있습니다.")
        os.rename(old, name, src_dir_fd=root, dst_dir_fd=root)
    elif other and not current and other.st_ino != inode and not intent.created(name, other.st_ino):
        raise StateError("같은 이름의 폴더가 이미 있습니다.")
    new = not current and not other
    with intent.creating(name) if new else nullcontext() as record:
        with directory(Path(name), root, mode="create" if new else "open") as fd:
            opened = os.fstat(fd).st_ino
            if new:
                record(opened)
                entry["files"] = {}
            elif opened != (current or other).st_ino:
                raise StateError("여는 동안 프로젝트 폴더가 바뀌었습니다.")
            entry.update(directory=name, inode=opened)
            entry.setdefault("files", {})
            try:
                yield fd
            finally:
                if new and not os.listdir(fd):
                    entry.pop("directory", None)
                    entry.pop("inode", None)


def _existing(fd: int, name: str):
    info = _entry(fd, name)
    if info is None:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise StateError(f"같은 이름의 항목을 보존했습니다. {name}")
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise StateError("일반 파일만 대조할 수 있습니다.")
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _publish(fd, temp, name):
    """새 파일을 한 번에 공개한다. 먼저 생긴 사용자 파일이 있으면 두 방법 모두 실패한다."""
    try:
        os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        return temp
    except OSError as error:
        if error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EXDEV, errno.EINVAL):
            raise
    # 하드링크를 지원하지 않는 볼륨. os.rename은 기존 파일을 덮어쓰므로 배타적 이름 변경을 요청한다.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, 4  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rename, flag = libc.renameat2, 1  # RENAME_NOREPLACE
    else:
        raise StateError("이 위치에서는 같은 이름의 파일을 안전하게 보호할 수 없습니다.")
    if rename(fd, os.fsencode(temp), fd, os.fsencode(name), flag) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return None


def put(parent: int, path: Path, content: bytes, entry: dict) -> bool:
    """목록에 없던 이름은 원자적으로 새로 만들기만 한다. 고정 임시 이름도 사용자 파일일 수 있다."""
    key = str(path)
    expected = entry["files"].get(key)
    digest = hashlib.sha256(content).hexdigest()
    with directory(path.parent, parent) as fd:
        found = _existing(fd, path.name)
        intent = entry["intent"]
        pending, leftover = intent.previous(key)
        if leftover:
            with suppress(StateError):
                if _existing(fd, leftover) == pending:
                    os.unlink(leftover, dir_fd=fd)
        if found and found != expected and pending == found:
            entry["files"][key] = expected = found
        if found and not expected:
            if entry.get("recover") or key in entry["previously_preserved"]:
                if entry.get("recover") and found == digest:
                    entry["files"][key] = found
                else:
                    entry["preserved"].append(key)
                return False
            raise StateError(f"같은 이름의 항목을 보존했습니다. {key}")
        if found and found != expected:
            entry["preserved"].append(key)
            return False
        if found == digest:
            return False
        temp = ".haven-" + secrets.token_hex(12)
        intent.prepare(key, digest, temp)
        handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            try:
                remaining = memoryview(content)
                while remaining:
                    remaining = remaining[os.write(handle, remaining):]
                os.fsync(handle)
            finally:
                os.close(handle)
            if found is None:
                temp = _publish(fd, temp, path.name)
            elif _existing(fd, path.name) == expected:
                os.replace(temp, path.name, src_dir_fd=fd, dst_dir_fd=fd)
                temp = None
            else:
                raise StateError(f"쓰는 동안 파일이 바뀌어 보존했습니다. {key}")
            entry["files"][key] = digest
            os.fsync(fd)
        finally:
            if temp:
                os.unlink(temp, dir_fd=fd)
    return True
