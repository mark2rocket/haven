"""`naming.compose`, `naming.lint` (부록 L): 토큰 조합과 규칙 위반 검사."""
from __future__ import annotations

from ..contracts import artifact_types
from ..contracts.store import ContractSet
from . import VIOLATIONS, Calculator, duplicates

_TOKENS = {"type": "object", "additionalProperties": {"type": "string"}}
_ITEM = {
    "type": "object", "required": ["level", "tokens"], "additionalProperties": False,
    "properties": {"level": {"type": "string"}, "tokens": _TOKENS, "creative_code": {"type": ["string", "null"]}},
}
_ROW = {
    "type": "object", "required": ["level", "tokens", "name"], "additionalProperties": False,
    "properties": {"level": {"type": "string"}, "tokens": _TOKENS, "name": {"type": ["string", "null"]},
                   "creative_code": {"type": ["string", "null"]}},
}


def compose(payload: dict, contracts: ContractSet) -> dict:
    """토큰을 그 단계의 순서대로 구분자로 잇는다. 단계가 없거나 토큰이 모자라면 이름은 null 이고 위반으로 알린다."""
    naming = contracts.get("naming_rules")
    rows, violations = [], []
    for index, item in enumerate(payload["items"]):
        order = naming["levels"].get(item["level"])
        name = None
        if order is None:
            violations.append({"field": f"/items/{index}/level", "value": item["level"], "kind": "vocab",
                               "message": "naming_rules 계약에 없는 이름 단계다", "allowed": sorted(naming["levels"]),
                               "contract": "naming_rules", "vocab": "/levels"})
        elif set(item["tokens"]) != set(order):
            violations.append({"field": f"/items/{index}/tokens", "value": sorted(item["tokens"]), "kind": "tokens",
                               "message": f"{item['level']} 단계의 토큰은 {', '.join(order)} 이다", "allowed": order,
                               "contract": "naming_rules", "vocab": f"/levels/{item['level']}"})
        else:
            name = naming["separator"].join(item["tokens"][token] for token in order)
        rows.append({**item, "name": name})
    return {"rows": rows, "violations": violations}


def lint(payload: dict, contracts: ContractSet) -> dict:
    """네이밍 표의 저장 검사와 같은 규칙(글자, 어휘, 날짜·일련번호 모양, 이름과 토큰의 일치)에 이름 중복을 더해 본다."""
    violations = artifact_types.violations("naming_table", {"rows": payload["rows"]}, contracts)
    violations += duplicates(payload["rows"], "name", "같은 이름이 두 번 있다")
    return {"ok": not violations, "violations": violations}


CALCULATORS = (
    Calculator(
        "naming.compose", "1.0.0", "이름 조합",
        {"type": "object", "required": ["items"], "additionalProperties": False,
         "properties": {"items": {"type": "array", "items": _ITEM}}},
        {"type": "object", "required": ["rows", "violations"], "additionalProperties": False,
         "properties": {"rows": {"type": "array", "items": _ROW}, "violations": VIOLATIONS}},
        compose,
    ),
    Calculator(
        "naming.lint", "1.0.0", "이름 규칙 검사",
        {"type": "object", "required": ["rows"], "additionalProperties": False,
         "properties": {"rows": {"type": "array", "items": {**_ROW, "properties": {**_ROW["properties"], "name": {"type": "string"}}}}}},
        {"type": "object", "required": ["ok", "violations"], "additionalProperties": False,
         "properties": {"ok": {"type": "boolean"}, "violations": VIOLATIONS}},
        lint,
    ),
)
