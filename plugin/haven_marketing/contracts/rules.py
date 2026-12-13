"""네이밍·UTM 값의 글자 규칙(부록 E). 계약 검증, 산출물 저장 검사, 계산기(naming.*, utm.*)가 함께 쓴다."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit, urlunsplit

_HANGUL = "가-힣"
_UTM_UNRESERVED = re.compile(r"^(?:[A-Za-z0-9._~-]|%[0-9A-Fa-f]{2})+$")
_PERCENT = re.compile(r"%[0-9A-Fa-f]{2}")
_DATE_FORMATS = {"YYMMDD": "%y%m%d", "YYYYMMDD": "%Y%m%d"}
# 최종 주소에 붙이는 순서이기도 하다.
UTM_PARAMS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")


def naming_allowed(naming: dict) -> list[str]:
    """토큰 값에 쓸 수 있는 글자(위반을 돌려줄 때의 허용 목록)."""
    letters = {"lower": ["a-z"], "upper": ["A-Z"], "any": ["a-z", "A-Z"]}[naming["case"]]
    korean = [_HANGUL] if naming["charset"] == "ascii_korean" else []
    marks = [mark for mark in ("-", "_") if mark != naming["separator"]]
    return [*letters, "0-9", *korean, *marks]


def naming_token_problem(value: object, naming: dict) -> str | None:
    """토큰 값 하나가 글자 규칙을 어기면 그 사유. 구분자, 공백, 대소문자, 허용 밖 글자를 본다."""
    if not isinstance(value, str) or value == "":
        return "비어 있다"
    if naming["separator"] in value:
        return f"구분자 {naming['separator']!r} 가 들어 있다"
    if any(character.isspace() for character in value):
        return "공백이 들어 있다"
    allowed = "".join(re.escape(item) if len(item) == 1 else item for item in naming_allowed(naming))
    bad = sorted(set(re.sub(f"[{allowed}]", "", value)))
    if bad:
        return f"쓸 수 없는 글자: {' '.join(repr(character) for character in bad)}"
    return None


def naming_value_problem(token: str, value: object, naming: dict) -> str | None:
    """토큰의 종류(date, seq, creative_code)에 맞는 모양인가. 글자 규칙은 naming_token_problem 이 본다."""
    spec = naming["tokens"].get(token, {"kind": "free"})
    if not isinstance(value, str):
        return "문자열이 아니다"
    if spec["kind"] == "date":
        date_format = spec.get("format", "YYMMDD")
        try:
            if len(value) != len(date_format) or not value.isdigit():
                raise ValueError
            datetime.strptime(value, _DATE_FORMATS[date_format])
        except ValueError:
            return f"{date_format} 형식의 날짜가 아니다"
    if spec["kind"] == "seq" and not (value.isdigit() and len(value) == spec.get("digits", len(value))):
        return f"{spec.get('digits', '')}자리 일련번호가 아니다"
    if spec["kind"] == "creative_code" and not is_creative_code(value, naming):
        rule = naming["creative_code"]
        return f"소재 코드 모양({rule['prefix']} + 숫자 {rule['digits']}자리)이 아니다"
    return None


def is_creative_code(value: str, naming: dict) -> bool:
    rule = naming["creative_code"]
    return bool(re.fullmatch(f"{re.escape(rule['prefix'])}[0-9]{{{rule['digits']}}}", value))


def naming_rules_problems(naming: dict) -> list[str]:
    """스키마로는 못 보는 네이밍 계약의 앞뒤 맞음: 단계의 토큰이 정의됐는지, 코드가 글자 규칙을 지키는지."""
    problems = []
    for level, order in naming["levels"].items():
        for token in order:
            if token not in naming["tokens"]:
                problems.append(f"/levels/{level}: 토큰 {token} 의 정의(/tokens/{token})가 없다")
    for token, spec in naming["tokens"].items():
        if token in ("level", "name") or (token == "creative_code" and spec["kind"] != "creative_code"):
            problems.append(f"/tokens/{token}: 네이밍 표의 예약 열과 충돌한다")
        if spec["kind"] == "code" and token not in naming["codes"]:
            problems.append(f"/tokens/{token}: 코드 토큰인데 코드 표(/codes/{token})가 없다")
    for token, table in naming["codes"].items():
        for code in table:
            problem = naming_token_problem(code, naming)
            if problem:
                problems.append(f"/codes/{token}/{code}: {problem}. 쓸 수 있는 글자: {' '.join(naming_allowed(naming))}")
    return problems


def utm_allowed(utm: dict) -> list[str]:
    letters = ["a-z"] if utm["encoding"]["case"] == "lower" else ["a-z", "A-Z"]
    return [*letters, "0-9", "-", ".", "_", "~", "%XX"]


def utm_value_problem(value: object, utm: dict) -> str | None:
    """UTM 값 하나가 인코딩 규칙을 어기면 그 사유. 저장되는 값은 이미 인코딩된 모양이어야 한다."""
    if not isinstance(value, str) or value == "":
        return "비어 있다"
    if any(character.isspace() for character in value):
        return "공백이 들어 있다"
    if not _UTM_UNRESERVED.match(value):
        bad = sorted(set(re.sub(r"[A-Za-z0-9._~-]", "", _PERCENT.sub("", value))))
        return f"인코딩되지 않은 글자: {' '.join(repr(character) for character in bad)}"
    if utm["encoding"]["case"] == "lower" and _PERCENT.sub("", value) != _PERCENT.sub("", value).lower():
        return "대문자가 들어 있다"
    return None


def utm_rules_problems(utm: dict) -> list[str]:
    problems = []
    for source, mediums in utm["source_medium"].items():
        for code in (source, *mediums):
            problem = utm_value_problem(code, utm)
            if problem:
                problems.append(f"/source_medium/{source}: {code!r} {problem}. 쓸 수 있는 글자: {' '.join(utm_allowed(utm))}")
    return problems


def utm_landing_problem(landing_url: object) -> str | None:
    """랜딩 주소에 UTM 을 붙일 수 없는 사유. https 주소여야 하고, 사용자 정보와 utm_* 쿼리(쿼리 충돌)가 없어야 한다."""
    if not isinstance(landing_url, str) or any(character.isspace() for character in landing_url):
        return "주소가 아니다"
    try:
        parts = urlsplit(landing_url)
        username = parts.username
    except ValueError:
        return "주소가 아니다"
    if parts.scheme != "https" or not parts.hostname:
        return "https 주소가 아니다"
    if username is not None or parts.password is not None:
        return "주소에 사용자 정보가 들어 있다"
    clashing = sorted({key for key, _ in parse_qsl(parts.query, keep_blank_values=True) if key.lower().startswith("utm_")})
    if clashing:
        return f"주소에 이미 UTM 쿼리가 있다: {', '.join(clashing)}"
    return None


def utm_final_url(landing_url: str, values: dict) -> str:
    """랜딩 주소에 UTM 값을 붙인 최종 주소. `utm.build` 와 UTM 표의 저장 검사가 함께 쓴다.
    값은 이미 인코딩된 모양이어야 한다(utm_value_problem). 원래 쿼리는 그대로 두고 그 뒤에 UTM_PARAMS 순서로 붙인다.
    빈 값은 붙이지 않고 #조각은 맨 뒤에 둔다."""
    parts = urlsplit(landing_url)
    pairs = [f"{param}={values[param]}" for param in UTM_PARAMS if values.get(param) not in (None, "")]
    query = "&".join(([parts.query] if parts.query else []) + pairs)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
