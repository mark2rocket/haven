"""파일 쓰기 규칙(부록 A): 임시 파일에 쓴 뒤 이름을 바꾼다. 쓴 내용은 디스크에 내린다."""
from __future__ import annotations

import os
from pathlib import Path


def write_durable(path: Path, data: bytes) -> None:
    """파일을 쓰고 디스크에 내린다."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    try:
        written = 0
        while written < len(data):
            written += os.write(descriptor, data[written:])
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_dir(directory: Path) -> None:
    """폴더 안의 이름 변경·생성을 디스크에 내린다."""
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def atomic_write(path: Path, data: bytes) -> None:
    """임시 파일에 쓴 뒤 이름을 바꾼다. 기존 파일의 권한을 유지한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.haven-tmp")
    write_durable(temporary, data)
    if path.exists():
        os.chmod(temporary, path.stat().st_mode & 0o7777)
    os.replace(temporary, path)
    sync_dir(path.parent)
