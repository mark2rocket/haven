"""정리한 원본과 버전 이미지. 파일명은 해시나 고정 이름으로 만들고 링크를 따라가지 않는다."""
from __future__ import annotations

import json
import os
import re
import secrets

from ..calc import CalcError, image
from . import hashing, layout, lock
from .workspace import StateError, guard_path, read_regular


def upload(project, encoded):
    pixels, _ = image.decode(image.unpack(encoded))
    raw = image.png(pixels)
    if len(raw) > image.MAX_INPUT:
        raise CalcError(["정리한 이미지가 8MiB를 넘는다"])
    digest = hashing.sha256_hex(raw)
    path = layout.source_file(layout.check_id(project, "프로젝트"), digest)
    folder = path.parent
    guard_path(folder)
    with lock.locked(folder):
        guard_path(path)
        if not path.exists():
            temporary = folder / ("." + secrets.token_hex(12) + ".tmp")
            guard_path(temporary)
            with temporary.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        elif read_regular(path, image.MAX_INPUT) != raw:
            raise StateError("저장된 원본이 바뀌었다")
    return dict(source_id=digest, width=pixels.width, height=pixels.height, bytes=len(raw))


def read_source(project, digest):
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise StateError("원본 ID 형식이 틀렸다")
    raw = read_regular(layout.source_file(layout.check_id(project, "프로젝트"), digest), image.MAX_INPUT)
    if hashing.sha256_hex(raw) != digest:
        raise StateError("원본이 바뀌었다")
    return raw


def metadata(project, item):
    folder = layout.version_dir(project, "asset", item["artifact_id"], item["version"])
    try:
        data = json.loads(read_regular(folder / "data.json", 1024 * 1024))
        digest = hashing.json_hash(data)
    except (ValueError, RecursionError):
        raise StateError("소재 정보를 읽을 수 없다") from None
    if digest != item["content_hash"]:
        raise StateError("소재 정보가 바뀌었다")
    return data


def read_version(project, item):
    if item["type"] != "asset":
        raise StateError("없는 소재다")
    data = metadata(project, item)
    folder = layout.version_dir(project, "asset", item["artifact_id"], item["version"])
    raw = read_regular(folder / "image.png", image.MAX_OUTPUT)
    if hashing.sha256_hex(raw) != data["attachments"]["image.png"]:
        raise StateError("소재 이미지가 바뀌었다")
    return data, raw
