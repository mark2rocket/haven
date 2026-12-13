"""수의 규칙(부록 L "수의 규칙"): 자릿수, 반올림, 대조. 계산기 출력, 산출물 스키마의 `x-haven-scale`, 저장 검사의 재실행 대조가 이 한 곳을 쓴다.

- 값의 종류마다 소수 자릿수가 하나다(SCALES). 계산기는 중간값을 자르지 않고 출력만 그 자릿수로 반올림한다.
- 반올림은 0 에서 먼 쪽으로 올리는 반올림(ROUND_HALF_UP)이다. 표본 수와 기간(일)만 올림이다.
- 대조에는 허용 오차가 없다: 같은 자릿수로 맞춘 값이 완전히 같아야 한다.
- **계산에는 배정밀도가 끼지 않는다.** JSON 수(float)가 들어오는 곳은 `dec` 하나(가장 짧은 십진 표기로 읽는다)이고, 나가는 곳은
  `rounded` 하나다. 그 사이는 분수(Fraction: 유리수로 정해지는 값은 정확하다)와 십진수(Decimal: 무리수인 값만, PRECISION 자리)다.
  `rounded` 는 배정밀도 수를 받지 않는다: 계산 중간에 float 가 섞이면 여기서 멈춘다.
- 반올림한 값은 |값 × 10^자릿수| < 10^15 일 때만 낸다(OutOfRange). 그 안에서는 JSON 수(배정밀도)가 십진값을 그대로 담아서
  어느 쪽에서 읽어도(정수 변환, 십진 변환, 다른 언어의 수) 같은 값이다. 근사값을 저장하지 않는다.
- 사람이 읽는 글(view.md)의 수는 `shown` 하나가 산출물의 십진값으로 적는다.
"""
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from ..state.hashing import SCALE_KEYWORD

SCALES = {"money": 2, "count": 2, "share": 4, "multiple": 4, "stat": 4, "rate": 6, "p_value": 6}
PRECISION = 60  # 무리수 단계(제곱근, 분위수, p 값)의 십진 작업 자릿수(`stats.py`). 유리수 단계는 분수라 자릿수가 없다
MAX_AMOUNT = 10**12  # 금액·건수 입력의 상한: 배정밀도가 소수 2자리를 정확히 담는 범위 안이다
EXACT_LIMIT = 10**15  # 자릿수로 맞춘 정수(값 × 10^자릿수)의 상한: 유효숫자 15자리까지는 배정밀도가 십진값을 그대로 담는다


class OutOfRange(ArithmeticError):
    """정한 자릿수로 반올림한 값이 JSON 수가 정확히 담는 범위(EXACT_LIMIT) 밖이다. 계산기는 이 값을 내지 않는다."""


def dec(value: int | float | str | Decimal) -> Decimal:
    """JSON 수를 십진수로. **float 가 계산에 들어오는 한 곳이다**: 가장 짧은 십진 표기(repr)로 읽는다(0.1 은 0.1 이다).
    글은 십진 표기 그대로 읽는다."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        return Decimal(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"수가 아니다: {value!r}")
    read = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    if not read.is_finite():
        raise ValueError(f"유한한 수가 아니다: {value!r}")
    return read


def exact(value: int | float | str | Decimal | Fraction) -> Fraction:
    """JSON 수를 정확한 분수로(나눗셈을 해도 오차가 없다). float 는 `dec` 를 거친다."""
    return value if isinstance(value, Fraction) else Fraction(dec(value))


def _scaled(value: int | Decimal | Fraction, kind: str) -> int:
    """값 × 10^자릿수 를 0 에서 먼 쪽으로 반올림한 정수(부호 포함). 분수로 견주므로 절반의 경계가 정확하다."""
    if isinstance(value, (float, bool)):
        raise TypeError(f"배정밀도 수는 반올림하지 않는다(계산에 float 가 섞였다): {value!r}. numbers.dec 나 numbers.exact 로 읽은 값을 준다")
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError(f"유한한 수가 아니다: {value!r}")
    given = Fraction(value)
    size = abs(given) * 10 ** SCALES[kind]
    whole, rest = divmod(size.numerator, size.denominator)
    if 2 * rest >= size.denominator:
        whole += 1
    return -whole if given < 0 else whole


def rounded(value: int | Decimal | Fraction, kind: str) -> float:
    """그 종류의 자릿수로 반올림한 JSON 수. **계산에서 float 가 나가는 한 곳이다.** 음의 0 은 0 이다.
    |값 × 10^자릿수| 가 EXACT_LIMIT 이상이면 OutOfRange."""
    whole = _scaled(value, kind)
    if abs(whole) >= EXACT_LIMIT:
        raise OutOfRange(f"{kind} 값(× 10^{SCALES[kind]} = {whole})을 JSON 수가 소수 {SCALES[kind]}자리까지 정확히 담지 못한다")
    fixed = Decimal(whole).scaleb(-SCALES[kind])
    number = float(fixed)
    if dec(number) != fixed:  # 위 범위 안에서는 일어나지 않는다. 일어나면 근사값을 내지 않고 멈춘다
        raise OutOfRange(f"{kind} 값 {fixed} 을 JSON 수가 소수 {SCALES[kind]}자리까지 정확히 담지 못한다")
    return number


def shown(value: int | float) -> str:
    """사람이 읽는 글에 넣는 수: 산출물의 십진값 그대로이고 천 단위 쉼표만 넣는다(지수 표기도, 이진 근사의 정수 변환도 없다)."""
    return f"{dec(value).normalize():,f}"


def floored(value: Fraction, kind: str) -> Fraction:
    """그 자릿수에서 내림(최대 잔여법의 첫 단계)."""
    return Fraction(value * 10 ** SCALES[kind] // 1, 10 ** SCALES[kind])


def ceiling(value: int | Decimal | Fraction) -> int:
    """정수로 올림(표본 수, 기간)."""
    if isinstance(value, (float, bool)):
        raise TypeError(f"배정밀도 수는 올림하지 않는다: {value!r}")
    given = Fraction(value)
    return -(-given.numerator // given.denominator)


def unit(kind: str) -> Fraction:
    """그 종류의 가장 작은 단위(금액이면 0.01)."""
    return Fraction(1, 10 ** SCALES[kind])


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
