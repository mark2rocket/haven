"""계산기 카탈로그(부록 L). 모든 계산기는 id, version, 입력·출력 JSON 스키마를 가진다.

계산기는 결정론적이다: 같은 입력과 같은 계약이면 같은 출력이다. 모델을 부르지 않는다.
글자 규칙은 `contracts/rules.py` 하나를 저장 검사와 함께 쓴다.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import InvalidOperation
from typing import Callable

import jsonschema

from ..contracts.store import ContractSet
from ..state import hashing


class CalcError(Exception):
    """없는 계산기이거나 입력이 스키마에 맞지 않는다."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Calculator:
    id: str
    version: str
    title: str
    input_schema: dict
    output_schema: dict
    fn: Callable[[dict, ContractSet], dict]


def _registry() -> dict[str, Calculator]:
    from . import copy, evidence, image, lift, mix, naming, performance, utm

    return {calculator.id: calculator for module in (naming, utm, evidence, mix, performance, lift, copy, image) for calculator in module.CALCULATORS}


def catalog() -> list[dict]:
    return [
        {"id": item.id, "version": item.version, "title": item.title, "input_schema": item.input_schema,
         "output_schema": item.output_schema}
        for item in _registry().values()
    ]


def run(calculator_id: str, payload: object, contracts: ContractSet) -> dict:
    calculator = get(calculator_id)
    problems = [
        f"{''.join(f'/{part}' for part in error.absolute_path) or '/'}: {error.message}"
        for error in jsonschema.Draft202012Validator(calculator.input_schema).iter_errors(payload)
    ]
    if problems:
        raise CalcError(problems)
    try:  # 소수는 스키마가 자릿수를 정한 자리에만, 그 자릿수 안에서 받는다. 넘는 입력을 조용히 반올림하지 않는다(부록 L)
        hashing.canonical_json(payload, calculator.input_schema)
    except hashing.HashError as error:
        raise CalcError([str(error)]) from error
    from . import numbers

    try:
        output = calculator.fn(payload, contracts)
    except (numbers.OutOfRange, InvalidOperation, OverflowError) as error:
        # 결과를 정한 자릿수의 JSON 수로 정확히 담을 수 없다: 근사값을 내지 않고 입력을 거부한다(부록 L "수의 규칙")
        raise CalcError([f"/: 결과가 너무 커서 정확히 담을 수 없다. 더 작은 입력으로 계산한다 ({error or type(error).__name__})"]) from None
    jsonschema.Draft202012Validator(calculator.output_schema).validate(output)  # 계산기 자신의 약속
    hashing.canonical_json(output, calculator.output_schema)  # 출력의 수는 스키마가 정한 자릿수로 반올림돼 있다
    return output


def get(calculator_id: str) -> Calculator:
    """등록된 계산기. 없으면 CalcError."""
    calculator = _registry().get(calculator_id)
    if calculator is None:
        raise CalcError([f"없는 계산기: {calculator_id}. 쓸 수 있는 것: {', '.join(sorted(_registry()))}"])
    return calculator


VIOLATIONS = {"type": "array", "items": {"type": "object", "required": ["field", "kind", "message"]}}


def duplicates(rows: list[dict], key: str, message: str) -> list[dict]:
    """같은 값이 두 번 나온 줄(둘째부터)의 위반."""
    seen: dict[str, int] = {}
    found = []
    for index, row in enumerate(rows):
        value = row.get(key)
        if not isinstance(value, str):
            continue
        if value in seen:
            found.append({"field": f"/rows/{index}/{key}", "value": value, "kind": "duplicate",
                          "message": f"{message} ({seen[value] + 1}번째 줄과 같다)", "allowed": [], "contract": None, "vocab": None})
        else:
            seen[value] = index
    return found
