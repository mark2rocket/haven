"""기존 이름 예시에서 네이밍 규칙을 추론한다(PRD §7.2 온보딩, `POST /contracts/naming/infer`).

결과는 제안이다. 화면이 보여 주고 사용자가 확인·수정한 뒤 계약으로 저장한다.
보는 것: 구분자, 토큰 수와 순서, 대소문자, 한글 여부, 자리마다 날짜·일련번호·코드·자유값 가운데 무엇인지.
토큰의 뜻(브랜드인지 목표인지)은 알 수 없어 `token1`… 로 두고, 채널 어휘나 날짜처럼 확실한 자리만 이름을 붙인다.
"""
from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from datetime import datetime

from . import store

_SEPARATORS = ("_", "-", ".", "|")
_HANGUL = re.compile("[가-힣]")
_DATES = (("YYMMDD", "%y%m%d", 6), ("YYYYMMDD", "%Y%m%d", 8))


def parse_examples(text: str) -> list[str]:
    """붙여넣은 글에서 이름을 꺼낸다. 한 줄에 하나, CSV 면 첫 열. 머리글로 보이는 첫 줄은 버린다."""
    rows = [row for row in csv.reader(io.StringIO(text)) if row and row[0].strip()]
    names = [row[0].strip() for row in rows]
    if len(names) > 1 and not any(separator in names[0] for separator in _SEPARATORS):
        if sum(any(separator in name for separator in _SEPARATORS) for name in names[1:]) > (len(names) - 1) / 2:
            names = names[1:]  # 첫 줄만 구분자가 없다: 머리글
    return list(dict.fromkeys(names))


def _date_format(values: list[str]) -> str | None:
    for name, pattern, length in _DATES:
        try:
            if all(len(value) == length and value.isdigit() and datetime.strptime(value, pattern) for value in values):
                return name
        except ValueError:
            continue
    return None


def infer(examples: list[str], *, level: str = "campaign", project: str | None = None) -> dict:
    """예시 이름들에서 규칙을 추론한다.
    돌려주는 것: {"rules": 지금 계약에 추론 결과를 덮은 naming_rules, "report": 근거와 맞지 않은 예시}."""
    contracts = store.load(project)
    current = contracts.get("naming_rules")
    if level not in store.schema("naming_rules")["properties"]["levels"]["propertyNames"]["enum"]:
        raise store.ContractError([f"없는 이름 단계: {level}"])
    names = [name for name in dict.fromkeys(name.strip() for name in examples) if name]
    if len(names) < 2:
        raise store.ContractError(["규칙을 추론하려면 이름 예시가 2개 이상 필요하다"])

    # 구분자: 가장 많은 예시가 같은 토큰 수(2 이상)로 나뉘는 문자.
    best = None
    for separator in _SEPARATORS:
        counts = Counter(len(name.split(separator)) for name in names)
        size, matched = max(((size, matched) for size, matched in counts.items() if size >= 2), key=lambda item: (item[1], item[0]), default=(0, 0))
        if matched and (best is None or matched > best[2]):
            best = (separator, size, matched)
    if best is None:
        raise store.ContractError(["예시에서 구분자(_ - . |)를 찾지 못했다"])
    separator, size, _ = best
    matched = [name for name in names if len(name.split(separator)) == size]
    unmatched = [name for name in names if name not in matched]
    columns = list(zip(*(name.split(separator) for name in matched)))

    letters = "".join(character for name in matched for character in name if character.isascii() and character.isalpha())
    case = "lower" if letters == letters.lower() else "upper" if letters == letters.upper() else "any"
    charset = "ascii_korean" if any(_HANGUL.search(name) for name in matched) else "ascii"

    channels = set(contracts.codes("channel_vocab", "/channels"))
    order: list[str] = []
    tokens: dict[str, dict] = {}
    codes: dict[str, dict] = {}
    notes: list[str] = []
    for position, column in enumerate(columns, start=1):
        values = list(dict.fromkeys(column))
        date_format = _date_format(values)
        if date_format:
            name, spec = "date", {"kind": "date", "format": date_format}
        elif all(value.isdigit() for value in values) and len({len(value) for value in values}) == 1:
            name, spec = "seq", {"kind": "seq", "digits": len(values[0])}
        elif len(values) <= max(1, math.ceil(len(matched) / 3)):
            name = "channel" if set(value.lower() for value in values) <= channels else f"token{position}"
            spec = {"kind": "code"}
        else:
            name, spec = f"token{position}", {"kind": "free"}
        if name in tokens:
            name = f"{name}{position}"
        order.append(name)
        tokens[name] = spec
        if spec["kind"] == "code":
            codes[name] = {value: {"label": value} for value in sorted(values)}
        notes.append(f"{position}번째 자리 → {name} ({spec['kind']}, 값 {len(values)}종)")

    # 다른 단계가 쓰는 기존 코드 표는 남기되 추론한 대소문자에 맞춘다.
    recase = str.upper if case == "upper" else str.lower if case == "lower" else str
    kept = {token: {recase(code): entry for code, entry in table.items()} for token, table in current["codes"].items()}
    proposal = {
        **current,
        "separator": separator,
        "case": case,
        "charset": charset,
        "levels": {**current["levels"], level: order},
        "tokens": {**current["tokens"], **tokens},
        "codes": {**kept, **codes},
    }
    problems: list[str] = []
    try:
        store.validate("naming_rules", proposal)
    except store.ContractError as error:
        # 예시 자체가 규칙으로 담을 수 없는 글자를 쓴다(공백 등). 제안은 돌려주고 사유를 함께 알린다.
        problems = error.problems
    return {
        "rules": proposal,
        "report": {
            "level": level, "examples": len(names), "matched": len(matched), "unmatched": unmatched,
            "separator": separator, "token_count": size, "notes": notes, "problems": problems,
        },
    }
