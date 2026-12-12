"""`evidence.match` (부록 L): 인용구와 수치가 스냅샷 글에 실제로 있는지 대조한다(L2 판정).

원문이 주장을 논리적으로 뒷받침하는지는 보지 않는다. 보는 것은 셋이다:
인용구가 충분히 긴가, 정규화한 스냅샷 글에 그대로 있는가, 주장의 수 표현이 인용구 자리에 같은 글자열로 온전히 있는가.

수와 단위를 값으로 풀지 않는다. 공백으로 끊긴 낱말을 글자 그대로 견주고, 이웃한 수·기호·단위 낱말을 한 덩어리로 묶는다.
같다고 보는 차이는 `PARTICLES`(조사·어미)와 수와 단위 사이의 공백뿐이다. 그 밖에는 조금만 달라도 일치가 아니다:
틀린 수치를 통과시키느니 맞는 수치를 못 알아보는 쪽을 고른다. 정규화 단계와 최소 길이는 `evidence_rules` 계약의 `match` 가 정한다.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from typing import NamedTuple

from ..contracts.store import ContractSet
from . import VIOLATIONS, Calculator

# 수 표현 끝에서 떼어도 수가 달라지지 않는 조사·어미. 부록 L 의 목록과 같다(테스트가 잠근다).
# 수 단위이기도 한 것(만, 도)과 뜻을 바꾸는 것(만큼, 씩)은 넣지 않는다.
PARTICLES = ("이었다", "입니다", "이다", "였다", "이며", "이고", "라고", "으로", "로", "를", "을", "이", "가", "은", "는", "에", "다")
SIGN_WORDS = ("마이너스", "영하")  # 수 바로 앞에 낱말로 쓴 음수 부호. 수 표현의 일부로 함께 견준다(부록 L)
RANGE_WORDS = ("내지",)  # 두 수를 범위로 잇는 낱말. 기호(`~`, `-`)처럼 앞뒤 수 표현에 함께 든다(부록 L)
_SCALES = frozenset("십백천만억조")  # 이 글자로만 된 낱말은 숫자가 없어도 수 낱말이다(`10 만 원`)
_DOUBLE_QUOTES = "“”„‟«»「」『』〝〞＂"
_SINGLE_QUOTES = "‘’‚‛‹›＇`´"
_QUOTES = str.maketrans({**{mark: '"' for mark in _DOUBLE_QUOTES}, **{mark: "'" for mark in _SINGLE_QUOTES}})
# 뜻이 같은 글자만 통일한다: 대시·마이너스, 물결, 전각 숫자. `㎏` 를 `kg` 로 푸는 식의 변환은 하지 않는다.
_SIGNS = str.maketrans({**{mark: "-" for mark in "‐‑‒–—―−﹣－"}, **{mark: "~" for mark in "∼〜～"},
                        **{chr(0xFF10 + digit): str(digit) for digit in range(10)}})
_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,])")  # `1.234,567` 같은 소수점 쉼표는 건드리지 않는다
_ENDINGS = ".,;:!?…"
_BRACKETS = {"(": ")", "[": "]"}
_CLOSERS = {close: opener for opener, close in _BRACKETS.items()}


class _Word(NamedTuple):
    core: str  # 양 끝의 문장 부호·따옴표·짝 없는 괄호를 뗀 낱말
    start: int
    joined: bool  # 다음 낱말과 같은 구절이다: 사이에 문장 부호·따옴표·괄호가 없다
    split: bool  # 숫자 바로 뒤가 문장 부호뿐이다: 다음 낱말이 수면 쪼개진 수일 수 있다(`10, 000명`, `1. 5%`, `3: 1`)


class _Form(NamedTuple):
    key: tuple[str, tuple[str, ...], str]  # (앞 낱말, 마지막 앞의 낱말들, 마지막 수 낱말에 단위를 붙인 것)
    start: int
    end: int  # 인용구가 [start, end) 를 다 담아야 이 모양을 쓸 수 있다
    then: frozenset[str] | None  # 닫히지 않은 표현의 바로 다음 낱말(줄기 포함). 닫혔으면 None. 주장과 인용구가 이것까지 같아야 한다


class _Group(NamedTuple):
    start: int
    end: int  # 수 낱말들이 차지한 자리. 인용구는 이 안을 자를 수 없다
    numbers: frozenset[str]
    forms: tuple[_Form, ...]
    shown: str  # 사유에 적는 모양: 글에 적힌 그대로


def _plain(text: str, steps: list[str]) -> str:
    """대소문자를 빼고 정규화한다. 수 표현은 이 글의 글자로 견준다(`10MW` 와 `10mW` 는 다르다)."""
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
    """인용구의 자리를 찾을 때만 대소문자를 접는다. 길이가 바뀌는 글자는 그대로 두어 자리가 `_plain` 과 맞는다."""
    if "ignore_case" not in steps:
        return text
    return "".join(folded if len(folded := letter.casefold()) == 1 else letter for letter in text)


def _is_number(word: str) -> bool:
    return any(letter.isnumeric() for letter in word) or (bool(word) and _SCALES.issuperset(word))


def _is_symbol(word: str) -> bool:
    return not any(letter.isalnum() for letter in word)


def _has_hangul(word: str) -> bool:
    return any("가" <= letter <= "힣" or "ᄀ" <= letter <= "ᇿ" or "ㄱ" <= letter <= "ㆎ" for letter in word)


def _stems(word: str) -> list[str]:
    """조사·어미 하나를 뗀 줄기들. 낱말이 통째로 조사면 빈 줄기가 나온다."""
    return [word[:-len(particle)] for particle in PARTICLES if word.endswith(particle)]


def _words(text: str) -> list[_Word]:
    found: list[_Word] = []
    for item in re.finditer(r"\S+", text):
        start, end = item.span()
        whole = end
        opened = closed = False
        while start < end:
            last = text[end - 1]
            measure = last in "\"'" and end - 1 > start and text[end - 2].isnumeric()  # `5'10"`: 수 뒤의 따옴표는 단위다
            if last in _ENDINGS or (last in "\"'" and not measure) or (last in _CLOSERS and _CLOSERS[last] not in text[start:end - 1]):
                end, closed = end - 1, True
            else:
                break
        while start < end:
            first = text[start]
            if first in "\"'" or (first in _BRACKETS and _BRACKETS[first] not in text[start + 1:end]):
                start, opened = start + 1, True
            else:
                break
        if found and (opened or start == end):
            found[-1] = found[-1]._replace(joined=False, split=False)
        if start < end:
            split = end < whole and text[end - 1].isnumeric() and all(mark in _ENDINGS for mark in text[end:whole])
            found.append(_Word(text[start:end], start, not closed, split))
    if found:
        found[-1] = found[-1]._replace(joined=False, split=False)
    return found


def _links(word: _Word) -> bool:
    """수 옆에서 부호나 범위를 뜻할 수 있는 낱말: 기호만 있는 낱말, 부호 낱말, 범위 낱말."""
    return word.core in SIGN_WORDS or word.core in RANGE_WORDS or _is_symbol(word.core)


def _open(words: list[_Word], at: int, parts: tuple[str, ...]) -> tuple[tuple[str, ...], int, frozenset[str] | None]:
    """낱말 `at` 에서 닫히지 않고 끝난 모양: (낱말들, 끝 자리, 다음 낱말). 닫히지 않은 낱말 몇 개 안에 범위 기호나 `내지` 가
    오면 거기까지가 수 표현이다(`10만 원 ~ 20만 원`, `3천만 미국 달러 ~ 5천만 미국 달러` 의 앞값만 옮길 수 없다).
    그 뒤에도 이어지면 다음 낱말 하나(줄기 포함)를 돌려준다."""
    seek = at
    while seek - at < 3 and words[seek].joined:
        seek += 1
        if _links(words[seek]):
            at, parts = seek, (*parts, *(word.core for word in words[at + 1:seek + 1]))
            break
        if _is_number(words[seek].core) or _stems(words[seek].core):
            break
    following = words[at + 1].core if words[at].joined else ""
    stems = _stems(following)
    return parts, words[at].start + len(words[at].core), None if not following or "" in stems else frozenset((following, *stems))


def _fronts(words: list[_Word], first: int) -> list[tuple[str, int]]:
    """수 표현 앞에 이어져 그 뜻을 바꿀 수 있는 것: (글자열, 시작 자리)들. 하나뿐이면 주장과 인용구가 그것까지 같아야 한다.
    부호·범위 낱말이거나 한글이 없는 낱말(통화 부호, `-`, `▼`)은 몇 개가 이어져도 전부 든다(`+ USD 100`, `USD - 100`).
    그 앞의 한글 낱말은 기호가 붙었거나(`영업이익률은- 12.5%`, `마이너스(−) 12.5%`, `-약 12%`) 부호 뒤에 있으면(`마이너스 약 12%`) 함께 든다."""
    at = first
    while at and (_links(words[at - 1]) or (words[at - 1].joined and not _has_hangul(words[at - 1].core))):
        at -= 1  # 부호는 문장 부호를 사이에 두어도 든다(`-, 12.5%`). 가릴 수 없으면 닫힌 쪽이다
    run = [word.core for word in words[at:first]]
    if at and words[at - 1].joined:
        before = words[at - 1]
        letters = len(before.core)
        while not before.core[letters - 1].isalnum():
            letters -= 1
        if any(mark not in _CLOSERS for mark in before.core[letters:]):  # 닫는 괄호만 붙었으면 부호가 아니다(`매출(연결)`)
            # 조사로 끝난 낱말은 붙은 기호만(`영업이익률은(−)` 의 `(−)`), 아니면 낱말까지 수 쪽에 든다(`마이너스(−)`, `플러스(+)`).
            whole = not _stems(before.core[:letters])
            return [(" ".join((before.core if whole else before.core[letters:], *run)), before.start + (0 if whole else letters))]
        if not before.core[0].isalnum() and before.core[0] not in _BRACKETS:
            return [(" ".join((before.core, *run)), before.start)]
        if at > 1 and words[at - 2].joined and _links(words[at - 2]):
            return [(" ".join((words[at - 2].core, before.core, *run)), words[at - 2].start)]
        if not run:  # `ROAS는 300%`: 조사를 뗀 앞 낱말은 써도 되고 안 써도 된다
            return [("", words[first].start), *((stem, before.start) for stem in _stems(before.core) if stem and not _has_hangul(stem))]
    return [(" ".join(run), words[at].start)]


def _group(words: list[_Word], first: int, last: int) -> _Group:
    """수 낱말 `first..last` 와 그 앞뒤 문맥으로, 같다고 볼 수 있는 모양을 전부 만든다."""
    final = words[last]
    final_end = final.start + len(final.core)
    # 마지막 수 낱말 + 단위. 조사로 닫혔으면 거기서 끝나고, 아니면 다음 낱말이 단위 후보다.
    closed = [((stem,), final.start + len(stem), None) for stem in _stems(final.core) if _is_number(stem)]
    lasts = list(closed)
    written = [final.core]
    if not final.joined:
        lasts.append(((final.core,), final_end, None))
    else:
        unit = words[last + 1]
        unit_end = unit.start + len(unit.core)
        written += [] if closed else [unit.core]
        lasts += [((final.core, stem), unit.start + len(stem) if stem else final_end, None) for stem in _stems(unit.core)]
        if unit.joined and final.core[-1].isnumeric():  # 숫자로 끝난 수는 단위가 두 낱말일 수 있다(`10 만 원`, `10 million dollars`)
            more = words[last + 2]
            written += [] if closed or _stems(unit.core) else [more.core]
            lasts.append(_open(words, last + 2, (final.core, unit.core, more.core)))
            lasts += [((final.core, unit.core, stem), more.start + len(stem) if stem else unit_end, None) for stem in _stems(more.core)]
        else:
            lasts.append(_open(words, last + 1, (final.core, unit.core)))
    fronts = _fronts(words, first)
    body = tuple(word.core for word in words[first:last])
    numbers = {form for word in words[first:last + 1] if _is_number(word.core) for form in (word.core, *_stems(word.core))}
    # 수와 단위 사이의 공백은 견주지 않는다(`3천만 원` = `3천만원`, `10 %` = `10%`): 단위를 수 낱말에 붙여서 견준다.
    forms = tuple(_Form((front, body, "".join(parts)), start, end, then) for front, start in fronts for parts, end, then in lasts)
    return _Group(words[first].start, final_end, frozenset(numbers), forms, " ".join(part for part in (fronts[0][0], *body, *written) if part))


def _groups(text: str) -> list[_Group]:
    """글의 수 표현 덩어리들. 공백 하나로 이어진 수 낱말, 그 사이의 기호만 있는 낱말(`10 - 20%`),
    숫자로 끝난 수와 다음 수 사이에 낀 낱말 하나(`3 분의 1`, `10 to 20%`)는 한 덩어리다."""
    words = _words(text)
    numeric = [_is_number(word.core) for word in words]
    found, at = [], 0
    while at < len(words):
        if not numeric[at]:
            at += 1
            continue
        last = at
        while last + 1 < len(words):
            if numeric[last + 1] and (words[last].joined or words[last].split):
                last += 1
            elif (words[last].joined and last + 2 < len(words) and words[last + 1].joined and numeric[last + 2]
                  and (_is_symbol(words[last + 1].core) or words[last].core[-1].isnumeric())):
                last += 2
            else:
                break
        found.append(_group(words, at, last))
        at = last + 1
    return found


def _occurrences(text: str, quote: str) -> Iterator[tuple[int, int]]:
    start = text.find(quote) if quote else -1
    while start >= 0:
        yield start, start + len(quote)
        start = text.find(quote, start + 1)


def _cuts(group: _Group, start: int, end: int) -> bool:
    """인용구의 끝이 수 표현 덩어리의 가운데에 걸린다. 조사 바로 앞에서 끝나는 것은 온전하다."""
    return group.start < start < group.end or (group.start < end < group.end and all(form.end != end for form in group.forms))


def _same(one: frozenset[str] | None, other: frozenset[str] | None) -> bool:
    """둘 다 닫혔으면 같다. 둘 다 이어지면 다음 낱말이 같아야 한다(`3천만 미국 달러` ≠ `3천만 미국 센트`).
    한쪽만 이어지면 같다고 할 수 없다(`10만 원 미만` 을 `10만 원이다` 로도, 그 반대로도 옮길 수 없다)."""
    return (one is None and other is None) or (one is not None and other is not None and not one.isdisjoint(other))


def _violation(kind: str, message: str, value: object = None) -> dict:
    return {"field": "/quote", "value": value, "kind": kind, "message": message, "allowed": [], "contract": "evidence_rules",
            "vocab": None}


def match(payload: dict, contracts: ContractSet) -> dict:
    rule = contracts.get("evidence_rules")["match"]
    steps = rule["normalize"]
    quote, text = _plain(payload["quote"], steps), _plain(payload["text"], steps)
    violations = []
    long_enough = len(quote) >= rule["min_quote_chars"]
    if not long_enough:
        violations.append(_violation("quote_too_short", f"인용구는 {rule['min_quote_chars']}자 이상이어야 한다 (지금 {len(quote)}자)", len(quote)))
    # 수 표현은 인용구가 아니라 스냅샷 글에서 뽑는다: 인용구 밖의 이웃(`1억 `, `10- `)이 보여야 한다.
    groups = _groups(text)
    claimed = _groups(_plain(payload.get("claim") or "", steps)) if rule["numbers_must_be_in_quote"] else []
    found, missing, unclear, quoted = False, [], [], []
    for start, end in _occurrences(_fold(text, steps), _fold(quote, steps)):
        if any(_cuts(group, start, end) for group in groups):
            continue
        usable: dict[tuple, list[frozenset[str] | None]] = {}
        for form in (form for group in groups for form in group.forms if start <= form.start and form.end <= end):
            usable.setdefault(form.key, []).append(form.then)
        near = {number for group in groups if group.start < end and start < group.end for number in group.numbers}
        unmatched = [group for group in claimed if not any(_same(form.then, then) for form in group.forms for then in usable.get(form.key, ()))]
        if not found or not unmatched:  # 같은 인용이 여러 번 있으면 전부 맞는 자리가 하나만 있어도 된다
            unclear = sorted({group.shown for group in unmatched if group.numbers & near})
            missing = sorted({group.shown for group in unmatched if not group.numbers & near})
            quoted = [group.shown for group in groups if group.start < end and start < group.end]
        found = True
        if not unmatched:
            break
    if not found:
        violations.append(_violation("quote_not_found", "인용구가 스냅샷의 글에 그대로 있지 않다(수 표현의 가운데를 자른 인용도 인정하지 않는다)"))
    there = f"인용구의 수 표현: {', '.join(quoted[:8]) or '없음'}"  # 화면이 무엇이 무엇과 달랐는지 보여 줄 수 있게 남긴다
    if missing:
        violations.append(_violation("number_not_in_quote", f"주장의 수치가 인용구 안에 없다: {', '.join(missing)} ({there})", missing))
    if unclear:
        violations.append(_violation(
            "number_unclear", f"주장의 수치가 인용구의 수 표현과 같은지 가릴 수 없다: {', '.join(unclear)} ({there}). "
            "범위나 여러 낱말로 쓴 수의 일부이거나 단위·앞뒤 낱말이 다르다. 인용구에 적힌 표현을 글자 그대로 옮겨야 한다", unclear))
    return {"matched": not violations, "quote_found": found, "quote_long_enough": long_enough, "numbers_missing": missing,
            "numbers_unclear": unclear, "violations": violations}


CALCULATORS = (
    Calculator(
        id="evidence.match", version="2.0.0", title="인용구·수치 대조",
        input_schema={"type": "object", "required": ["quote", "text"], "additionalProperties": False, "properties": {
            "quote": {"type": "string", "description": "사실에 붙인 원문 인용구"},
            "text": {"type": "string", "description": "증거 스냅샷의 글(text.txt)"},
            "claim": {"type": ["string", "null"], "description": "주장 문장. 여기 든 수 표현은 인용구 자리에 같은 글자열로 있어야 한다"}}},
        output_schema={"type": "object", "required": ["matched", "quote_found", "quote_long_enough", "numbers_missing", "numbers_unclear",
                                                          "violations"],
                       "properties": {"matched": {"type": "boolean"}, "quote_found": {"type": "boolean"},
                                      "quote_long_enough": {"type": "boolean"},
                                      "numbers_missing": {"type": "array", "items": {"type": "string"}},
                                      "numbers_unclear": {"type": "array", "items": {"type": "string"}}, "violations": VIOLATIONS}},
        fn=match,
    ),
)
