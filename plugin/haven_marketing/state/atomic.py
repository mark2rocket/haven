"""파일 쓰기 규칙(부록 A): 임시 파일에 쓴 뒤 이름을 바꾼다."""
from __future__ import annotations

import os
from pathlib import Path


def atomic_write(path: Path, data: bytes) -> None:
    """임시 파일에 쓴 뒤 이름을 바꾼다. 기존 파일의 권한을 유지한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.haven-tmp")
    temporary.write_bytes(data)
    if path.exists():
        os.chmod(temporary, path.stat().st_mode & 0o7777)
    os.replace(temporary, path)
