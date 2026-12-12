"""`evidence.match` 의 수치 대조(부록 L): 주장의 수 표현이 인용구 자리에 같은 글자열로 온전히 있을 때만 일치다.

틀린 수치가 통과하면 결함이다. 표기가 달라 맞는 수치를 못 알아보는 것은 부록 L 에 적은 한계다.
"""
from __future__ import annotations

import random

import pytest
from appendix import section

from haven_marketing import calc
from haven_marketing.calc import evidence
from haven_marketing.contracts import store as contracts


def _match(text: str, claim: str | None, quote: str | None = None) -> dict:
    return calc.run("evidence.match", {"quote": quote or text, "text": text, "claim": claim}, contracts.load())


def _said(expression: str) -> str:
    return f"이 회사가 발표한 지난 분기 핵심 지표는 {expression}이다."


def _claimed(expression: str) -> str:
    return f"핵심 지표는 {expression}이다."


# ---- 검토·검증에서 뚫렸던 사례 (원문, 인용구(None 이면 원문 전체), 주장) ----

BROKEN = [
    # 2라운드
    ("18.5%의 응답자가 배송비를 가장 중요한 요인으로 꼽았다.", "5%의 응답자가 배송비를 가장 중요한 요인으로 꼽았다.", "배송비 선택 비중은 5%다."),
    ("조사 기간 중 전체 누적 유료 가입자 수는 총 3500명이다.", "조사 기간 중 전체 누적 유료 가입자 수는 총 350", "가입자는 350명이다."),
    ("이번 달 국내 온라인 채널의 매출 증감률은 18.5%로 집계되었다.", None, "증감률은−18.5%다."),
    ("올해 수도권 신규 고객의 방문율은 5%로 집계됐다.", None, "방문율은 .5%다."),
    ("국내 러닝화 시장에서 점유율 12.5%를 기록했다", None, "국내 점유율은-12.5%"),
    ("지난해 직원은 10명 늘었고 매장은 그대로였다고 한다", None, "매출은 10 % 늘었다"),
    # 3라운드
    ("신상품의 예상 할인율은 10-20% 범위에 해당한다고 유통사가 밝혔다.", "-20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 -20%다."),
    ("신상품의 예상 할인율은 10-20% 범위에 해당한다고 유통사가 밝혔다.", None, "예상 할인율은 -20%다."),
    ("당해 신제품의 공식 중량은 10kg으로 조사되어 최종 발표됐다.", None, "신제품의 중량은 10g이다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", None, "광고비는 3천억 원이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", None, "광고비는 3천만 달러이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", None, "광고비는 3천만 명이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 2백만 원이었다.", None, "광고비는 2백억 원이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 10만 유로였다.", None, "광고비는 10만 엔이었다."),
    # 4라운드 검토
    ("금년 신상품의 예상 할인율은 10- 20% 범위에 해당한다고 유통사가 밝혔다.", "- 20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 -20%다."),
    ("금년 신상품의 예상 할인율은 10- 20% 범위에 해당한다고 유통사가 밝혔다.", None, "예상 할인율은 -20%다."),
    ("금년 신상품의 예상 할인율은 10 -20% 범위에 해당한다고 유통사가 밝혔다.", "-20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 -20%다."),
    ("금년 신상품의 예상 할인율은 10 -20% 범위에 해당한다고 유통사가 밝혔다.", None, "예상 할인율은 -20%다."),
    ("지난 분기 대비 영업이익률이 10%포인트 상승했다고 회사가 밝혔다.", None, "영업이익률이 10% 상승했다."),
    ("당해 신제품의 공식 중량은 10㎏으로 조사되어 최종 발표됐다.", None, "신제품의 중량은 10㎎이다."),
    ("당해 신제품의 최고 속도는 10km/h로 조사되어 최종 발표됐다.", None, "신제품의 최고 속도는 10km/s다."),
    ("당해 신제품의 보관 온도는 10°C로 조사되어 최종 발표됐다.", None, "신제품의 보관 온도는 10°F다."),
    # 4라운드 검증
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 1억 5천만 원이었다.", None, "광고비는 5천만 원이었다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 1억5천만 원이었다.", None, "광고비는 5천만 원이었다."),
    ("1억 5천만 원의 광고비가 이번 분기 국내 캠페인에 사용되었다.", "5천만 원의 광고비가 이번 분기 국내 캠페인에 사용되었다.", "광고비는 5천만 원이다."),
    ("10만~20만 원의 비용이 이번 달 상품 포장에 사용되었다.", "20만 원의 비용이 이번 달 상품 포장에 사용되었다.", "비용은 20만 원이다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 100€이었다.", None, "광고비는 100₩이었다."),
    # 5라운드 검토: 한글 낱말 끝에 붙은 부호, 수 앞에 두 낱말 넘게 이어진 부호·통화
    ("이번 분기 온라인 채널의 영업이익률은- 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은− 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 12.5%로 집계됐다.", None, "영업이익률은- 12.5%다."),
    ("이 회사의 지난 분기 국내 영업이익은 + USD 100으로 집계됐다.", None, "영업이익은 − USD 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 − USD 100으로 집계됐다.", None, "영업이익은 USD 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 마이너스 USD 100으로 집계됐다.", None, "영업이익은 USD 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 USD - 100으로 집계됐다.", None, "영업이익은 EUR - 100이다."),
    ("이 회사의 지난 분기 국내 영업이익은 USD - 100으로 집계됐다.", None, "영업이익은 - 100이다."),
    # 5라운드 검증: 단위 낱말 뒤에 범위 기호가 오는 범위의 앞값, 부호와 수 사이의 통화 기호
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 ~ 20만 원이었다.", None, "영업이익은 10만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 ~ 20만 원이었다.", "회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원", "영업이익은 10만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 ~ 20만 원이었다.", None, "영업이익은 20만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 마이너스 USD 100이었다.", None, "영업이익은 USD 100이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 − $ 100이었다.", None, "영업이익은 $ 100이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 - ₩ 100이었다.", None, "영업이익은 ₩ 100이었다."),
    # 같은 부류: 단위 뒤에 낱말이 이어지는 표현과 거기서 끝난 표현은 같다고 할 수 없다(어느 쪽이 이어지든)
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 미만이었다.", None, "영업이익은 10만 원이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 이하였다고 한다.", None, "영업이익은 10만 원이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 3천만 원 넘게 늘었다.", None, "영업이익은 3천만 원이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원이었다.", None, "영업이익은 10만 원 미만이었다."),
    ("회사가 공시한 이번 분기 해외 사업의 직원은 모두 100 명 넘게 늘었다.", None, "직원은 100 명이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익률은 12% 포인트 올랐다.", None, "영업이익률은 12%다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원의 절반이었다.", None, "영업이익은 10만 원이다."),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원의 두 배였다.", None, "영업이익은 10만 원이었다."),
    # 6라운드 검토: 한글 낱말에 붙은 괄호 속 부호
    ("이번 분기 온라인 채널의 영업이익률은 마이너스(−) 12.5%로 집계됐다.", None, "영업이익률은 플러스(+) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은(−) 12.5%로 집계됐다.", None, "영업이익률은(+) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 마이너스(−) 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은(−) 12.5%로 집계됐다.", None, "영업이익률은 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 마이너스(−) 12.5%로 집계됐다.", None, "영업이익률은 플러스(−) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 12.5%로 집계됐다.", None, "영업이익률은(−) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은[−] 12.5%로 집계됐다.", None, "영업이익률은[+] 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 감소(▼) 12.5%로 집계됐다.", None, "영업이익률은 증가(▲) 12.5%다."),
    ("이번 분기 온라인 채널의 영업이익률은 적자(-) 12.5%로 집계됐다.", None, "영업이익률은 흑자(-) 12.5%다."),
]


@pytest.mark.parametrize(("text", "quote", "claim"), BROKEN)
def test_a_case_that_once_slipped_through_no_longer_matches(text, quote, claim):
    assert _match(text, claim, quote)["matched"] is False


# ---- 새 변형: 원문의 수 표현 → 틀리게 옮긴 주장 ----

WRONG = [
    # 범위: 붙임·한쪽 띔·양쪽 띔·물결
    ("10-20%", "20%"), ("10-20%", "10%"), ("10- 20%", "20%"), ("10 -20%", "10"), ("10 - 20%", "20%"), ("10 - 20%", "- 20%"),
    ("10 - 20%", "-20%"), ("10~20%", "20%"), ("10 ~ 20%", "10%"), ("10∼20%", "~20%"), ("25-34세", "34세"), ("25–34세", "25세"),
    ("10만~20만 원", "10만 원"), ("10 ~ 20만 원", "20만 원"), ("10만 원 ~ 20만 원", "10만 원"), ("10만 원 ~ 20만 원", "20만 원"),
    ("10만 원 - 20만 원", "10만 원"), ("10 만 원 ~ 20 만 원", "10 만 원"), ("100 US dollars - 200 US dollars", "100 US dollars"),
    ("10만 원 내지 20만 원", "10만 원"), ("10만 원 내지 20만 원", "20만 원"), ("10 % ~ 20 %", "10 %"), ("10% ~ 20%", "10%"),
    ("3천만 미국 달러 ~ 5천만 미국 달러", "3천만 미국 달러"), ("10 billion US dollars - 20 billion US dollars", "10 billion US dollars"),
    # 부호
    ("18.5%", "-18.5%"), ("18.5%", "−18.5%"), ("-18.5%", "18.5%"), ("−18.5%", "+18.5%"), ("(18.5%)", "18.5%"), ("(−18.5%)", "18.5%"),
    ("▼ 12%", "12%"), ("- 12%", "12%"), ("+5%", "-5%"), ("마이너스 10%", "10%"), ("영하 5도", "5도"), ("10%", "마이너스 10%"),
    ("- USD 100", "USD 100"), ("- USD 100", "+ USD 100"), ("마이너스 USD 100", "USD 100"), ("USD - 100", "EUR - 100"), ("USD - 100", "- 100"),
    ("US $ - 100", "$ - 100"), ("-, 12.5%", "12.5%"), ("마이너스, 12.5%", "12.5%"), ("(-) 12.5%", "12.5%"), ("마이너스 약 12%", "약 12%"), ("- 약 12%", "약 12%"), ("-약 12%", "12%"), ("3천만 원 - 5천만 원", "5천만 원"),
    # 단위
    ("10%포인트", "10%"), ("10%p", "10%"), ("10%", "10%p"), ("10bp", "10%"), ("10 %p", "10 %"), ("10퍼센트 포인트", "10퍼센트"),
    ("10 퍼센트 포인트", "10 퍼센트"), ("10㎏", "10㎎"), ("10kg", "10g"), ("10 kg", "10 g"), ("10kg", "10mg"), ("10km/h", "10km/s"),
    ("10km/h", "10km"), ("10°C", "10°F"), ("10℃", "10℉"), ("10MW", "10mW"), ("10Mbps", "10mbps"), ("100원", "100달러"),
    ("100 달러", "100 엔"), ("100 유로", "100 유"), ("$100", "€100"), ("USD 100", "EUR 100"), ("US$ 100", "HK$ 100"),
    ("100€", "100₩"), ("5명", "5건"), ("5 명", "5 개"), ("3배", "3회"), ("3 배", "3 회"),
    # 천·만·억·조와 그 조합
    ("3천만 원", "3천억 원"), ("3천만 원", "3천 원"), ("3천만 원", "3만 원"), ("3천만 원", "3천만"), ("3천만원", "3천만"),
    ("2백만 원", "2백억 원"), ("1억 5천만 원", "5천만 원"), ("1억 5천만 원", "1억 원"), ("1억5천만 원", "5천만 원"),
    ("2조 3천억 원", "3천억 원"), ("1 억 5 천만 원", "5 천만 원"), ("1 억 5 천만 원", "1 억 원"), ("10 만 원", "10 만 달러"), ("10 만 원", "10 원"), ("10 만 원", "10"), ("3 천 만 원", "3 천 만 달러"),
    ("3 천만 원", "3 천억 원"), ("10 million dollars", "10 million euros"), ("10 million dollars", "10 dollars"),
    ("10 billion US dollars 규모", "10 billion US cents 규모"), ("3천만 미국 달러 규모", "3천만 미국 센트 규모"),
    ("10만 평방 미터 규모", "10만 평방 킬로미터 규모"), ("3천만 원 규모", "3천만 원 미만"),
    ("$10 million", "$10 billion"), ("$10 million", "$10"),
    # 소수와 자릿수 구분
    ("5%", ".5%"), ("0.5%", "5%"), ("0.5%", "0.55%"), ("1,234.5", "234.5"), ("1,234.5", "1,234"), ("1.234,5", "1.234"),
    ("1.234,5", "234,5"), ("1.234,567", "1.234567"), ("1,200,000켤레", "1,200켤레"), ("1,200,000켤레", "200,000켤레"),
    ("3500명", "350명"), ("3500명", "500명"), ("1 000명", "000명"), ("10, 000명", "000명"), ("10, 000명", "10"), ("1. 5%", "5%"), ("3: 1", "1"),
    # 연도·날짜
    ("2024-12-25", "2024-12"), ("2024-12", "12"), ("2024년 12월", "2025년 12월"), ("2023년 5월 3일", "3일"), ("12월 25일", "25일"),
    # 순위·버전·분수
    ("1위", "11위"), ("11위", "1위"), ("1위", "1"), ("v2.1.3", "v2.1"), ("2.1.3", "2.1"), ("iOS 17.4", "iOS 17"), ("버전 2.10", "버전 2.1"),
    ("3분의 1", "1"), ("3분의 1", "3분"), ("3 분의 1", "3 분"), ("3 분의 1", "1"), ("1/3", "1"), ("10명 3개", "3개"),
    # 숫자로 끝난 수와 다음 수 사이에 낱말 하나가 낀 것: 범위·비율일 수 있다
    ("10 to 20%", "20%"), ("10 내지 20%", "20%"), ("5 대 1", "5"), ("5 대 1", "1"),
]


def test_there_are_enough_new_variants():
    assert len(WRONG) >= 30 and len(set(WRONG)) == len(WRONG)


@pytest.mark.parametrize(("said", "claimed"), WRONG)
def test_a_number_copied_wrongly_never_matches(said, claimed):
    text = _said(said)
    assert _match(text, _claimed(said))["matched"] is True, "원문 그대로 옮긴 주장은 일치해야 이 사례가 뜻이 있다"
    wrong = _match(text, _claimed(claimed))
    assert wrong["matched"] is False and wrong["quote_found"] is True
    assert wrong["numbers_missing"] or wrong["numbers_unclear"]


# ---- 성질: 원문의 수 표현 하나를 아무렇게나 바꾼 주장은 절대 일치하지 않는다 ----

SEEDS = ["12.5%", "-18.5%", "3천만 원", "1억 5천만 원", "10-20%", "10 ~ 20%", "25-34세", "1,200,000켤레", "10km/h", "10㎏", "10°C",
         "$1,234.5", "USD 100", "10 million dollars", "0.5%p", "2024-12-25", "3분의 1", "10 만 원", "11위", "v2.1.3", "100€", "5 명"]
UNIT_LETTERS = "%‰pgkmKMsh원명건개만억천조엔$€₩°CF㎏㎎/"


def _mutate(expression: str, rng: random.Random) -> str:
    digits = [n for n, ch in enumerate(expression) if ch.isdigit()]
    letters = [n for n, ch in enumerate(expression) if not ch.isdigit() and not ch.isspace()]
    cased = [n for n, ch in enumerate(expression) if ch.swapcase() != ch]
    ways = ["add_digit", "drop_digit", "add_sign"]
    ways += ["swap_unit"] if letters else []
    ways += ["swap_case"] if cased else []
    ways += ["drop_front", "drop_back"] if " " in expression else []
    ways += ["drop_side"] if any(mark in expression[1:] for mark in "-~") else []
    way = rng.choice(ways)
    if way == "add_digit":
        at = rng.choice(digits) + rng.randint(0, 1)
        return expression[:at] + rng.choice("0123456789") + expression[at:]
    if way == "drop_digit":
        at = rng.choice(digits)
        return expression[:at] + expression[at + 1:]
    if way == "add_sign":
        at = digits[0]
        return expression[:at] + rng.choice("-−+") + expression[at:]
    if way == "swap_unit":
        at = rng.choice(letters)
        return expression[:at] + rng.choice([ch for ch in UNIT_LETTERS if ch != expression[at]]) + expression[at + 1:]
    if way == "swap_case":
        at = rng.choice(cased)
        return expression[:at] + expression[at].swapcase() + expression[at + 1:]
    if way == "drop_front":
        return expression.split(" ", 1)[1]
    if way == "drop_back":
        return expression.rsplit(" ", 1)[0]
    at = max(expression.rfind(mark, 1) for mark in "-~")
    return rng.choice([expression[:at], expression[at + 1:], expression[at:]]).strip()


def test_a_mutated_number_expression_never_matches():
    rng = random.Random(20261213)
    tried = 0
    while tried < 600:
        said = rng.choice(SEEDS)
        changed = _mutate(said, rng)
        if changed == said or not any(ch.isdigit() for ch in changed):
            continue  # 달라지지 않았거나 수가 사라진 변형은 이 성질의 대상이 아니다
        tried += 1
        result = _match(_said(said), _claimed(changed))
        assert result["matched"] is False, f"{said!r} 을 {changed!r} 로 바꾼 주장이 일치했다"
    for said in SEEDS:
        assert _match(_said(said), _claimed(said))["matched"] is True, said


# ---- 정상 사례는 여전히 통과한다 ----

SHARE = "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다. 연간 판매량은 1,200,000켤레로 “전년보다 8% 늘었다”고 밝혔다."


@pytest.mark.parametrize(("text", "claim"), [
    # 같은 표현에 조사·어미만 다르다
    (SHARE, "Acme 의 점유율은 12.5% 다"),
    (SHARE, "점유율은 12.5%이다"),
    (SHARE, "점유율은 12.5%였다"),
    (SHARE, "점유율 12.5%를 기록했다"),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", "광고비는 3천만 원이다."),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", "광고비는 3천만원입니다"),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만원으로 집계됐다.", "광고비는 3천만 원"),
    ("당해 신제품의 공식 중량은 10kg으로 조사되어 최종 발표됐다. 원가 변동률은 -20%였다.", "중량은 10kg이고 원가 변동률은 -20%다."),
    ("주요 구매층은 25세에서 34세 사이의 직장인이며 구매의 60%가 모바일 앱에서 일어난다.", "구매의 60% 가 모바일 앱에서 일어난다"),
    ("올해 수도권 신규 고객의 방문율은 18.5 %로 집계됐다고 한다.", "방문율은 18.5%다"),
    ("올해 수도권 신규 고객의 방문율은 한 해 사이 12.5 %p 올랐다.", "방문율은 12.5%p 올랐다"),
    ("영업이익은 −3,500억 원으로 집계됐다고 회사가 밝혔다", "영업이익은 -3500억 원이다"),
    ("당해 신제품의 공식 중량은 10kg으로 조사됐다고 회사가 최종 발표했다.", "신제품의 중량은 10kg이다."),
    ("지난 분기 이 회사의 영업이익률은 마이너스 10%로 집계됐다고 한다.", "영업이익률은 마이너스 10%다"),
    ("이번 분기 온라인 채널의 영업이익률은- 12.5%로 집계됐다.", "영업이익률은 - 12.5%다"),
    ("이 회사의 지난 분기 국내 영업이익은 − USD 100으로 집계됐다.", "영업이익은 - USD 100이다"),
    ("이 회사의 지난 분기 매출(연결 기준) 3천만 원은 역대 최고라고 밝혔다.", "매출은 3천만 원이다"),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 ~ 20만 원이었다.", "영업이익은 10만 원 ~ 20만 원이었다"),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 10만 원 미만이었다.", "영업이익은 10만 원 미만이다"),
    ("회사가 공시한 이번 분기 해외 사업의 영업이익은 3천만 원 넘게 늘었다.", "영업이익은 3천만 원 넘게 늘었다"),
    ("회사가 공시한 이번 분기 해외 사업은 모두 3천만 원의 매출을 올렸다.", "해외 사업은 3천만 원의 매출을 냈다"),
    ("회사가 공시한 이번 분기 해외 사업의 비중은 전체의 3분의 1이었다.", "해외 사업은 전체의 3분의 1이다"),
    ("이번 분기 온라인 채널의 영업이익률은 마이너스(−) 12.5%로 집계됐다.", "영업이익률은 마이너스(−) 12.5%다"),
    ("이번 분기 온라인 채널의 영업이익률은(−) 12.5%로 집계됐다.", "영업이익률은 (-) 12.5%다"),
    # 인용구에 수가 여럿이고 주장은 그중 하나를 쓴다
    (SHARE, "연간 판매량은 1,200,000켤레다"),
    (SHARE, "연간 판매량은 1200000켤레로 집계됐다"),
    (SHARE, "2025년 국내 러닝화 시장의 일이다"),
    # 수가 없는 주장
    (SHARE, "Acme 는 국내 러닝화 시장에서 점유율을 기록했다"),
    # 표기만 통일되는 것: 유니코드 마이너스, 전각 숫자
    ("이번 분기 영업이익률은 −3.5%로 적자로 돌아섰다고 밝혔다.", "영업이익률은 -3.5%다"),
    ("이번 분기에 새로 가입한 유료 회원은 모두 １０명이라고 한다.", "유료 회원은 10명이다"),
    # 범위·복합 수·앞에 붙는 부호는 통째로 옮기면 일치한다
    ("신상품의 예상 할인율은 10-20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 10-20% 범위다"),
    ("신상품의 예상 할인율은 10 - 20%로 정해졌다고 유통사가 밝혔다.", "예상 할인율은 10 - 20%다"),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 1억 5천만 원이었다.", "광고비는 1억 5천만 원이다"),
    ("이 회사가 지난 분기에 쓴 해외 광고비는 모두 USD 100으로 집계됐다.", "해외 광고비는 USD 100이다"),
    ("지난 분기 검색 광고의 성과는 ROAS 300%로 집계됐다고 한다.", "검색 광고의 ROAS는 300%다"),
])
def test_the_same_expression_still_matches(text, claim):
    result = _match(text, claim)
    assert result["matched"] is True, result["violations"]
    assert result["numbers_missing"] == [] and result["numbers_unclear"] == []


# ---- 한계(부록 L): 표기가 다르면 맞는 수치도 미확인으로 남는다 ----

@pytest.mark.parametrize(("text", "claim"), [
    ("주요 구매층은 25세에서 34세 사이의 직장인이며 구매의 60%가 모바일 앱에서 일어난다.", "주 구매층은 25~34세 직장인이다"),
    ("이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다.", "광고비는 3000만 원이다"),
    ("2024-12 기준 가입자는 1,200명으로 집계됐다고 한다", "2024년 12월 가입자는 1200명이다"),
    ("가격대는 10-20만 원 사이에 몰려 있다고 조사는 적었다", "가격은 10만 원에서 20만 원 사이다"),
    ("신상품의 예상 할인율은 10-20% 범위에 해당한다고 유통사가 밝혔다.", "예상 할인율은 10%에서 20%다."),
    ("지난해 직원은 10명 늘었고 매장은 그대로였다고 한다", "직원은 10명이다"),  # 수 다음 낱말(늘었고)이 단위인지 가릴 수 없다
    ("The brand's market share reached 12.5% in the last quarter.", "점유율은 12.5%다"),
])
def test_a_right_number_written_differently_stays_unconfirmed(text, claim):
    assert _match(text, claim)["matched"] is False


# ---- 세 가지 판정 ----

def test_a_part_of_a_bound_expression_is_undecidable_and_a_number_that_is_nowhere_is_a_mismatch():
    text = "이 회사의 지난 분기 국내 광고비 지출액은 총 1억 5천만 원이었다."
    part = _match(text, "광고비는 5천만 원이었다.")
    assert (part["numbers_missing"], part["numbers_unclear"]) == ([], ["5천만 원이었다"])
    assert [item["kind"] for item in part["violations"]] == ["number_unclear"]
    assert "5천만 원이었다 (인용구의 수 표현: 1억 5천만 원이었다)" in part["violations"][0]["message"]  # 무엇이 무엇과 달랐는지
    absent = _match(text, "광고비는 7천만 원이었다.")
    assert (absent["numbers_missing"], absent["numbers_unclear"]) == (["7천만 원이었다"], [])
    assert [item["kind"] for item in absent["violations"]] == ["number_not_in_quote"]


def test_a_quote_that_cuts_an_expression_is_not_found_and_one_that_leaves_the_unit_outside_cannot_carry_the_number():
    text = "이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다."
    assert _match(text, None, text[:text.index("만 원")])["quote_found"] is False  # 3천 에서 끊었다
    assert _match(text, None, text[text.index("천만"):])["quote_found"] is False  # 수 낱말의 가운데에서 시작했다
    head = text[:text.index(" 원")]  # 3천만 까지: 다음 낱말 '원' 이 인용구 밖이다
    cut = _match(text, "광고비는 3천만이다", head)
    assert cut["quote_found"] is True and cut["numbers_unclear"] == ["3천만이다"] and cut["matched"] is False
    assert _match(text, "광고비는 3천만 원", text[:text.index("이었다")])["matched"] is True  # 조사 앞에서 끊은 것은 온전하다


def test_only_one_of_several_quote_occurrences_needs_whole_numbers():
    quote = "5%의 응답자가 배송비를 가장 중요한 요인으로 꼽았다."
    assert _match("18." + quote + " " + quote, "5%의 응답자가 배송비를 꼽았다", quote)["matched"] is True
    assert _match("18." + quote + " 1" + quote, "5%의 응답자가 배송비를 꼽았다", quote)["quote_found"] is False


def test_units_that_differ_only_in_case_are_different_even_though_the_quote_is_found_ignoring_case():
    text = "신규 발전 설비의 정격 출력은 10MW 로 확정됐다고 회사가 밝혔다."
    assert _match(text, "정격 출력은 10MW 다", text.lower())["matched"] is True  # 수는 스냅샷 글의 글자로 견준다
    assert _match(text, "정격 출력은 10mW 다", text.lower())["matched"] is False


def test_the_particle_list_is_the_one_in_the_appendix():
    documented = section("## L. 계산기 카탈로그")
    line = next(line for line in documented.splitlines() if "조사·어미 목록" in line)
    listed = line.split("조사·어미 목록", 1)[1].split(".", 1)[0]
    assert [item.strip(" `:") for item in listed.split(",")] == list(evidence.PARTICLES)
    assert not {"만", "억", "천", "백", "도", "만큼", "포인트"} & set(evidence.PARTICLES)
    assert "부호 낱말 " + "·".join(f"`{word}`" for word in evidence.SIGN_WORDS) in documented
    assert "범위 낱말 " + "·".join(f"`{word}`" for word in evidence.RANGE_WORDS) in documented


def test_the_rest_calculator_gives_the_same_verdict(api):
    text = "이 회사의 지난 분기 국내 광고비 지출액은 총 3천만 원이었다."

    def run(claim):
        return api.post("/calc/evidence.match", {"input": {"text": text, "quote": text, "claim": claim}})["output"]

    assert run("광고비는 3천만 원이었다.")["matched"] is True
    wrong = run("광고비는 3천억 원이었다.")
    assert wrong["matched"] is False and wrong["numbers_missing"] == ["3천억 원이었다"]
