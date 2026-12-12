"""`utm.build`, `utm.lint` (부록 L): UTM 생성과 인코딩·중복·쿼리 충돌·미등록 값 검사."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

from ..contracts import artifact_types, rules
from ..contracts.store import ContractSet
from . import VIOLATIONS, Calculator, duplicates

_VALUE = {"type": ["string", "null"]}
_ITEM = {
    "type": "object", "required": ["landing_url", "utm_source", "utm_medium"], "additionalProperties": False,
    "properties": {"landing_url": {"type": "string"}, "utm_source": {"type": "string"}, "utm_medium": {"type": "string"},
                   "utm_campaign": _VALUE, "utm_content": _VALUE, "utm_term": _VALUE, "creative_code": _VALUE},
}
_ROW = {**_ITEM, "required": [*_ITEM["required"], "final_url"], "properties": {**_ITEM["properties"], "final_url": _VALUE}}


_ENCODED = re.compile(r"(%[0-9A-Fa-f]{2})")


def encode(value: str, utm: dict) -> str:
    """사람이 쓴 값을 계약의 인코딩 규칙대로 바꾼다: NFC, 앞뒤 공백 제거, 소문자(규칙이 lower 일 때), 공백은 정한 글자로,
    나머지는 퍼센트 인코딩. 이미 인코딩된 `%XX` 는 그대로 둔다(두 번 돌려도 값이 같다)."""
    text = unicodedata.normalize("NFC", " ".join(value.split()))
    if utm["encoding"]["case"] == "lower":
        text = text.lower()
    parts = _ENCODED.split(text.replace(" ", utm["encoding"]["space"]))
    return "".join(part.upper() if _ENCODED.fullmatch(part) else quote(part, safe="-._~") for part in parts)


def build(payload: dict, contracts: ContractSet) -> dict:
    """UTM 값을 인코딩하고 최종 주소를 만든다. 랜딩 주소에 붙일 수 없으면(https 아님, 쿼리 충돌) 최종 주소는 null 이고 위반으로 알린다."""
    utm = contracts.get("utm_rules")
    rows, violations = [], []
    for index, item in enumerate(payload["items"]):
        row = {**item}
        for param in rules.UTM_PARAMS:
            row[param] = encode(item[param], utm) if isinstance(item.get(param), str) and item[param].strip() else None
        problem = rules.utm_landing_problem(item["landing_url"])
        if problem:
            violations.append({"field": f"/items/{index}/landing_url", "value": item["landing_url"], "kind": "query_conflict",
                               "message": problem, "allowed": [], "contract": "utm_rules", "vocab": None})
        row["final_url"] = None if problem else rules.utm_final_url(item["landing_url"], row)
        rows.append(row)
    return {"rows": rows, "violations": violations}


def lint(payload: dict, contracts: ContractSet) -> dict:
    """UTM 표의 저장 검사와 같은 규칙(필수 파라미터, 인코딩, source·medium 어휘, 쿼리 충돌, 최종 주소)에 줄 중복을 더해 본다."""
    violations = artifact_types.violations("utm_table", {"rows": payload["rows"]}, contracts)
    violations += duplicates(payload["rows"], "final_url", "같은 최종 주소가 두 번 있다")
    return {"ok": not violations, "violations": violations}


CALCULATORS = (
    Calculator(
        "utm.build", "1.0.0", "UTM 생성",
        {"type": "object", "required": ["items"], "additionalProperties": False,
         "properties": {"items": {"type": "array", "items": _ITEM}}},
        {"type": "object", "required": ["rows", "violations"], "additionalProperties": False,
         "properties": {"rows": {"type": "array", "items": _ROW}, "violations": VIOLATIONS}},
        build,
    ),
    Calculator(
        "utm.lint", "1.0.0", "UTM 검사",
        {"type": "object", "required": ["rows"], "additionalProperties": False,
         "properties": {"rows": {"type": "array", "items": _ROW}}},
        {"type": "object", "required": ["ok", "violations"], "additionalProperties": False,
         "properties": {"ok": {"type": "boolean"}, "violations": VIOLATIONS}},
        lint,
    ),
)
