"""수의 규칙(부록 L "수의 규칙"): 자릿수, 반올림, 대조. 계산기 출력, 산출물 스키마의 `x-haven-scale`, 저장 검사의 재실행 대조가 이 한 곳을 쓴다.

- 값의 종류마다 소수 자릿수가 하나다(SCALES). 계산기는 중간값을 자르지 않고 출력만 그 자릿수로 반올림한다.
- 반올림은 0 에서 먼 쪽으로 올리는 반올림(ROUND_HALF_UP)이다. 표본 수와 기간(일)만 올림이다.
- 대조에는 허용 오차가 없다: 같은 자릿수로 맞춘 값이 완전히 같아야 한다.
- 계산기 밖으로는 JSON 수(int, float)만 나간다. Decimal 은 이 모듈과 계산기 안에서만 쓴다.
"""
from __future__ import annotations

import math
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

from ..state.hashing import SCALE_KEYWORD

SCALES = {"money": 2, "count": 2, "share": 4, "multiple": 4, "stat": 4, "rate": 6, "p_value": 6}
PRECISION = 28  # 십진 연산의 유효숫자(mix.*). lift.* 의 통계량은 배정밀도로 계산한 뒤 같은 규칙으로 반올림한다
MAX_AMOUNT = 10**12  # 금액·건수 입력의 상한: 배정밀도가 소수 2자리를 정확히 담는 범위 안이다


def dec(value: int | float | Decimal) -> Decimal:
    """JSON 수를 십진수로. float 는 가장 짧은 십진 표기(repr)로 읽는다: 0.1 은 0.1 이다."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"수가 아니다: {value!r}")
    return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)


def _unit(kind: str) -> Decimal:
    return Decimal(1).scaleb(-SCALES[kind])


def rounded(value: int | float | Decimal, kind: str) -> float:
    """그 종류의 자릿수로 반올림한 JSON 수. 음의 0 은 0 이다."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"유한한 수가 아니다: {value!r}")
    fixed = dec(value).quantize(_unit(kind), rounding=ROUND_HALF_UP)
    return float(abs(fixed) if fixed == 0 else fixed)


def floored(value: Decimal, kind: str) -> Decimal:
    """그 자릿수에서 내림(최대 잔여법의 첫 단계)."""
    return value.quantize(_unit(kind), rounding=ROUND_FLOOR)


def ceiling(value: int | float | Decimal) -> int:
    """정수로 올림(표본 수, 기간)."""
    return int(dec(value).to_integral_value(rounding=ROUND_CEILING))


def unit(kind: str) -> Decimal:
    """그 종류의 가장 작은 단위(금액이면 0.01)."""
    return _unit(kind)


def schema(kind: str, *, nullable: bool = False, **more) -> dict:
    """그 종류의 수를 담는 JSON 스키마 조각. 자릿수 선언이 해시 규격(부록 D)과 저장 검사에 쓰인다."""
    return {"type": ["number", "null"] if nullable else "number", SCALE_KEYWORD: SCALES[kind], **more}


def same(left: object, right: object) -> bool:
    """재실행 대조: 두 JSON 값이 완전히 같은가. 수는 값으로 본다(2 와 2.0 은 같다). 참·거짓은 수가 아니다."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return dec(left) == dec(right)
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(same(a, b) for a, b in zip(left, right))
    return type(left) is type(right) and left == right


def differences(stored: object, computed: object, where: str = "") -> list[tuple[str, object, object]]:
    """재실행 결과와 다른 자리들: (JSON 포인터, 저장된 값, 다시 계산한 값). 없는 자리는 한쪽이 Ellipsis 다."""
    if isinstance(stored, dict) and isinstance(computed, dict):
        found = []
        for key in sorted({*stored, *computed}):
            token = str(key).replace("~", "~0").replace("/", "~1")
            found += differences(stored.get(key, ...), computed.get(key, ...), f"{where}/{token}")
        return found
    if isinstance(stored, list) and isinstance(computed, list) and len(stored) == len(computed):
        return [item for index, (a, b) in enumerate(zip(stored, computed)) for item in differences(a, b, f"{where}/{index}")]
    return [] if same(stored, computed) else [(where, stored, computed)]
