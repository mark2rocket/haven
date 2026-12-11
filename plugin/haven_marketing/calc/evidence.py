"""`evidence.match` (부록 L): 인용구와 수치가 스냅샷 글에 실제로 있는지 대조한다(L2 판정).

원문이 주장을 논리적으로 뒷받침하는지는 보지 않는다. 보는 것은 셋이다:
인용구가 충분히 긴가, 정규화한 스냅샷 글에 그대로 있는가, 주장의 수치가 인용구 안에 있는가.
수치는 수와 거기 붙은 음수 부호, 퍼센트 표시(`%`, `%p`)까지 본다. 그 밖의 단위(명, 억, 원 …)는 보지 않는다.
정규화 규칙과 최소 길이는 `evidence_rules` 계약의 `match` 가 정한다.
"""
from __future__ import annotations

import re
import unicodedata

from ..contracts.store import ContractSet
from . import VIOLATIONS, Calculator

_DOUBLE_QUOTES = "“”„‟«»「」『』〝〞＂"
_SINGLE_QUOTES = "‘’‚‛‹›＇`´"
_QUOTES = str.maketrans({**{mark: '"' for mark in _DOUBLE_QUOTES}, **{mark: "'" for mark in _SINGLE_QUOTES}})
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_NUMBER = re.compile(r"(?:(?<![\w.)\]])(?P<minus>[-−]))?(?P<digits>\d+(?:\.\d+)?)(?P<percent>%p|%)?")


def _numbers(text: str, *, exact: bool) -> set[str]:
    """글에 든 수치. exact 면 적힌 그대로(부호·퍼센트 표시 포함)만, 아니면 그보다 덜 적은 표기까지 준다:
    인용구의 `-3.5%` 는 주장의 `-3.5%`, `3.5%`, `-3.5`, `3.5` 를 받쳐 주지만 `3.5%p` 는 받쳐 주지 않는다."""
    found: set[str] = set()
    for item in _NUMBER.finditer(text):
        minus, digits, percent = ("-" if item["minus"] else ""), item["digits"], item["percent"] or ""
        found.add(minus + digits + percent)
        if not exact:
            found.update({digits + percent, minus + digits, digits})
    return found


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
    found = bool(quote) and quote in text
    if not found:
        violations.append(_violation("quote_not_found", "인용구가 스냅샷의 글에 그대로 있지 않다"))
    missing: list[str] = []
    if rule["numbers_must_be_in_quote"]:
        missing = sorted(_numbers(normalize(payload.get("claim") or "", steps), exact=True) - _numbers(quote, exact=False))
        if missing:
            violations.append(_violation("number_not_in_quote", f"주장의 수치가 인용구 안에 없다: {', '.join(missing)}", missing))
    return {"matched": not violations, "quote_found": found, "quote_long_enough": long_enough, "numbers_missing": missing,
            "violations": violations}


CALCULATORS = (
    Calculator(
        id="evidence.match", version="1.1.0", title="인용구·수치 대조",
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
