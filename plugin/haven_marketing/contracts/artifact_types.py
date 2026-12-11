"""산출물 유형 등록부: 유형마다 data.json 의 JSON 스키마와 어휘 계약 검사.

버전 저장(state/versions.py)은 여기 등록된 유형만 받고, 스키마와 계약을 통과해야 저장한다(PRD §3.3, §7.2).
위반은 필드, 값, 허용 목록과 함께 돌려준다. 통과하면 그 버전이 쓴 어휘 참조(vocab_refs)를 돌려주고,
계약에서 그 어휘가 지워지면 버전에 근거 낡음이 붙는다.
새 유형을 만드는 노드는 TYPES 에 스키마와 검사를 더한다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

import jsonschema

from ..state import hashing
from . import rules
from .store import ContractSet, ref

_PACKAGE = Path(__file__).resolve().parent
UTM_PARAMS = rules.UTM_PARAMS


class ContractViolation(Exception):
    """스키마 또는 계약 위반으로 저장을 거부한다. violations: [{field, value, kind, message, allowed, contract, vocab}]."""

    def __init__(self, violations: list[dict]) -> None:
        super().__init__("; ".join(f"{item['field']}: {item['message']}" for item in violations))
        self.violations = violations


class UnknownArtifactType(Exception):
    """스키마가 등록되지 않은 유형은 저장할 수 없다."""


class Check:
    """검사 한 번의 결과를 모은다."""

    def __init__(self, contracts: ContractSet) -> None:
        self.contracts = contracts
        self.violations: list[dict] = []
        self.refs: set[str] = set()

    def fail(self, field: str, value: object, kind: str, message: str, allowed: list[str],
             contract: str | None = None, vocab: str | None = None) -> None:
        self.violations.append({
            "field": field, "value": value, "kind": kind, "message": message, "allowed": allowed,
            "contract": contract, "vocab": vocab,
        })

    def vocab(self, field: str, value: object, contract: str, *table: str) -> bool:
        """값이 그 계약의 그 표(코드가 키인 객체)에 있어야 한다. 있으면 참조를 기록한다."""
        pointer = "".join("/" + hashing.pointer_escape(token) for token in table)
        allowed = self.contracts.codes(contract, pointer)
        if not isinstance(value, str) or value not in allowed:
            self.fail(field, value, "vocab", f"{contract} 계약의 {pointer} 에 없는 값이다", allowed, contract, pointer)
            return False
        self.refs.add(ref(contract, *table, value))
        return True


def _packaged_schema(name: str) -> Callable[[ContractSet], dict]:
    return lambda contracts: json.loads((_PACKAGE / "artifact_schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))


def _check_brief(data: dict, check: Check) -> None:
    # 브리프 스키마는 사용자가 고치는 계약이다. 기간이 부록의 모양(start·end 문자열)일 때만 날짜를 본다.
    period = data.get("period")
    if not isinstance(period, dict):
        return
    days = {}
    for edge in ("start", "end"):
        if not isinstance(period.get(edge), str):
            continue
        try:
            days[edge] = date.fromisoformat(period[edge])
        except ValueError:
            check.fail(f"/period/{edge}", period[edge], "format", "YYYY-MM-DD 형식의 날짜가 아니다", ["YYYY-MM-DD"], "brief")
    if len(days) == 2 and days["end"] < days["start"]:
        check.fail("/period/end", period["end"], "format", "종료일이 시작일보다 앞선다", [f">= {period['start']}"], "brief")


def _check_naming_table(data: dict, check: Check) -> None:
    naming = check.contracts.get("naming_rules")
    for index, row in enumerate(data["rows"]):
        base = f"/rows/{index}"
        if not check.vocab(f"{base}/level", row["level"], "naming_rules", "levels"):
            continue
        order = naming["levels"][row["level"]]
        tokens = row["tokens"]
        if set(tokens) != set(order):
            check.fail(f"{base}/tokens", sorted(tokens), "tokens", f"{row['level']} 단계의 토큰은 {', '.join(order)} 이다", order,
                       "naming_rules", f"/levels/{row['level']}")
            continue
        for token in order:
            field, value = f"{base}/tokens/{hashing.pointer_escape(token)}", tokens[token]
            problem = rules.naming_token_problem(value, naming)
            if problem:
                check.fail(field, value, "forbidden_char", problem, rules.naming_allowed(naming), "naming_rules")
            elif naming["tokens"][token]["kind"] == "code":
                check.vocab(field, value, "naming_rules", "codes", token)
            else:
                problem = rules.naming_value_problem(token, value, naming)
                if problem:
                    check.fail(field, value, "format", problem, [], "naming_rules", f"/tokens/{token}")
        expected = naming["separator"].join(tokens[token] for token in order)
        if row["name"] != expected:
            check.fail(f"{base}/name", row["name"], "name_mismatch", "이름이 토큰을 순서대로 이은 것과 다르다", [expected],
                       "naming_rules")
        code = row.get("creative_code")
        if code is not None and not rules.is_creative_code(code, naming):
            rule = naming["creative_code"]
            check.fail(f"{base}/creative_code", code, "format", "소재 코드 모양이 아니다",
                       [f"{rule['prefix']} + 숫자 {rule['digits']}자리"], "naming_rules", "/creative_code")
        elif code is not None:
            in_name = [tokens[token] for token in order if naming["tokens"][token]["kind"] == "creative_code"]
            if in_name and code not in in_name:  # 줄이 가리키는 소재와 이름에 든 소재 코드가 다르다
                check.fail(f"{base}/creative_code", code, "link_mismatch", "이름의 소재 코드와 다르다", in_name, "naming_rules")


def _check_utm_table(data: dict, check: Check) -> None:
    utm = check.contracts.get("utm_rules")
    allowed_chars = rules.utm_allowed(utm)
    for index, row in enumerate(data["rows"]):
        base = f"/rows/{index}"
        before = len(check.violations)
        for param in utm["required_params"]:
            if row.get(param) in (None, ""):
                check.fail(f"{base}/{param}", row.get(param), "required", "필수 UTM 파라미터가 비었다", [], "utm_rules",
                           "/required_params")
        bad = False
        for param in UTM_PARAMS:
            value = row.get(param)
            problem = None if value in (None, "") else rules.utm_value_problem(value, utm)
            if problem:
                bad = bad or param in ("utm_source", "utm_medium")
                check.fail(f"{base}/{param}", value, "forbidden_char", problem, allowed_chars, "utm_rules", "/encoding")
        if not bad and check.vocab(f"{base}/utm_source", row["utm_source"], "utm_rules", "source_medium"):
            check.vocab(f"{base}/utm_medium", row["utm_medium"], "utm_rules", "source_medium", row["utm_source"])
        landing_problem = rules.utm_landing_problem(row["landing_url"])
        if landing_problem:
            check.fail(f"{base}/landing_url", row["landing_url"], "query_conflict", landing_problem, [], "utm_rules")
        if len(check.violations) == before:
            # 값이 모두 맞을 때만 주소를 대조한다. 최종 주소는 코드가 만든 것과 글자까지 같아야 한다(`utm.build`).
            expected = rules.utm_final_url(row["landing_url"], row)
            if row["final_url"] != expected:
                check.fail(f"{base}/final_url", row["final_url"], "url_mismatch",
                           "최종 주소가 랜딩 주소에 이 줄의 UTM 값을 붙인 것과 다르다", [expected], "utm_rules")


@dataclass(frozen=True)
class TypeSpec:
    schema: Callable[[ContractSet], dict]
    check: Callable[[dict, Check], None] | None = None


TYPES: dict[str, TypeSpec] = {
    "brief": TypeSpec(lambda contracts: contracts.get("brief"), _check_brief),
    "naming_table": TypeSpec(_packaged_schema("naming_table"), _check_naming_table),
    "utm_table": TypeSpec(_packaged_schema("utm_table"), _check_utm_table),
}


def schema_for(artifact_type: str, contracts: ContractSet) -> dict:
    if artifact_type not in TYPES:
        raise UnknownArtifactType(f"{artifact_type} 유형의 data.json 스키마가 아직 등록되지 않았다")
    return TYPES[artifact_type].schema(contracts)


def _pointer(path) -> str:
    return "".join("/" + hashing.pointer_escape(str(part)) for part in path)


def check(artifact_type: str, data: object, contracts: ContractSet) -> list[str]:
    """스키마와 어휘 계약을 본다. 통과하면 이 내용이 쓴 어휘 참조 목록, 아니면 ContractViolation."""
    schema = schema_for(artifact_type, contracts)
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    violations = [
        {
            "field": _pointer(error.absolute_path), "value": error.instance if not isinstance(error.instance, (dict, list)) else None,
            "kind": "schema", "message": error.message,
            "allowed": [str(item) for item in error.validator_value] if error.validator == "enum" else [],
            "contract": "brief" if artifact_type == "brief" else None, "vocab": None,
        }
        for error in sorted(validator.iter_errors(data), key=lambda error: _pointer(error.absolute_path))
    ]
    if violations:
        raise ContractViolation(violations)
    result = Check(contracts)
    spec = TYPES[artifact_type]
    if spec.check is not None:
        spec.check(data, result)
    if result.violations:
        raise ContractViolation(result.violations)
    return sorted(result.refs)


def violations(artifact_type: str, data: dict, contracts: ContractSet) -> list[dict]:
    """그 유형의 어휘·글자 검사만 돌려 위반 목록을 돌려준다(스키마는 보지 않는다). 계산기의 lint 가 저장 검사와 같은 규칙을 쓴다."""
    result = Check(contracts)
    TYPES[artifact_type].check(data, result)
    return result.violations
