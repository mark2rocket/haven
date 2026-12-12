"""정리한 원본과 버전 이미지. 파일명은 해시나 고정 이름으로 만들고 링크를 따라가지 않는다."""
from __future__ import annotations

import json
import os
import re
import stat
import secrets
from pathlib import Path

from ..calc import CalcError, image
from . import hashing, layout, lock
from .workspace import StateError


def guard(path: Path):
    if not path.is_relative_to(layout.haven_home()) or any(p.is_symlink() for p in (path, *path.parents)):
        raise StateError("이미지 경로에 심볼릭 링크가 있다")


def _read(path, maximum):
    guard(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise StateError("이미지는 일반 파일이어야 한다")
            data = stream.read(maximum + 1)
    except OSError:
        raise StateError("없는 이미지 파일이다") from None
    if len(data) > maximum:
        raise StateError("이미지 파일 상한을 넘었다")
    return data


def upload(project, encoded):
    pixels, _ = image.decode(image.unpack(encoded))
    raw = image.png(pixels)
    if len(raw) > image.MAX_INPUT:
        raise CalcError(["정리한 이미지가 8MiB를 넘는다"])
    digest = hashing.sha256_hex(raw)
    path = layout.source_file(layout.check_id(project, "프로젝트"), digest)
    folder = path.parent
    guard(folder)
    with lock.locked(folder):
        guard(path)
        if not path.exists():
            temporary = folder / ("." + secrets.token_hex(12) + ".tmp")
            guard(temporary)
            with temporary.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        elif _read(path, image.MAX_INPUT) != raw:
            raise StateError("저장된 원본이 바뀌었다")
    return dict(source_id=digest, width=pixels.width, height=pixels.height, bytes=len(raw))


def read_source(project, digest):
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise StateError("원본 ID 형식이 틀렸다")
    raw = _read(layout.source_file(layout.check_id(project, "프로젝트"), digest), image.MAX_INPUT)
    if hashing.sha256_hex(raw) != digest:
        raise StateError("원본이 바뀌었다")
    return raw


def metadata(project, item):
    if item["type"] != "asset":
        raise StateError("없는 소재다")
    folder = layout.version_dir(project, "asset", item["artifact_id"], item["version"])
    data = json.loads(_read(folder / "data.json", 1024 * 1024))
    if hashing.json_hash(data) != item["content_hash"]:
        raise StateError("소재 정보가 바뀌었다")
    return data


def read_version(project, item):
    data = metadata(project, item)
    folder = layout.version_dir(project, "asset", item["artifact_id"], item["version"])
    raw = _read(folder / "image.png", image.MAX_OUTPUT)
    if hashing.sha256_hex(raw) != data["attachments"]["image.png"]:
        raise StateError("소재 이미지가 바뀌었다")
    return data, raw
