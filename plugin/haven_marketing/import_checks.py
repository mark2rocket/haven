"""가져온 CSV 의 칸과 줄 검증(부록 I): 칸 하나를 표준 형식으로 읽기, 종류별(성과, 2집단, 지역) 줄 검사. `imports.py` 가 쓴다.

수는 정해진 모양만 수로 읽는다(부호, 지수, 수식은 수가 아니다). 긴 소수는 부록 L 의 자릿수로 반올림해 읽고 그 칸을 기록한다.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

from .calc import numbers

MAX_REPORTED = 100  # 응답에 싣는 오류·반올림 칸의 상한(건수는 전부 센다)
FORMULA_START = ("=", "+", "-", "@")  # 스프레드시트가 수식으로 읽는 칸의 첫 글자(부록 I (4))
CHOICES = {"group": ("test", "control"), "period": ("pre", "post")}
_NUMBER = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")  # ASCII 숫자만(다른 문자 체계의 숫자는 수가 아니다)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def problem(line: int | None, column: str | None, kind: str, message: str, value: object = None, **more) -> dict:
    return {"field": "/" + "/".join(str(part) for part in (line, column) if part is not None), "value": value, "kind": kind,
            "message": message, "allowed": [], "contract": None, "vocab": None, "line": line, "column": column, **more}



# ---- 칸 ----


class Cells:
    """칸 하나를 표준 형식으로 읽는다. 오류와 반올림을 모은다."""

    def __init__(self, channels: list[str], channel_map: dict[str, str]) -> None:
        self.channels, self.channel_map = channels, channel_map
        self.errors: list[dict] = []
        self.error_count = 0
        self.rounded: list[dict] = []
        self.rounded_count = 0
        self.formula_like = 0

    def fail(self, line: int | None, column: str | None, kind: str, message: str, value: object = None, **more) -> None:
        self.error_count += 1
        if len(self.errors) < MAX_REPORTED:
            self.errors.append(problem(line, column, kind, message, value, **more))

    def _number(self, raw: str, line: int, column: str, kind: str) -> float | int | None:
        text = raw.strip()
        if _NUMBER.fullmatch(text) is None:
            negative = text.startswith("-") and _NUMBER.fullmatch(text[1:].strip()) is not None
            self.fail(line, column, "negative" if negative else "format",
                      "음수는 받지 않는다" if negative else "수가 아니다(숫자와 소수점, 천 단위 쉼표만 쓴다)", raw)
            return None
        try:
            exact = Decimal(text.replace(",", ""))
        except InvalidOperation:  # 정규식을 통과한 글은 여기 오지 않는다
            self.fail(line, column, "format", "수가 아니다", raw)
            return None
        if exact > numbers.MAX_AMOUNT:
            self.fail(line, column, "format", "수가 너무 크다", raw)
            return None
        if kind == "integer":
            if exact != exact.to_integral_value():
                self.fail(line, column, "format", "정수가 아니다", raw)
                return None
            return int(exact)
        value = numbers.rounded(exact, kind)
        if numbers.dec(value) != exact:
            self.rounded_count += 1
            if len(self.rounded) < MAX_REPORTED:
                self.rounded.append({"line": line, "column": column, "from": text, "to": value})
        return value

    def read(self, raw: str, line: int, column: str, kind: str, required: bool) -> object:
        text = raw.strip()
        if text == "":
            if required:
                self.fail(line, column, "required", "값이 비었다")
            return None
        if kind in ("money", "count", "integer"):
            return self._number(raw, line, column, kind)
        if kind == "text" and text.startswith(FORMULA_START):
            self.formula_like += 1  # 글로만 저장한다. CSV 로 내보낼 때는 앞에 ' 를 붙인다(exports._cell)
        if kind == "date":
            try:
                if _DATE.fullmatch(text) is None:
                    raise ValueError(text)
                return date.fromisoformat(text).isoformat()
            except ValueError:
                self.fail(line, column, "format", "YYYY-MM-DD 형식의 날짜가 아니다", raw, allowed=["YYYY-MM-DD"])
                return None
        if kind == "channel":
            code = self.channel_map.get(text, text)
            if code not in self.channels:
                self.fail(line, column, "vocab", "channel_vocab 계약의 /channels 에 없는 채널이다", text, allowed=self.channels,
                          contract="channel_vocab", vocab="/channels")
                return None
            return code
        if kind in CHOICES:
            if text not in CHOICES[kind]:
                self.fail(line, column, "format", f"{' 또는 '.join(CHOICES[kind])} 여야 한다", raw, allowed=list(CHOICES[kind]))
                return None
            return text
        return text


# ISO 4217 통화 코드. 금액 열의 이름에 이 가운데 하나가 낱말로 적혀 있으면 그 열이 밝힌 통화로 본다.
CURRENCY_CODES = frozenset("""
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNH CNY COP CRC
CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD
JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO
NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SYP SZL THB TJS TMT
TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XCG XOF XPF YER ZAR ZMW ZWG""".split())
_WORD = re.compile(r"[a-z]+")


def fold(name: str) -> str:
    """열 이름을 견주는 기준 하나: 호환 정규화(NFKC)와 대소문자 접기. 열을 찾을 때와 통화를 찾을 때 같은 것을 쓴다
    (전각 글자, 켈빈 기호 K 같은 호환 문자가 한쪽에서만 같은 글자로 읽히는 일이 없다)."""
    return unicodedata.normalize("NFKC", name).casefold()


def stated_currencies(name: str) -> list[str]:
    """열 이름이 밝힌 통화 코드들: `fold` 한 이름을 글자가 아닌 곳에서 끊은 낱말 가운데 통화 코드인 것.
    `Amount spent (KRW)`, `spend_krw`, `Cost USD` 를 알아본다. 기호(₩, $)나 붙여 쓴 이름(`spendKRW`)은 알아보지 못한다.
    보조 검사다: 통화의 보증은 요청의 `currency`(사용자의 확인)다(부록 I)."""
    return [word.upper() for word in _WORD.findall(fold(name)) if word.upper() in CURRENCY_CODES]


# ---- 종류별 검증 ----


def warn(kind: str, message: str, value: object = None) -> dict:
    return {"field": "/", "value": value, "kind": kind, "message": message, "allowed": [], "contract": None, "vocab": None}


def _check_two_group(rows: list[dict], cells: Cells) -> tuple[dict, list[dict]]:
    groups: dict[str, dict] = {}
    for row in rows:
        total = groups.setdefault(row["group"], {"users": 0, "conversions": 0})
        for key in ("users", "conversions"):
            total[key] += row[key] or 0
        if row["group"] == "test" and row["spend"] is None:
            cells.fail(row["line"], "spend", "required", "test 집단의 줄에는 spend 가 있어야 한다")
        if row["users"] == 0:
            cells.fail(row["line"], "users", "format", "대상 수는 1 이상이어야 한다", 0)
        elif row["conversions"] is not None and row["users"] is not None and row["conversions"] > row["users"]:
            cells.fail(row["line"], "conversions", "format", "전환이 대상 수보다 많다", row["conversions"])
    for group in CHOICES["group"]:
        if group not in groups:
            cells.fail(None, "group", "missing_group", f"{group} 집단의 줄이 없다", allowed=list(CHOICES["group"]))
    warnings = []
    if groups and min(total["conversions"] for total in groups.values()) < 100:
        warnings.append(warn("small_sample", "표본 부족: 집단당 전환이 100건 미만이다", min(t["conversions"] for t in groups.values())))
    return {"groups": groups}, warnings


def _check_geo(rows: list[dict], cells: Cells) -> tuple[dict, list[dict]]:
    geos: dict[str, dict] = {}
    for row in rows:
        geo = geos.setdefault(row["geo"], {"group": row["group"], "pre": set(), "post": set(), "line": row["line"], "split": False})
        if geo["group"] != row["group"]:
            geo["split"] = True
            cells.fail(row["line"], "group", "geo_in_two_groups", f"지역 {row['geo']} 가 두 집단에 속한다", row["group"])
        elif row["date"] in geo["pre"] or row["date"] in geo["post"]:
            cells.fail(row["line"], "date", "duplicate", f"지역 {row['geo']} 의 {row['date']} 줄이 두 번 있다", row["date"])
        else:
            geo[row["period"]].add(row["date"])
    for name, geo in geos.items():
        if geo["split"]:
            continue
        if not geo["pre"] or not geo["post"]:
            cells.fail(geo["line"], "period", "missing_period", f"지역 {name} 에 사전 또는 사후 기간의 줄이 없다")
        elif max(geo["pre"]) >= min(geo["post"]):
            cells.fail(geo["line"], "period", "period_order", f"지역 {name} 의 사전 기간이 사후 기간보다 뒤에 있다")
    counts = {group: sum(1 for geo in geos.values() if geo["group"] == group) for group in CHOICES["group"]}
    for group, count in counts.items():
        if count == 0:
            cells.fail(None, "group", "missing_group", f"{group} 집단의 지역이 없다", allowed=list(CHOICES["group"]))
    days = {period: len({day for geo in geos.values() for day in geo[period]}) for period in CHOICES["period"]}
    post = {group: sum(row["conversions"] for row in rows if row["group"] == group and row["period"] == "post") for group in counts}
    warnings = []
    if days["pre"] != days["post"] or any(len(geo["pre"]) != len(geo["post"]) for geo in geos.values()):
        warnings.append(warn("period_mismatch", "사전 기간과 사후 기간의 길이가 다르다", days["post"]))
    if min(post.values()) < 100:
        warnings.append(warn("small_sample", "표본 부족: 집단당 사후 기간의 전환이 100건 미만이다", min(post.values())))
    if min(counts.values()) < 4:
        warnings.append(warn("ci_unavailable", "집단당 지역이 4개 미만이다: 신뢰구간 산출 불가", min(counts.values())))
    return {"geos": counts, "days": days}, warnings


def _check_performance(rows: list[dict], cells: Cells) -> tuple[dict, list[dict]]:
    days = sorted({row["date"] for row in rows})
    return {"date_from": days[0], "date_to": days[-1], "channels": sorted({row["channel"] for row in rows})}, []


CHECKS = {"performance": _check_performance, "lift_two_group": _check_two_group, "lift_geo": _check_geo}
