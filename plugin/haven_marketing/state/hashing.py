"""해시 규격(부록 D): SHA-256, 정규화 JSON, JSON 포인터로 고른 필드의 해시."""
from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from decimal import Decimal
from pathlib import Path

SCALE_KEYWORD = "x-haven-scale"  # 스키마가 수의 소수 자릿수를 정하는 키


class HashError(ValueError):
    """정규화할 수 없는 값."""


class PointerMissing(LookupError):
    """JSON 포인터가 가리키는 자리가 없다."""


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _text(text: str, where: str) -> str:
    """NFC 로 맞춘 문자열. UTF-8 로 쓸 수 없는 글자(짝 없는 서로게이트)는 거부한다."""
    normalized = _nfc(text)
    try:
        normalized.encode("utf-8")
    except UnicodeEncodeError as error:
        raise HashError(f"{where or '/'}: UTF-8 로 쓸 수 없는 글자가 있다 (짝 없는 서로게이트)") from error
    return normalized


def _child_schema(schema: object, token: str | None) -> object:
    """객체 속성(token) 또는 배열 원소(token=None)의 스키마. 선언이 없으면 None."""
    if not isinstance(schema, dict):
        return None
    if token is None:
        return schema.get("items")
    properties = schema.get("properties")
    if isinstance(properties, dict) and token in properties:
        return properties[token]
    additional = schema.get("additionalProperties")
    return additional if isinstance(additional, dict) else None


def _number(value: int | float, schema: object, where: str) -> str:
    scale = schema.get(SCALE_KEYWORD) if isinstance(schema, dict) else None
    if scale is None:
        if isinstance(value, int):
            return str(value)
        raise HashError(f"{where or '/'}: 소수는 스키마가 자릿수({SCALE_KEYWORD})를 정한 자리에만 쓸 수 있다")
    if isinstance(value, float) and not math.isfinite(value):
        raise HashError(f"{where or '/'}: 유한한 수가 아니다")
    exact = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    fixed = exact.quantize(Decimal(1).scaleb(-scale))
    if fixed != exact:
        raise HashError(f"{where or '/'}: {value!r} 는 소수 {scale}자리를 넘는다. 반올림한 값을 저장한다")
    return format(abs(fixed) if fixed == 0 else fixed, "f")


def _encode(value: object, schema: object, where: str) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return _number(value, schema, where)
    if isinstance(value, str):
        return json.dumps(_text(value, where), ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        items = (_encode(item, _child_schema(schema, None), f"{where}/{index}") for index, item in enumerate(value))
        return "[" + ",".join(items) + "]"
    if isinstance(value, dict):
        members: dict[str, str] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise HashError(f"{where or '/'}: 객체의 키는 문자열이어야 한다")
            name = _text(key, where)
            if name in members:
                raise HashError(f"{where or '/'}: NFC 로 맞추면 같은 키가 둘이다: {name!r}")
            members[name] = _encode(item, _child_schema(schema, name), f"{where}/{name}")
        return "{" + ",".join(f"{json.dumps(name, ensure_ascii=False)}:{members[name]}" for name in sorted(members)) + "}"
    raise HashError(f"{where or '/'}: JSON 값이 아니다: {type(value).__name__}")


def canonical_json(value: object, schema: object = None) -> bytes:
    """정규화 JSON: UTF-8, NFC, 키는 코드 포인트 순, 공백 없음.
    정수는 십진수 그대로, 그 밖의 수는 스키마가 정한 자릿수의 고정 소수(지수 표기 없음)."""
    return _encode(value, schema, "").encode("utf-8")


def _skeleton(schema: object) -> dict:
    if not isinstance(schema, dict):
        return {}
    kept: dict = {}
    if SCALE_KEYWORD in schema:
        kept[SCALE_KEYWORD] = schema[SCALE_KEYWORD]
    if isinstance(schema.get("properties"), dict):
        kept["properties"] = {name: _skeleton(child) for name, child in schema["properties"].items()}
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            kept[key] = _skeleton(schema[key])
    return kept


def _declares_scale(skeleton: dict) -> bool:
    children = [*skeleton.get("properties", {}).values(), *(skeleton[key] for key in ("items", "additionalProperties") if key in skeleton)]
    return SCALE_KEYWORD in skeleton or any(_declares_scale(child) for child in children)


def scale_schema(schema: object) -> dict:
    """스키마에서 수의 자릿수 선언과 거기에 닿는 구조만 남긴 사본. 자릿수 선언이 하나도 없으면 빈 객체다.
    버전을 저장할 때 로그에 남긴다(부록 D): 나중에 스키마가 바뀌어도 그 버전의 해시는 저장할 때의 표기로 다시 계산한다."""
    skeleton = _skeleton(schema)
    return skeleton if _declares_scale(skeleton) else {}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_hash(value: object, schema: object = None) -> str:
    return sha256_hex(canonical_json(value, schema))


def file_hash(path: Path) -> str:
    """파일 바이트의 해시(첨부 파일)."""
    return sha256_hex(path.read_bytes())


def pointer_tokens(pointer: str) -> list[str]:
    """RFC 6901 포인터를 토큰으로. 빈 문자열은 문서 전체다."""
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise ValueError(f"JSON 포인터는 / 로 시작한다: {pointer!r}")
    return [token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")]


def pointer_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def resolve(document: object, pointer: str) -> object:
    """포인터가 가리키는 값. 없으면 PointerMissing."""
    current = document
    for token in pointer_tokens(pointer):
        if isinstance(current, dict) and token in current:
            current = current[token]
        elif isinstance(current, list) and token.isdigit() and int(token) < len(current):
            current = current[int(token)]
        else:
            raise PointerMissing(pointer)
    return current


def subschema(schema: object, pointer: str) -> object:
    """포인터 자리의 스키마(수의 자릿수를 찾는 데만 쓴다)."""
    current = schema
    for token in pointer_tokens(pointer):
        by_name = _child_schema(current, token)
        current = by_name if by_name is not None else _child_schema(current, None)
    return current


def field_hash(document: object, pointer: str, schema: object = None) -> str | None:
    """deps_hash_map 의 값: 상위 산출물 data.json 에서 포인터가 가리키는 필드의 해시. 필드가 없으면 None."""
    try:
        value = resolve(document, pointer)
    except PointerMissing:
        return None
    return json_hash(value, subschema(schema, pointer))
