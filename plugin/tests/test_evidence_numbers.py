"""부록 L. 숫자가 든 주장은 인용한 자리의 원문 문장을 그대로 옮겨야 한다."""
from __future__ import annotations

import random
import unicodedata

import pytest

from haven_marketing import calc
from haven_marketing.contracts import store as contracts

FIRST = "회사가 이번 분기에 공개한 국내 영업이익은 마이너스 100만 원이다."
SECOND = "같은 기간 해외 사업의 영업이익률은 12.5%로 집계됐다."
THIRD = "내년 전망치는 연말에 다시 공개하겠다고 밝혔다."
REPORT = f"{FIRST} {SECOND} {THIRD}"


def _match(text: str, claim: str | None, quote: str | None = None) -> dict:
    return calc.run("evidence.match", {"quote": quote if quote is not None else text, "text": text, "claim": claim}, contracts.load())


@pytest.mark.parametrize("claim", [FIRST, SECOND, f"{FIRST} {SECOND}", f"{SECOND} {THIRD}", REPORT])
def test_one_or_more_consecutive_sentences_match(claim):
    result = _match(REPORT, claim)
    assert result["matched"] and result["numeric_sentence_matched"] is True


def test_only_nfc_and_whitespace_are_normalised_for_numeric_sentences():
    source = FIRST.replace("마이너스 ", "마이너스\n\t")
    claim = unicodedata.normalize("NFD", SECOND)
    assert _match(f"{source}\n{SECOND}", f" {FIRST}  {claim}\t", REPORT.removesuffix(" " + THIRD))["matched"]


@pytest.mark.parametrize(("original", "change"), [
    ("１", "1"), ("①", "1"), ("Ⅳ", "IV"), ("²", "2"), ("−", "-"), ("–", "-"), ("~", "〜"),
    ("1,200", "1200"), ("MW", "mW"), ("㎏", "kg"), ("“", '"'), ("10 %", "10%"),
])
def test_quote_normalisation_cannot_change_a_numeric_fact(original, change):
    text = f"회사의 2분기 내부 보고서에 적힌 표기는 {original}이다."
    changed = text.replace(original, change)
    assert changed != text
    assert not _match(text, changed, changed)["matched"]
    assert not _match(text, text, changed)["matched"]


@pytest.mark.parametrize("digit", ["１", "①", "Ⅳ", "²", "½", "٣", "𝟙"])
def test_a_single_unicode_number_triggers_the_whole_sentence_rule(digit):
    source = f"지난 분기 보고서의 첫째 표에 적힌 항목은 {digit}번이다."
    assert _match(source, source)["matched"]
    assert not _match(source, f"항목은 {digit}번이다.")["matched"]


@pytest.mark.parametrize("claim", [None, "매출이 절반이다", "판매량은 두 배다", "구매층이 다양하다"])
def test_without_numbers_only_the_quote_is_checked(claim):
    result = _match(REPORT, claim, FIRST)
    assert result["matched"] and result["numeric_sentence_matched"] is None
    assert not _match(REPORT, claim, "어디에도 없는 긴 문장이 이 인용구에 포함돼 있다.")["matched"]


@pytest.mark.parametrize(("source", "fragment"), [
    (FIRST, "100만 원이다."),
    ("국내 사업 실적\n" + FIRST, FIRST),
    (FIRST, FIRST[:-1]),
    (FIRST[:-1], FIRST[:-1]),  # 수집 중 잘린 글 끝
    (FIRST + "라고 쓴 것은 오류다.", FIRST),
    (FIRST.replace("스 ", "스\n"), "100만 원이다."),
    ("국내사업 실적 보고서의 영업이익은 10만 원에서 20만 원이다.", "20만 원이다."),
    ("국내사업 실적 보고서의 영업이익은 10만 원이 아니었다.", "10만 원이 아니었다."),
    ("국내사업 실적 보고서의 영업이익은 10만 원이 아니었다.", "국내사업 실적 보고서의 영업이익은 10만 원"),
    ("지난 분기\t수익\n국내\t10만 원\n해외\t20만 원이다.", "해외 20만 원이다."),
    ("지난 분기 영업이익 집계 결과\n• 국내 10만 원\n• 해외 20만 원이다.", "• 해외 20만 원이다."),
    ("1. 2024년 국내 사업의 연간 영업이익은 20만 원이다.", "2024년 국내 사업의 연간 영업이익은 20만 원이다."),
    ("가격표 No. 5 상품을 구매한 고객은 모두 100명이다.", "5 상품을 구매한 고객은 모두 100명이다."),
    ("매출 순위 표의 구분은 U.S. 10만 원이다.", "10만 원이다."),
    ("국내 매출 보고서의 첫 행 12. 5%는 잘못됐다.", "5%는 잘못됐다."),
    (SECOND, "5%로 집계됐다."),
    (REPORT, f"{FIRST} {THIRD}"),
])
def test_a_fragment_or_splice_cannot_become_a_fact(source, fragment):
    result = _match(source, fragment)
    assert result["quote_found"] and result["quote_long_enough"]
    assert not result["matched"] and result["numeric_sentence_matched"] is False


def test_quote_and_sentence_must_match_at_the_same_location():
    source = f"반례로 {FIRST} {SECOND} {FIRST} {THIRD}"
    assert not _match(source, FIRST, SECOND)["matched"]
    assert not _match(source, FIRST, f"{FIRST} {SECOND}")["matched"]
    assert _match(source, FIRST, FIRST)["matched"]  # 두 번째 자리에서만 경계가 맞는다
    assert _match(source, FIRST, f"{FIRST} {THIRD}")["matched"]


def test_changed_or_cut_numeric_claims_never_match():
    rng = random.Random(1805)
    rules = contracts.load()
    for _ in range(200):
        amount = rng.randrange(100, 100000)
        text = f"회사가 공시한 이번 분기 국내 영업이익은 마이너스 {amount}만 원이다."
        index = rng.randrange(len(text))
        replacement = rng.choice("가나다0123456789+−".replace(text[index], ""))
        changed = text[:index] + replacement + text[index + 1:]
        suffix = text[rng.randint(1, text.index(str(amount))):]
        prefix = text[:rng.randint(text.index(str(amount)) + 1, len(text) - 1)]
        payload = {"text": text, "quote": text}
        assert calc.run("evidence.match", {**payload, "claim": text}, rules)["matched"]
        for claim in (changed, suffix, prefix):
            assert claim != text and any(char.isdigit() for char in claim)
            assert not calc.run("evidence.match", {**payload, "claim": claim}, rules)["matched"], (text, claim)


def test_rest_reports_one_sentence_verdict_instead_of_guessed_number_lists(api):
    def run(claim):
        return api.post("/calc/evidence.match", {"input": {"text": REPORT, "quote": FIRST, "claim": claim}})["output"]

    assert run(FIRST) == {"matched": True, "quote_found": True, "quote_long_enough": True,
                          "numeric_sentence_matched": True, "violations": []}
    wrong = run("영업이익은 100만 원이다.")
    assert not wrong["matched"] and wrong["numeric_sentence_matched"] is False
    (problem,) = wrong["violations"]
    assert (problem["field"], problem["kind"]) == ("/claim", "numeric_sentence_mismatch")
    assert "원문 문장" in problem["message"] and "추론" in problem["message"]


def test_trust_ratios_round_the_way_the_calculators_do():
    """신뢰 지표의 비율도 계산기의 수 규칙을 따른다(부록 L): 분수로 나누고 0 에서 먼 쪽으로 반올림한다. 배정밀도 나눗셈이 아니다."""
    from haven_marketing.evidence import claims

    assert claims.ratio(1, 32) == {"count": 1, "total": 32, "rate": 0.0313}  # 0.03125: 배정밀도 반올림은 0.0312 를 낸다
    assert claims.ratio(2, 3)["rate"] == 0.6667 and claims.ratio(0, 0)["rate"] is None
