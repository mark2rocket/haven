"""state_log.jsonl: 추가 전용 상태 로그(부록 J). 상태의 원본이고 감사 로그를 겸한다.

한 줄이 사건 하나다. 한 동작이 낳은 줄들은 같은 `txn`(첫 줄의 seq)과 `txn_len` 을 가진 묶음으로,
한 번에 붙고 전부 있거나 전부 없는 것으로 읽힌다.
쓰다가 끊긴 흔적은 파일 끝에만 생긴다: 줄바꿈 없는 마지막 줄, 또는 `txn_len` 보다 짧은 마지막 묶음.
읽을 때 그 꼬리는 버리고, 다음 쓰기가 프로젝트 잠금 안에서 잘라낸다. 그 밖의 손상은 오류다.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote_plus

from .. import enums

MASK = "***"
# 키 이름의 끝이 비밀 값을 뜻할 때만 가린다(access_token, apiKey, client_secret). 부분 일치로 잡으면
# 네이밍 표의 `tokens`, `token_count` 같은 값이 가려진다.
_SECRET_KEY = re.compile(
    r"(?i)(token|secret|passw(or)?d|api[_-]?key|access[_-]?key|authorization|signature|credentials?|cookies?)$"
)
_SECRET_PARAM = re.compile(r"(?i)^(key|sig|auth|code|session|jwt)$")
_URL = re.compile(r"(?i)https?://[^\s\"'<>]+")


class LogCorrupt(Exception):
    """state_log 가 끝이 아닌 곳에서 깨졌다. 재생을 멈춘다."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def secret_param(key: str) -> bool:
    """URL 쿼리의 그 키가 비밀 값을 뜻하는가(access_token, api_key, code, sig …). 로그 가림과 리서치 URL 관문이 같이 쓴다."""
    return bool(_SECRET_KEY.search(key) or _SECRET_PARAM.match(key))


def _mask_url(match: re.Match) -> str:
    # 문장 속 링크에는 포트 뒤에 괄호와 조사가 붙기도 한다. 주소를 검증·정규화하지 않고
    # 사용자 정보와 비밀 쿼리 값만 바꾼다. 잘못된 포트나 대괄호가 있어도 같은 규칙을 쓴다.
    text, suffix = match.group(0), ""
    # (주소?sig=값)를 처럼 마지막 값에 문장의 닫는 괄호가 붙은 경우다.
    if match.start() and match.string[match.start() - 1] == "(":
        link, closing, tail = text.rpartition(")")
        if closing and link.count("(") == link.count(")") and re.fullmatch(r"[가-힣.,!?]*", tail):
            text, suffix = link, closing + tail
    head, hash_mark, fragment = text.partition("#")
    base, question, query = head.partition("?")
    base = re.sub(r"^(https?://)[^/]*@", rf"\1{MASK}@", base, flags=re.IGNORECASE)
    fields = query.split("&")
    for i, field in enumerate(fields):
        key, equal, _ = field.partition("=")
        if equal and secret_param(unquote_plus(key)):
            fields[i] = key + equal + MASK
    return base + question + "&".join(fields) + hash_mark + fragment + suffix


def mask(value: object) -> object:
    """기록 전에 가린다: 비밀 값을 뜻하는 키의 값, URL 의 사용자 정보와 비밀 값 쿼리."""
    if isinstance(value, dict):
        return {
            key: MASK if isinstance(key, str) and _SECRET_KEY.search(key) and item not in (None, "") else mask(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [mask(item) for item in value]
    if isinstance(value, str):
        return _URL.sub(_mask_url, value)
    return value


def build_line(
    *,
    seq: int,
    ts: str,
    actor: str,
    origin: str,
    action: str,
    target: dict,
    agent: str | None = None,
    run_id: str | None = None,
    hashes: dict | None = None,
    result: str = "ok",
    detail: dict | None = None,
) -> dict:
    """부록 J 의 한 줄. txn·txn_len 은 묶음이 닫힐 때 붙는다."""
    return {
        "seq": seq,
        "ts": ts,
        "actor": enums.require("actor", actor),
        "agent": agent,
        "origin": enums.require("origin", origin),
        "action": enums.require("log_action", action),
        "target": mask(target),
        "run_id": run_id,
        "hashes": hashes or {},
        "result": enums.require("log_result", result),
        "detail": mask(detail or {}),
    }


def append(path: Path, lines: list[dict]) -> int:
    """묶음 하나를 붙이고 디스크에 내린다. 프로젝트 잠금 안에서, 꼬리를 정리한 뒤에만 부른다.
    붙인 뒤의 파일 크기를 돌려준다."""
    first = lines[0]["seq"]
    payload = b"".join(
        json.dumps({**line, "txn": first, "txn_len": len(lines)}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        + b"\n"
        for line in lines
    )
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        start = os.fstat(descriptor).st_size
        try:
            written = 0
            while written < len(payload):
                written += os.write(descriptor, payload[written:])
            os.fsync(descriptor)
        except BaseException:
            # 붙이다 실패했다(디스크에 내리지 못한 경우 포함). 호출자는 이 쓰기를 실패로 돌리고 만든 파일을 치우므로,
            # 붙인 바이트도 걷어낸다. 남겨 두면 다음 접근이 파일 없는 버전을 로그에서 되살린다.
            os.ftruncate(descriptor, start)
            raise
        return os.fstat(descriptor).st_size
    finally:
        os.close(descriptor)


def read_from(path: Path, offset: int, last_seq: int) -> tuple[list[dict], int]:
    """offset 뒤의 완성된 묶음들과, 그 끝의 바이트 위치를 돌려준다.
    offset 은 묶음의 경계여야 하고 last_seq 는 그 앞 마지막 줄의 번호다."""
    if not path.exists():
        if offset:
            raise LogCorrupt(f"{path}: 로그가 사라졌다")
        return [], 0
    with path.open("rb") as file:
        size = os.fstat(file.fileno()).st_size
        if size < offset:
            raise LogCorrupt(
                f"{path}: 로그가 줄었다 (기록 {offset}바이트, 지금 {size}바이트). "
                "남은 줄이 온전하면 `hermes haven doctor --reindex` 로 인덱스를 다시 만든다"
            )
        file.seek(offset)
        data = file.read()

    lines: list[dict] = []
    ends: list[int] = []  # 각 줄이 끝나는 바이트 위치
    position = offset
    expected = last_seq + 1
    for raw in data.split(b"\n")[:-1]:  # 마지막 조각은 줄바꿈이 없는 꼬리(비었거나 끊긴 줄)
        position += len(raw) + 1
        try:
            line = json.loads(raw)
        except ValueError as error:
            raise LogCorrupt(f"{path}: {expected}번째 줄을 읽을 수 없다 ({error})") from error
        if not isinstance(line, dict) or line.get("seq") != expected:
            raise LogCorrupt(f"{path}: 줄 번호가 이어지지 않는다 ({expected} 자리에 {line.get('seq') if isinstance(line, dict) else line!r})")
        first, length = line.get("txn"), line.get("txn_len")
        if not isinstance(first, int) or not isinstance(length, int) or not first <= expected < first + length:
            raise LogCorrupt(f"{path}: {expected}번째 줄의 묶음 표시가 맞지 않는다")
        lines.append(line)
        ends.append(position)
        expected += 1

    # 마지막 묶음이 다 붙지 못했으면 그 묶음을 버린다.
    if lines:
        first, length = lines[-1]["txn"], lines[-1]["txn_len"]
        if lines[-1]["seq"] != first + length - 1:
            if first <= last_seq:
                raise LogCorrupt(f"{path}: 묶음 {first} 이 기록된 경계를 걸친다")
            keep = first - last_seq - 1
            lines, ends = lines[:keep], ends[:keep]
    return lines, (ends[-1] if ends else offset)


def truncate(path: Path, size: int) -> None:
    """끊긴 꼬리를 잘라낸다. 프로젝트 잠금 안에서만 부른다."""
    if path.exists() and path.stat().st_size > size:
        os.truncate(path, size)
