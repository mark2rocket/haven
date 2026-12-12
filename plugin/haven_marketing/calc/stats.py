"""분포 함수(부록 L "통계 정의"): 표준 정규 분포와 스튜던트 t 분포의 꼬리 확률과 분위수, 제곱근.

배정밀도를 쓰지 않는다. 십진 `numbers.PRECISION` 자리로 계산한다: 정규 분포는 erf 의 급수(항이 전부 양수인 꼴), t 분포는 정수
자유도의 닫힌 식(Abramowitz·Stegun 26.7.3·26.7.4), 분위수는 누적 분포에 대한 뉴턴법이다. 표준 라이브러리만 쓴다(구현 플랜 §2).
받는 수는 JSON 수나 분수고(`numbers.exact` 로 읽는다) 내는 수는 십진수다.
"""
from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction
from functools import cache, wraps

from . import numbers

PI = Decimal("3.14159265358979323846264338327950288419716939937510582097494459230781640628620899")  # 소수 80자리
_TINY = Decimal(1).scaleb(-(numbers.PRECISION + 5))  # 급수를 끊는 크기(합에 대한 비)
_CLOSE = Decimal(1).scaleb(-(numbers.PRECISION - 10))  # 뉴턴법을 멈추는 걸음: 분위수는 소수 50자리까지 맞는다
_FAR = 15  # |z| 가 이보다 크면 양측 꼬리 확률은 10⁻⁴⁹ 보다 작다: 0 으로 낸다
_STEPS = 500


def precise(function):
    """십진 작업 자릿수 안에서 돌린다(주변의 기본 28자리를 따르지 않는다)."""
    @wraps(function)
    def run(*args, **kwargs):
        with localcontext() as context:
            context.prec = numbers.PRECISION
            return function(*args, **kwargs)
    return run


@precise
def decimal(value: int | float | Decimal | Fraction) -> Decimal:
    """수를 작업 자릿수의 십진수로: 유리수 단계에서 무리수 단계로 넘어가는 자리다."""
    if isinstance(value, Decimal):
        return value
    given = numbers.exact(value)
    return Decimal(given.numerator) / Decimal(given.denominator)


@precise
def root(value: int | Decimal | Fraction) -> Decimal:
    """제곱근."""
    return decimal(value).sqrt()


# ---- 표준 정규 분포 ----


def _erf(x: Decimal) -> Decimal:
    """erf(x) = 2/√π · e^(−x²) · Σ 2ⁿ x^(2n+1) / (1·3·5···(2n+1)), x ≥ 0. 항이 전부 양수라 더하면서 자릿수를 잃지 않는다."""
    square, term, total, n = x * x, x, x, 0
    while term > total * _TINY:
        n += 1
        term = term * 2 * square / (2 * n + 1)
        total += term
    return 2 * (-square).exp() * total / PI.sqrt()


def _cdf(x: Decimal) -> Decimal:
    """Φ(x)."""
    half = _erf(abs(x) / Decimal(2).sqrt()) / 2
    return (1 + 2 * half) / 2 if x >= 0 else (1 - 2 * half) / 2


@precise
def normal_two_sided_p(z: int | float | Decimal | Fraction) -> Decimal:
    """양측 p 값 = 2(1 − Φ(|z|)) = 1 − erf(|z|/√2)."""
    size = abs(decimal(z))
    return Decimal(0) if size > _FAR else 1 - _erf(size / Decimal(2).sqrt())


@cache
@precise
def _z(probability: Fraction) -> Decimal:
    if not 0 < probability < 1:
        raise ValueError(f"확률은 0 과 1 사이여야 한다: {probability}")
    if probability < Fraction(1, 2):
        return -_z(1 - probability)  # 대칭: z_p = −z_(1−p) 가 정확히 성립한다
    # Φ 는 x > 0 에서 오목하다: 0 에서 시작한 뉴턴법은 근의 왼쪽에서 단조롭게 다가간다.
    target, x, scale = decimal(probability), Decimal(0), (2 * PI).sqrt()
    for _ in range(_STEPS):
        step = (target - _cdf(x)) * scale * (x * x / 2).exp()
        x += step
        if abs(step) < _CLOSE:
            return x
    raise ArithmeticError("정규 분위수가 수렴하지 않았다")


def z_quantile(probability: int | float | Decimal | Fraction) -> Decimal:
    """표준 정규 분포의 분위수 z_p."""
    return _z(numbers.exact(probability))


# ---- 스튜던트 t 분포(정수 자유도) ----


def _atan(x: Decimal) -> Decimal:
    """arctan(x), x ≥ 0. arctan(x) = 2·arctan(x / (1 + √(1 + x²))) 로 줄인 뒤 급수로 구한다."""
    halvings = 0
    while x > Decimal("0.1"):
        x = x / (1 + (1 + x * x).sqrt())
        halvings += 1
    square, power, total, n = x * x, x, x, 0
    while abs(power) > total * _TINY:
        n += 1
        power = -power * square
        total += power / (2 * n + 1)
    return total * 2 ** halvings


def _inside(t: Decimal, df: int) -> Decimal:
    """P(|T| ≤ t), t ≥ 0. θ = arctan(t/√ν) 일 때
    ν 짝수: sin θ · [1 + (1/2)cos²θ + (1·3)/(2·4)cos⁴θ + … + cos^(ν−2) 항]
    ν 홀수: (2/π) · [θ + sin θ · (cos θ + (2/3)cos³θ + … + cos^(ν−2) 항)], ν = 1 이면 2θ/π."""
    cos2, sin = df / (df + t * t), t / (df + t * t).sqrt()
    if df % 2 == 0:
        term = total = Decimal(1)
        for j in range(1, df // 2):
            term = term * cos2 * (2 * j - 1) / (2 * j)
            total += term
        return sin * total
    term = total = cos2.sqrt()
    for j in range(1, (df - 1) // 2):
        term = term * cos2 * (2 * j) / (2 * j + 1)
        total += term
    return 2 * (_atan(t / Decimal(df).sqrt()) + (sin * total if df > 1 else 0)) / PI


@precise
def t_two_sided_p(t: int | float | Decimal | Fraction, df: int) -> Decimal:
    """자유도 df 인 t 분포의 양측 p 값 = 1 − P(|T| ≤ |t|)."""
    return 1 - _inside(abs(decimal(t)), df)


@cache
@precise
def _t(probability: Fraction, df: int) -> Decimal:
    if not Fraction(1, 2) < probability < 1:
        raise ValueError(f"확률은 1/2 과 1 사이여야 한다: {probability}")
    # 밀도 f(t) = Γ((ν+1)/2) / (√(νπ) Γ(ν/2)) · cos^(ν+1)θ. 감마의 비는 g(1) = 1/√π, g(2) = √π/2, g(ν+2) = g(ν)(ν+1)/ν 로 구한다.
    ratio = 1 / PI.sqrt() if df % 2 else PI.sqrt() / 2
    for k in range(1 if df % 2 else 2, df, 2):
        ratio = ratio * (k + 1) / k
    slope = 2 * ratio / (df * PI).sqrt()  # P(|T| ≤ t) 의 기울기는 2 f(t) 다
    # t 분포의 꼬리가 더 두껍다: 정규 분위수는 근의 왼쪽이고, 누적 분포가 t > 0 에서 오목해 뉴턴법이 단조롭게 다가간다.
    target, t = decimal(2 * probability - 1), _z(probability)
    for _ in range(_STEPS):
        cos2 = df / (df + t * t)
        density = slope * (cos2 ** ((df + 1) // 2) if df % 2 else cos2 ** (df // 2) * cos2.sqrt())
        step = (target - _inside(t, df)) / density
        t += step
        if abs(step) < _CLOSE * max(1, t):
            return t
    raise ArithmeticError("t 분위수가 수렴하지 않았다")


def t_quantile(probability: int | float | Decimal | Fraction, df: int) -> Decimal:
    """t 분포의 분위수 t_{p, df} (p > 1/2)."""
    return _t(numbers.exact(probability), df)
