"""부록 L. 인용구를 확인하고, 숫자가 든 주장은 인용한 자리의 원문 문장 전체와 대조한다."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

from ..contracts.store import ContractSet
from . import VIOLATIONS, Calculator

_DOUBLE_QUOTES = "“”„‟«»「」『』〝〞＂"
_SINGLE_QUOTES = "‘’‚‛‹›＇`´"
_QUOTES = str.maketrans({**{mark: '"' for mark in _DOUBLE_QUOTES}, **{mark: "'" for mark in _SINGLE_QUOTES}})
# 뜻이 같은 글자만 통일한다: 대시·마이너스, 물결, 전각 숫자. `㎏` 를 `kg` 로 푸는 식의 변환은 하지 않는다.
_SIGNS = str.maketrans({**{mark: "-" for mark in "‐‑‒–—―−﹣－"}, **{mark: "~" for mark in "∼〜～"},
                        **{chr(0xFF10 + digit): str(digit) for digit in range(10)}})
_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,])")  # `1.234,567` 같은 소수점 쉼표는 건드리지 않는다
# innerText는 문장 중간에서 줄을 바꾸거나 잘릴 수 있다. 공백이나 글 끝만으로는 문장이 끝나지 않는다.
_SENTENCE_END = re.compile(r"[가-힣]다\.(?= |$)")


def _plain(text: str, steps: list[str]) -> str:
    """기존 인용구 검색과 최소 길이 검사에만 쓰는 정규화다."""
    if "nfc" in steps:
        text = unicodedata.normalize("NFC", text)
    if "unify_quotes" in steps:
        text = text.translate(_QUOTES)
    text = text.translate(_SIGNS)
    if "strip_thousands_separators" in steps:
        text = _THOUSANDS.sub(lambda number: number[0].replace(",", ""), text)
    if "collapse_whitespace" in steps:
        text = " ".join(text.split())
    return text


def _fold(text: str, steps: list[str]) -> str:
    """인용구 검색에서 대소문자를 무시하더라도 글자 수는 유지한다."""
    if "ignore_case" not in steps:
        return text
    return "".join(folded if len(folded := letter.casefold()) == 1 else letter for letter in text)


def _has_number(text: str) -> bool:
    return any(unicodedata.category(char).startswith("N") for char in text)


def _quote_spans(text: str, quote: str) -> Iterator[tuple[int, int]]:
    """숫자가 든 낱말 한가운데서 인용을 시작하거나 끝낼 수 없다."""
    start = text.find(quote) if quote else -1
    if start < 0:
        return
    cuts = set()
    for word in re.finditer(r"\S+", text):
        if _has_number(word[0]):
            end = word.start() + len(word[0].rstrip(".,;:!?…"))
            cuts.update(range(word.start() + 1, end))
    while start >= 0:
        end = start + len(quote)
        if start not in cuts and end not in cuts:
            yield start, end
        start = text.find(quote, start + 1)


def literal_text(text: str) -> str:
    """원문 대조와 내보내기에서 같은 글로 보는 범위(부록 L)."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def _quoted_sentence(text: str, quote: str, claim: str) -> bool:
    """문장 경계는 인용구 밖까지 보이는 스냅샷에서만 정한다."""
    text, quote, claim = literal_text(text), literal_text(quote), literal_text(claim)
    if claim not in quote:
        return False
    ends = {match.end() for match in _SENTENCE_END.finditer(text)}
    # 인용구가 겹쳐서 반복돼도 같은 주장 자리를 다시 검사하지 않는다.
    start = text.find(claim)
    for left, right in _quote_spans(text, quote):
        while start >= 0 and start + len(claim) <= right:
            if start >= left and (start == 0 or start - 1 in ends) and start + len(claim) in ends:
                return True
            start = text.find(claim, start + 1)
        if start < 0:
            break
    return False


def _violation(kind: str, message: str, value: object = None, *, field: str = "/quote") -> dict:
    return {"field": field, "value": value, "kind": kind, "message": message, "allowed": [], "contract": "evidence_rules",
            "vocab": None}


def match(payload: dict, contracts: ContractSet) -> dict:
    rule = contracts.get("evidence_rules")["match"]
    steps = rule["normalize"]
    quote, text = _plain(payload["quote"], steps), _plain(payload["text"], steps)
    violations = []
    minimum = rule["min_quote_chars"]
    long_enough = len(quote) >= minimum
    if not long_enough:
        violations.append(_violation("quote_too_short", f"인용구는 {minimum}자 이상이어야 한다 (지금 {len(quote)}자)", len(quote)))
    found = any(_quote_spans(_fold(text, steps), _fold(quote, steps)))
    if not found:
        violations.append(_violation("quote_not_found", "인용구가 스냅샷의 글에 그대로 있지 않다. 숫자가 든 낱말을 자른 인용도 인정하지 않는다"))

    claim = payload.get("claim") or ""
    sentence = None
    if _has_number(claim):
        sentence = found and _quoted_sentence(payload["text"], payload["quote"], claim)
        if not sentence:
            violations.append(_violation(
                "numeric_sentence_mismatch", "숫자가 든 사실은 인용구 안의 원문 문장을 마침표까지 그대로 옮겨야 한다. "
                "바꿔 쓰거나 합친 내용은 미확인으로 내린다. 해석은 추론에 쓴다.", field="/claim"))
    return {"matched": not violations, "quote_found": found, "quote_long_enough": long_enough,
            "numeric_sentence_matched": sentence, "violations": violations}


CALCULATORS = (
    Calculator(
        id="evidence.match", version="3.0.0", title="인용구·수치 문장 대조",
        input_schema={"type": "object", "required": ["quote", "text"], "additionalProperties": False, "properties": {
            "quote": {"type": "string", "description": "사실에 붙인 원문 인용구"},
            "text": {"type": "string", "description": "증거 스냅샷의 글(text.txt)"},
            "claim": {"type": ["string", "null"], "description": "사실 문장. 숫자가 있으면 인용구 안의 원문 문장을 그대로 옮긴다"}}},
        output_schema={"type": "object", "required": ["matched", "quote_found", "quote_long_enough", "numeric_sentence_matched",
                                                     "violations"],
                       "properties": {"matched": {"type": "boolean"}, "quote_found": {"type": "boolean"},
                                      "quote_long_enough": {"type": "boolean"},
                                      "numeric_sentence_matched": {"type": ["boolean", "null"], "description": "수치 문장 일치 여부. 숫자가 없으면 null"},
                                      "violations": VIOLATIONS}},
        fn=match,
    ),
)
