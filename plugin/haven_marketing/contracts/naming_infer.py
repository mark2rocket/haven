"""기존 이름 예시에서 네이밍 규칙을 추론한다(PRD §7.2 온보딩, `POST /contracts/naming/infer`).

결과는 제안이다. 화면이 보여 주고 사용자가 확인·수정한 뒤 계약으로 저장한다.
보는 것: 구분자, 토큰 수와 순서, 대소문자, 한글 여부, 자리마다 날짜·일련번호·코드·자유값 가운데 무엇인지.

제안은 지금 계약에서 예시가 말해 주는 것만 바꾼다(묻지 않은 것을 바꾸지 않는다).
- 예시에 없는 기존 코드는 지우지 않는다. 코드는 더하기만 한다.
- 자리의 값이 기존 토큰과 맞으면(코드 표에 다 있음, 같은 날짜 형식, 같은 자릿수) 그 토큰 이름을 다시 쓴다.
- 기존 토큰과 이름이 같은데 모양이 다르면(다른 날짜 형식 등) 기존 토큰을 고치지 않고 새 이름을 붙인다. 다른 단계가 그 토큰을 함께 쓴다.
- 뜻을 알 수 없는 자리는 `token<자리>` 로 둔다. 바뀌는 것은 report.changes 에 전부 적는다.
"""
from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from datetime import date, datetime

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


# 이름에 든 날짜는 집행 시기다. 오늘에서 이만큼 벗어난 연도는 날짜가 아니라 같은 자릿수의 일련번호로 본다(100101 등).
_YEARS_BACK, _YEARS_AHEAD = 6, 3


def _date_format(values: list[str], today: date) -> str | None:
    for name, pattern, length in _DATES:
        try:
            years = [datetime.strptime(value, pattern).year for value in values if len(value) == length and value.isdigit()]
        except ValueError:
            continue
        if len(years) == len(values) and all(today.year - _YEARS_BACK <= year <= today.year + _YEARS_AHEAD for year in years):
            return name
    return None


def _column_spec(values: list[str], examples: int, today: date) -> dict:
    """한 자리의 값들이 무엇으로 보이는가."""
    date_format = _date_format(values, today)
    if date_format:
        return {"kind": "date", "format": date_format}
    if all(value.isdigit() for value in values) and len({len(value) for value in values}) == 1:
        return {"kind": "seq", "digits": len(values[0])}
    if len(values) <= max(1, math.ceil(examples / 3)):
        return {"kind": "code"}
    return {"kind": "free"}


def _fits(spec: dict, values: list[str], token: str, current: dict) -> bool:
    """이 자리의 값들이 기존 토큰과 맞는가(같은 종류이고 같은 모양)."""
    existing = current["tokens"][token]
    if existing["kind"] == "code":
        known = {code.lower() for code in current["codes"].get(token, {})}
        return spec["kind"] in ("code", "free") and {value.lower() for value in values} <= known
    if existing["kind"] == "creative_code":
        rule = current["creative_code"]
        return all(re.fullmatch(f"{re.escape(rule['prefix'])}[0-9]{{{rule['digits']}}}", value, re.IGNORECASE) for value in values)
    if existing["kind"] == "date":
        return spec == {"kind": "date", "format": existing.get("format", "YYMMDD")}
    if existing["kind"] == "seq":
        return spec["kind"] == "seq" and spec["digits"] == existing.get("digits", spec["digits"])
    return False  # free 는 값으로 가려낼 수 없다. 자리로만 잇는다(_place_free)


def _place_free(names: list[str | None], specs: list[dict], order: list[str], current: dict) -> None:
    """값으로 못 가린 자리에 이 단계의 기존 자유값 토큰을 잇는다. 이미 맞춘 자리들 사이에
    남은 기존 토큰과 남은 자리가 하나씩일 때만 잇는다(짐작으로 엉뚱한 이름을 붙이지 않는다)."""
    anchors = [(-1, -1)] + sorted(
        (order.index(name), position) for position, name in enumerate(names) if name in order
    ) + [(len(order), len(names))]
    for (left_token, left_column), (right_token, right_column) in zip(anchors, anchors[1:]):
        tokens = [token for token in order[left_token + 1:right_token] if token not in names]
        columns = [position for position in range(left_column + 1, right_column) if names[position] is None]
        if len(tokens) == 1 and len(columns) == 1 and current["tokens"][tokens[0]]["kind"] == "free" \
                and specs[columns[0]]["kind"] in ("code", "free"):
            names[columns[0]] = tokens[0]


def _new_name(spec: dict, position: int, taken: set[str]) -> str:
    base = {"date": f"date_{spec.get('format', '').lower()}", "seq": f"seq{spec.get('digits', '')}"}.get(spec["kind"], f"token{position}")
    for candidate in ({"date": "date", "seq": "seq"}.get(spec["kind"], base), base, f"{base}_{position}"):
        if candidate not in taken:
            return candidate
    raise store.ContractError([f"{position}번째 자리의 토큰 이름을 정하지 못했다"])


def infer(examples: list[str], *, level: str = "campaign", project: str | None = None, today: date | None = None) -> dict:
    """예시 이름들에서 규칙을 추론한다.
    돌려주는 것: {"rules": 지금 계약에 추론 결과를 덮은 naming_rules, "report": 근거, 맞지 않은 예시, 지금 계약과 달라지는 것}."""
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
    columns = [list(dict.fromkeys(column)) for column in zip(*(name.split(separator) for name in matched))]

    letters = "".join(character for name in matched for character in name if character.isascii() and character.isalpha())
    case = "lower" if letters == letters.lower() else "upper" if letters == letters.upper() else "any"
    charset = "ascii_korean" if any(_HANGUL.search(name) for name in matched) else "ascii"

    specs = [_column_spec(values, len(matched), today or date.today()) for values in columns]
    existing_order = list(current["levels"].get(level, []))
    # 값으로 가려낼 수 있는 기존 토큰부터 잇는다. 이 단계가 이미 쓰던 토큰을 먼저 본다.
    candidates = [*existing_order, *(token for token in current["tokens"] if token not in existing_order)]
    order: list[str | None] = [None] * size
    for position, values in enumerate(columns):
        order[position] = next(
            (token for token in candidates if token not in order and _fits(specs[position], values, token, current)), None)
    if size == len(existing_order):  # 토큰 수가 같으면 남은 자리는 같은 자리의 기존 자유값·코드 토큰이다
        for position, token in enumerate(existing_order):
            if order[position] is None and token not in order and current["tokens"][token]["kind"] in ("free", "code") \
                    and specs[position]["kind"] in ("free", "code"):
                order[position] = token
    else:
        _place_free(order, specs, existing_order, current)

    recase = str.upper if case == "upper" else str.lower if case == "lower" else str
    tokens: dict[str, dict] = {}
    codes = {token: {recase(code): entry for code, entry in table.items()} for token, table in current["codes"].items()}
    notes: list[str] = []
    changes: list[str] = []
    for position, values in enumerate(columns):
        name, spec = order[position], specs[position]
        if name is None:
            name = order[position] = _new_name(spec, position + 1, {*current["tokens"], *(item for item in order if item)})
            tokens[name] = spec
            changes.append(f"새 토큰 {name} ({spec['kind']})")
            if spec["kind"] == "code":
                codes[name] = {value: {"label": value} for value in sorted(values)}
        elif current["tokens"][name]["kind"] == "code":
            added = sorted(value for value in values if value.lower() not in {code.lower() for code in codes[name]})
            for value in added:
                codes[name][value] = {"label": value}
            if added:
                changes.append(f"{name} 코드 추가: {', '.join(added)}")
        notes.append(f"{position + 1}번째 자리 → {name} ({(tokens.get(name) or current['tokens'][name])['kind']}, 값 {len(values)}종)")

    for key, value in (("separator", separator), ("case", case), ("charset", charset)):
        if current[key] != value:
            changes.append(f"{key}: {current[key]} → {value}")
    if existing_order != order:
        changes.append(f"{level} 단계의 토큰 순서: {' · '.join(existing_order) or '(없음)'} → {' · '.join(order)}")
    proposal = {
        **current,
        "separator": separator,
        "case": case,
        "charset": charset,
        "levels": {**current["levels"], level: order},
        "tokens": {**current["tokens"], **tokens},
        "codes": codes,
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
            "separator": separator, "token_count": size, "notes": notes, "changes": changes, "problems": problems,
        },
    }
