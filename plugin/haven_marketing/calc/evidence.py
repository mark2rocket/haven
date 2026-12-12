"""`evidence.match` (부록 L): 인용구와 수치가 스냅샷 글에 실제로 있는지 대조한다(L2 판정).

원문이 주장을 논리적으로 뒷받침하는지는 보지 않는다. 보는 것은 셋이다:
인용구가 충분히 긴가, 정규화한 스냅샷 글에 그대로 있는가, 주장의 수치가 인용구 안에 있는가.
수치는 값·부호·단위를 함께 비교한다. 범위의 첫 수에는 뒤쪽 단위를 적용한다.
정규화 규칙과 최소 길이는 `evidence_rules` 계약의 `match` 가 정한다.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

from ..contracts.store import ContractSet
from . import VIOLATIONS, Calculator

_DOUBLE_QUOTES = "“”„‟«»「」『』〝〞＂"
_SINGLE_QUOTES = "‘’‚‛‹›＇`´"
_QUOTES = str.maketrans({**{mark: '"' for mark in _DOUBLE_QUOTES}, **{mark: "'" for mark in _SINGLE_QUOTES}})
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_CURRENCY = r"(?:[$€£¥₩₹₽₫฿₱₺₴]|(?<![a-z])(?:usd|eur|krw|jpy|gbp|cny|aud|cad|hkd|inr))"
_NUMBER = re.compile(
    r"(?P<date>(?P<year>\d{4})-(?P<month>\d{2})(?:-(?P<day>\d{2}))?(?!\d))|"
    rf"(?P<prefix>(?:(?:{_CURRENCY}\s*[-−+]?|[-−+]\s*(?:{_CURRENCY})?)\s*)?)"
    r"(?P<digits>\d+(?:\.\d+)?|\.\d+)"
    r"(?:\s*(?P<unit>%\s*p|%|(?:[십백천만억조경]\s*)*[^\W\d_]+))?",
    re.IGNORECASE,
)
_RANGE = re.compile(r"(?:-| - | *[~–] *)")
# 단어 전체가 분석될 때만 조사·어미를 분리한다. 모르는 단위는 원형대로 비교한다.
_INFLECTED = re.compile(
    r"(?P<stem>[십백천만억조경]*(?:퍼센트포인트|퍼센트|달러|유로|위안|루피아|루피|페소|파운드|엔|원"
    r"|개월|켤레|시간|[명건개세년월일회배곳대분초점병주]|[a-zA-Zµμ]+)|[십백천만억조경]+)"
    r"(?P<ending>이었다|였다|이다|이고|이며|으로|에서|까지|부터|보다|가|이|는|은|을|를|의|다|로|에)"
)


def _unit(item: re.Match) -> tuple[str, int]:
    word = "".join((item["unit"] or "").split())
    if inflected := _INFLECTED.fullmatch(word):
        return inflected["stem"], item.end() - len(inflected["ending"])
    return word, item.end()


def _tokens(text: str) -> Iterator[tuple[int, int, set[str]]]:
    """원문의 위치와 대조할 값을 함께 만든다. 범위·날짜는 통째로 인용해야 한다."""
    items = list(_NUMBER.finditer(text))
    i = 0
    while i < len(items):
        first = items[i]
        i += 1
        if first["date"]:
            values = {first["year"] + "년", first["month"] + "월"}
            if first["day"]:
                values.add(first["day"] + "일")
            yield first.start(), first.end(), values
            continue

        last = first
        unit, end = _unit(first)
        numbers = [(first, unit)]
        while i < len(items) and not items[i]["date"]:
            other = items[i]
            if not _RANGE.fullmatch(text[last.end():other.start("digits")]):
                break
            next_unit, next_end = _unit(other)
            if numbers[-1][1] and numbers[-1][1] != next_unit:
                break  # "2025년 - 12%"처럼 단위가 다르면 뒤의 부호를 유지한다.
            numbers.append((other, next_unit))
            end = next_end
            last = other
            i += 1

        values = set()
        for item, unit in numbers:
            prefix = item["prefix"].replace("−", "-").replace(" ", "") if item is first else ""
            digits = item["digits"]
            if digits.startswith("."):
                digits = "0" + digits
            values.add(prefix + digits + (unit or numbers[-1][1]))
        yield first.start(), end, values


def _numbers(text: str) -> set[str]:
    return {value for _, _, values in _tokens(text) for value in values}


def _whole_quote(text: str, quote: str) -> bool:
    """같은 인용이 여러 번 있으면 수치의 일부를 잘라내지 않은 자리가 하나만 있어도 된다."""
    if not quote or quote not in text:
        return False
    cuts = set()
    for start, end, _ in _tokens(text):
        cuts.update(range(start + 1, end))
    start = text.find(quote)
    while start >= 0:
        if start not in cuts and start + len(quote) not in cuts:
            return True
        start = text.find(quote, start + 1)
    return False


def normalize(text: str, steps: list[str]) -> str:
    """계약이 정한 순서 없는 정규화 단계들을 고정된 순서로 건다."""
    if "nfc" in steps:
        text = unicodedata.normalize("NFC", text)
    if "unify_quotes" in steps:
        text = text.translate(_QUOTES)
    if "strip_thousands_separators" in steps:
        text = _THOUSANDS.sub("", text)
    if "collapse_whitespace" in steps:
        text = " ".join(text.split())
    if "ignore_case" in steps:
        text = text.casefold()
    return text


def _violation(kind: str, message: str, value: object = None) -> dict:
    return {"field": "/quote", "value": value, "kind": kind, "message": message, "allowed": [], "contract": "evidence_rules",
            "vocab": None}


def match(payload: dict, contracts: ContractSet) -> dict:
    rule = contracts.get("evidence_rules")["match"]
    steps = rule["normalize"]
    quote, text = normalize(payload["quote"], steps), normalize(payload["text"], steps)
    violations = []
    long_enough = len(quote) >= rule["min_quote_chars"]
    if not long_enough:
        violations.append(_violation("quote_too_short", f"인용구는 {rule['min_quote_chars']}자 이상이어야 한다 (지금 {len(quote)}자)", len(quote)))
    found = _whole_quote(text, quote)
    if not found:
        violations.append(_violation("quote_not_found", "인용구가 스냅샷의 글에 그대로 있지 않다"))
    missing: list[str] = []
    if rule["numbers_must_be_in_quote"]:
        missing = sorted(_numbers(normalize(payload.get("claim") or "", steps)) - _numbers(quote))
        if missing:
            violations.append(_violation("number_not_in_quote", f"주장의 수치가 인용구 안에 없다: {', '.join(missing)}", missing))
    return {"matched": not violations, "quote_found": found, "quote_long_enough": long_enough, "numbers_missing": missing,
            "violations": violations}


CALCULATORS = (
    Calculator(
        id="evidence.match", version="1.3.0", title="인용구·수치 대조",
        input_schema={"type": "object", "required": ["quote", "text"], "additionalProperties": False, "properties": {
            "quote": {"type": "string", "description": "사실에 붙인 원문 인용구"},
            "text": {"type": "string", "description": "증거 스냅샷의 글(text.txt)"},
            "claim": {"type": ["string", "null"], "description": "주장 문장. 여기 든 수치는 인용구 안에 있어야 한다"}}},
        output_schema={"type": "object", "required": ["matched", "quote_found", "quote_long_enough", "numbers_missing", "violations"],
                       "properties": {"matched": {"type": "boolean"}, "quote_found": {"type": "boolean"},
                                      "quote_long_enough": {"type": "boolean"},
                                      "numbers_missing": {"type": "array", "items": {"type": "string"}}, "violations": VIOLATIONS}},
        fn=match,
    ),
)
