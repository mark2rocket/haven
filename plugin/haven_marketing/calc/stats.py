"""분포 함수(부록 L "통계 정의"). 표준 라이브러리만 쓴다(구현 플랜 §2): 정규 분포는 `statistics.NormalDist`,
스튜던트 t 분포는 정칙 불완전 베타 함수의 연분수 전개로 구한다."""
from __future__ import annotations

import math
from statistics import NormalDist

_NORMAL = NormalDist()
_EPSILON = 1e-15
_TINY = 1e-300


def z_quantile(probability: float) -> float:
    """표준 정규 분포의 분위수 z_p."""
    return _NORMAL.inv_cdf(probability)


def normal_two_sided_p(z: float) -> float:
    """양측 p 값 = 2(1 − Φ(|z|))."""
    return math.erfc(abs(z) / math.sqrt(2))


def _beta_fraction(a: float, b: float, x: float) -> float:
    """불완전 베타 함수의 연분수(수정 Lentz 방법)."""
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > _TINY else _TINY)
    result = d
    for m in range(1, 500):
        for numerator in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
                          -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) > _TINY else _TINY)
            c = 1.0 + numerator / c
            c = c if abs(c) > _TINY else _TINY
            step = d * c
            result *= step
        if abs(step - 1.0) < _EPSILON:
            return result
    raise ArithmeticError("불완전 베타 함수가 수렴하지 않았다")


def _regularized_beta(a: float, b: float, x: float) -> float:
    """정칙 불완전 베타 함수 I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_fraction(a, b, x) / a
    return 1.0 - front * _beta_fraction(b, a, 1.0 - x) / b


def t_two_sided_p(t: float, df: int) -> float:
    """자유도 df 인 t 분포의 양측 p 값 = I_{df/(df+t²)}(df/2, 1/2)."""
    return _regularized_beta(df / 2.0, 0.5, df / (df + t * t))


def t_quantile(probability: float, df: int) -> float:
    """t 분포의 분위수 t_{p, df} (p > 0.5). 양측 p 값이 2(1−p) 가 되는 t 를 이분법으로 찾는다."""
    target = 2.0 * (1.0 - probability)
    low, high = 0.0, 1.0
    while t_two_sided_p(high, df) > target:
        high *= 2.0
    for _ in range(200):
        middle = (low + high) / 2.0
        if t_two_sided_p(middle, df) > target:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0
