"""사용자 폴더에서는 구성 요소마다 링크를 거부하고 열린 디렉터리 기준으로만 쓴다."""
from __future__ import annotations

import errno
import hashlib
import os
import re
import secrets
import stat
import unicodedata
from contextlib import contextmanager, suppress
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
def directory(path: Path, parent: int | None = None):
    """뿌리는 마지막 한 단계만 만든다. 끊긴 외장 경로를 통째로 만들지 않는다."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags) if parent is None else os.dup(parent)
    created = []
    try:
        parts = path.parts[1:] if parent is None else path.parts
        for i, name in enumerate(parts):
            info = _entry(fd, name)
            if info is None and (parent is not None or i == len(parts) - 1):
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
def project_directory(root, entry, name, resume):
    old = entry.get("directory")
    current = _entry(root, old) if old else None
    inode = entry.get("inode", (entry.pop("identity", None) or [None])[-1])
    if current and (not stat.S_ISDIR(current.st_mode) or current.st_ino != inode):
        raise StateError("기존 프로젝트 폴더가 다른 항목으로 바뀌었습니다.")
    other = _entry(root, name)
    if other and not stat.S_ISDIR(other.st_mode):
        raise StateError("같은 이름의 파일이 있어 폴더를 만들 수 없습니다.")
    if current and old != name:
        if other and other.st_ino != inode:
            raise StateError("같은 이름의 폴더가 이미 있습니다.")
        os.rename(old, name, src_dir_fd=root, dst_dir_fd=root)
    elif not current:
        if not other:
            entry["files"] = {}
        elif not ((resume and inode is None) or other.st_ino == inode):
            raise StateError("같은 이름의 폴더가 이미 있습니다.")
    with directory(Path(name), root) as fd:
        entry.update(directory=name, inode=os.fstat(fd).st_ino)
        entry.setdefault("files", {})
        yield fd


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


def _publish(fd, temp, name, content):
    try:
        os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
    except OSError as error:
        if error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS, errno.EXDEV, errno.EINVAL):
            raise
        # 하드링크가 없는 디스크에서도 사용자 파일이 먼저 생겼으면 덮어쓰지 않는다.
        handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(handle, "wb") as stream:
            try:
                stream.write(content)
                stream.flush()
                os.fsync(handle)
            except OSError:
                if os.path.samestat(os.fstat(handle), _entry(fd, name)):
                    os.unlink(name, dir_fd=fd)
                raise


def put(parent: int, path: Path, content: bytes, entry: dict) -> bool:
    """목록에 없던 이름은 원자적으로 새로 만들기만 한다. 고정 임시 이름도 사용자 파일일 수 있다."""
    key = str(path)
    expected = entry["files"].get(key)
    digest = hashlib.sha256(content).hexdigest()
    with directory(path.parent, parent) as fd:
        found = _existing(fd, path.name)
        intent = entry["intent"]
        if found and found != expected and intent.matches(key, found):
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
        intent.prepare(key, digest)
        temp = ".haven-" + secrets.token_hex(12)
        handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if found is None:
                _publish(fd, temp, path.name, content)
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
