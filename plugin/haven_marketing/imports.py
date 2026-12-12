"""CSV 가져오기(부록 F·I): 성과, 2집단 홀드아웃, 지역 전후 비교. 검증을 통과한 파일만 증거(`local_file`)로 저장한다.

CSV 는 믿을 수 없는 입력이다.
- 크기·줄·열·칸의 상한을 넘으면 읽지 않는다. UTF-8 과 BOM 이 있는 UTF-16 만 읽는다.
- 파일 이름은 기록으로만 남긴다. 저장하는 경로는 Haven 이 정한 이름뿐이다.
- 수는 정해진 모양만 수로 읽는다(부호, 지수, 수식은 수가 아니다). 글 칸은 글로만 다루고 모델에게 주지 않는다.
- 긴 소수는 거부하지 않고 부록 L 의 자릿수로 반올림해 쓴다. 올린 바이트는 `source.csv` 에 그대로 남고 반올림한 칸 수를 기록한다.
"""
from __future__ import annotations

import base64
import binascii
import codecs
import csv
import io
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .calc import numbers
from .calc.mix import MAX_ROWS  # 데이터 줄의 상한은 계산기 입력의 상한과 같다
from .contracts import artifact_types, store
from .evidence import store as evidence
from .state import projects
from .state.workspace import Ctx, StateError, Workspace

KINDS = ("performance", "lift_two_group", "lift_geo")
MAX_BYTES = 5 * 1024 * 1024
MAX_COLUMNS = 100
MAX_CELL_CHARS = 1_000
MAX_REPORTED = 100  # 응답에 싣는 오류·경고 줄의 상한(건수는 전부 센다)
PREVIEW_ROWS = 5
FORMULA_START = ("=", "+", "-", "@")  # 스프레드시트가 수식으로 읽는 칸의 첫 글자(부록 I (4))

# 표준 열(부록 I): 이름 → (형식, 필수). 형식: date, text, channel, money, count, integer, group, period
COLUMNS: dict[str, dict[str, tuple[str, bool]]] = {
    "performance": {"date": ("date", True), "channel": ("channel", True), "campaign": ("text", False), "spend": ("money", True),
                    "impressions": ("count", False), "clicks": ("count", False), "conversions": ("count", True),
                    "revenue": ("money", False)},
    "lift_two_group": {"group": ("group", True), "users": ("integer", True), "conversions": ("integer", True),
                       "revenue": ("money", False), "spend": ("money", False)},
    "lift_geo": {"date": ("date", True), "geo": ("text", True), "group": ("group", True), "period": ("period", True),
                 "conversions": ("integer", True), "spend": ("money", False), "revenue": ("money", False)},
}
_CHOICES = {"group": ("test", "control"), "period": ("pre", "post")}
_NUMBER = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")  # ASCII 숫자만(다른 문자 체계의 숫자는 수가 아니다)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PRESETS = Path(__file__).resolve().parent / "import_presets.json"


class ImportRefused(artifact_types.ContractViolation):
    """검증을 통과하지 못한 파일(422). violations: [{field, value, kind, message, allowed, contract, vocab, line, column}]."""


def presets() -> dict:
    """매체 내보내기의 열 이름 후보(표준 열 → 원본 열 이름들). 제안일 뿐이고 사용자가 매핑을 확인한다."""
    return json.loads(_PRESETS.read_text(encoding="utf-8"))["presets"]


def _problem(line: int | None, column: str | None, kind: str, message: str, value: object = None, **more) -> dict:
    return {"field": "/" + "/".join(str(part) for part in (line, column) if part is not None), "value": value, "kind": kind,
            "message": message, "allowed": [], "contract": None, "vocab": None, "line": line, "column": column, **more}


def _refuse(kind: str, message: str, column: str | None = None) -> ImportRefused:
    return ImportRefused([_problem(None, column, kind, message)])


# ---- 읽기 ----


def _decode(content_base64: object) -> tuple[bytes, str, str]:
    """본문을 바이트와 글로. 인코딩은 BOM 으로 가린다: UTF-8(BOM 있어도 없어도), UTF-16(BOM 있음)."""
    if not isinstance(content_base64, str) or not content_base64:
        raise ValueError("content_base64 가 비었다")
    if len(content_base64) > MAX_BYTES * 4 // 3 + 4:
        raise _refuse("too_large", f"파일이 {MAX_BYTES // (1024 * 1024)}MiB 를 넘는다")
    try:
        raw = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("content_base64 가 base64 가 아니다") from None
    if len(raw) > MAX_BYTES:
        raise _refuse("too_large", f"파일이 {MAX_BYTES // (1024 * 1024)}MiB 를 넘는다")
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        encoding = "utf-8-sig"
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        raise _refuse("encoding", "UTF-8 로 읽을 수 없다. UTF-8 CSV 로 저장해 다시 올린다") from None
    if "\x00" in text:
        raise _refuse("encoding", "글이 아닌 바이트(NUL)가 들어 있다")
    return raw, text, "utf-16" if encoding == "utf-16" else "utf-8"


def _read(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """첫 줄은 열 이름이다. 빈 줄은 건너뛴다. 줄 번호는 파일의 줄 번호(1부터)다."""
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    header: list[str] | None = None
    rows: list[tuple[int, list[str]]] = []
    try:
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue
            if len(cells) > MAX_COLUMNS:
                raise _refuse("too_large", f"{reader.line_num}번째 줄의 열이 {MAX_COLUMNS}개를 넘는다")
            if any(len(cell) > MAX_CELL_CHARS for cell in cells):
                raise _refuse("too_large", f"{reader.line_num}번째 줄에 {MAX_CELL_CHARS}자를 넘는 칸이 있다")
            if header is None:
                header = [cell.strip() for cell in cells]
                continue
            if len(rows) >= MAX_ROWS:
                raise _refuse("too_large", f"줄이 {MAX_ROWS}개를 넘는다")
            rows.append((reader.line_num, cells))
    except csv.Error as error:
        raise _refuse("format", f"CSV 로 읽을 수 없다({reader.line_num}번째 줄): {error}") from None
    if header is None or not rows:
        raise _refuse("format", "열 이름 줄과 데이터 줄이 하나 이상 있어야 한다")
    if len(set(header)) != len(header) or "" in header:
        raise _refuse("format", "열 이름이 비었거나 겹친다")
    return header, rows


def _mapping(kind: str, header: list[str], body: dict) -> dict[str, str]:
    """표준 열 → 원본 열. 요청의 매핑이 먼저고, 없는 것은 프리셋의 후보, 그다음은 표준 열과 같은 이름의 열이다."""
    given = body.get("mapping") or {}
    preset = body.get("preset")
    if not isinstance(given, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in given.items()):
        raise ValueError("mapping 은 { 표준 열: 원본 열 } 이어야 한다")
    if preset is not None and preset not in presets():
        raise ValueError(f"없는 프리셋: {preset!r} (쓸 수 있는 것: {', '.join(sorted(presets()))})")
    by_fold = {name.casefold(): name for name in header}
    candidates = presets()[preset]["columns"] if preset else {}
    mapping = {}
    for column in COLUMNS[kind]:
        if column in given:
            if given[column] not in header:
                raise ImportRefused([_problem(1, column, "missing_column", f"매핑한 원본 열이 파일에 없다: {given[column]}",
                                              given[column], allowed=header)])
            mapping[column] = given[column]
            continue
        for candidate in (*candidates.get(column, []), column):
            if candidate.casefold() in by_fold:
                mapping[column] = by_fold[candidate.casefold()]
                break
    unknown = sorted(set(given) - set(COLUMNS[kind]))
    if unknown:
        raise ValueError(f"{kind} 의 표준 열이 아니다: {', '.join(unknown)}")
    return mapping


# ---- 칸 ----


class _Cells:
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
            self.errors.append(_problem(line, column, kind, message, value, **more))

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
        if kind in _CHOICES:
            if text not in _CHOICES[kind]:
                self.fail(line, column, "format", f"{' 또는 '.join(_CHOICES[kind])} 여야 한다", raw, allowed=list(_CHOICES[kind]))
                return None
            return text
        return text


# ---- 종류별 검증 ----


def _warn(kind: str, message: str, value: object = None) -> dict:
    return {"field": "/", "value": value, "kind": kind, "message": message, "allowed": [], "contract": None, "vocab": None}


def _check_two_group(rows: list[dict], cells: _Cells) -> tuple[dict, list[dict]]:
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
    for group in _CHOICES["group"]:
        if group not in groups:
            cells.fail(None, "group", "missing_group", f"{group} 집단의 줄이 없다", allowed=list(_CHOICES["group"]))
    warnings = []
    if groups and min(total["conversions"] for total in groups.values()) < 100:
        warnings.append(_warn("small_sample", "표본 부족: 집단당 전환이 100건 미만이다", min(t["conversions"] for t in groups.values())))
    return {"groups": groups}, warnings


def _check_geo(rows: list[dict], cells: _Cells) -> tuple[dict, list[dict]]:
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
    counts = {group: sum(1 for geo in geos.values() if geo["group"] == group) for group in _CHOICES["group"]}
    for group, count in counts.items():
        if count == 0:
            cells.fail(None, "group", "missing_group", f"{group} 집단의 지역이 없다", allowed=list(_CHOICES["group"]))
    days = {period: len({day for geo in geos.values() for day in geo[period]}) for period in _CHOICES["period"]}
    post = {group: sum(row["conversions"] for row in rows if row["group"] == group and row["period"] == "post") for group in counts}
    warnings = []
    if days["pre"] != days["post"] or any(len(geo["pre"]) != len(geo["post"]) for geo in geos.values()):
        warnings.append(_warn("period_mismatch", "사전 기간과 사후 기간의 길이가 다르다", days["post"]))
    if min(post.values()) < 100:
        warnings.append(_warn("small_sample", "표본 부족: 집단당 사후 기간의 전환이 100건 미만이다", min(post.values())))
    if min(counts.values()) < 4:
        warnings.append(_warn("ci_unavailable", "집단당 지역이 4개 미만이다: 신뢰구간 산출 불가", min(counts.values())))
    return {"geos": counts, "days": days}, warnings


def _check_performance(rows: list[dict], cells: _Cells) -> tuple[dict, list[dict]]:
    days = sorted({row["date"] for row in rows})
    return {"date_from": days[0], "date_to": days[-1], "channels": sorted({row["channel"] for row in rows})}, []


_CHECKS = {"performance": _check_performance, "lift_two_group": _check_two_group, "lift_geo": _check_geo}


# ---- 진입점 ----


def _file_name(name: object) -> str:
    """기록에 남길 파일 이름: 폴더 부분과 제어 문자를 떼고 200자까지."""
    if not isinstance(name, str):
        raise ValueError("file_name 이 없다")
    leaf = re.split(r"[\\/]", name)[-1]
    cleaned = "".join(char for char in leaf if char.isprintable()).strip()[:200]
    return cleaned or "upload.csv"


def run(project: str, body: dict, ctx: Ctx) -> dict:
    """파일 하나를 검증한다. `dry_run` 이 아니고 오류가 없으면 증거로 저장한다.
    오류가 있으면 줄 번호·열·사유와 함께 ImportRefused(422)."""
    projects.load(project)
    kind = body.get("kind")
    if kind not in KINDS:
        raise ValueError(f"kind 는 {', '.join(KINDS)} 가운데 하나다: {kind!r}")
    file_name = _file_name(body.get("file_name"))
    raw, text, encoding = _decode(body.get("content_base64"))
    header, lines = _read(text)
    mapping = _mapping(kind, header, body)
    constants = body.get("constants") or (presets()[body["preset"]]["constants"] if body.get("preset") else {})
    channel_map = body.get("channel_map") or {}
    if not isinstance(constants, dict) or not isinstance(channel_map, dict) or not all(
            isinstance(value, str) for value in (*constants.values(), *channel_map.values())):
        raise ValueError("constants 와 channel_map 은 값이 문자열인 객체여야 한다")
    if kind != "performance":
        constants = {}
    if set(constants) - {"channel"}:
        raise ValueError("constants 는 성과 CSV 의 channel 하나만 정할 수 있다")

    channels = sorted(store.load(project).get("channel_vocab")["channels"])
    cells = _Cells(channels, channel_map)
    spec = COLUMNS[kind]
    missing = [column for column, (_, required) in spec.items() if required and column not in mapping and column not in constants]
    unmapped = [name for name in header if name not in mapping.values()]
    if missing and body.get("dry_run"):
        # 프리셋이나 열 이름이 맞지 않은 것은 오류가 아니다: 매핑 화면이 채울 것을 돌려준다(줄은 아직 읽지 않는다).
        return {"kind": kind, "file_name": file_name, "bytes": len(raw), "encoding": encoding, "columns": header, "mapping": mapping,
                "constants": constants, "channel_map": channel_map, "rows": len(lines), "rounded": 0, "warnings": [], "summary": {},
                "rounded_cells": [], "dry_run": True, "unmapped": unmapped, "missing": missing, "preview": [], "evidence_id": None,
                "level": None, "events": []}
    for column in missing:
        cells.fail(1, column, "missing_column", f"필수 열이 없다: {column}. 원본 열을 이 표준 열에 매핑한다", allowed=header)
    position = {column: header.index(source) for column, source in mapping.items()}
    rows = []
    for line, values in lines:
        if len(values) != len(header):
            cells.fail(line, None, "format", f"칸이 {len(values)}개다(열 이름은 {len(header)}개)")
            continue
        row = {"line": line}
        for column, (form, required) in spec.items():
            if column in constants:
                row[column] = cells.read(constants[column], line, column, form, required)
            elif column in position:
                row[column] = cells.read(values[position[column]], line, column, form, required)
            else:
                row[column] = None
        rows.append(row)
    summary, warnings = ({}, []) if cells.error_count else _CHECKS[kind](rows, cells)
    if cells.error_count:
        raise ImportRefused(cells.errors)
    if cells.rounded_count:
        warnings.append(_warn("rounded", f"자릿수를 넘는 수 {cells.rounded_count}칸을 반올림해 읽었다(원본은 그대로 저장한다)", cells.rounded_count))
    if cells.formula_like:
        warnings.append(_warn("formula_like", f"수식처럼 시작하는 글이 {cells.formula_like}칸 있다. 글로만 저장한다", cells.formula_like))

    details = {"kind": kind, "file_name": file_name, "bytes": len(raw), "encoding": encoding, "columns": header, "mapping": mapping,
               "constants": constants, "channel_map": channel_map, "rows": len(rows), "rounded": cells.rounded_count,
               "warnings": warnings, "summary": summary}  # 수는 정수뿐이다(증거의 해시에 든다)
    reply = {**details, "rounded_cells": cells.rounded, "dry_run": bool(body.get("dry_run")), "unmapped": unmapped, "missing": [],
             "preview": rows[:PREVIEW_ROWS], "evidence_id": None, "level": None, "events": []}
    if reply["dry_run"]:
        return reply
    saved = evidence.save_import(project, ctx, file_name=file_name, source=raw, details=details,
                                 table={"kind": kind, "columns": list(spec), "rows": rows, "rounded_cells": cells.rounded})
    return {**reply, "evidence_id": saved["evidence_id"], "level": saved["level"], "events": saved["events"]}


def describe() -> dict:
    """가져오기 화면이 그릴 것: 종류별 표준 열, 프리셋, 상한."""
    return {
        "columns": {kind: [{"name": name, "type": form, "required": required} for name, (form, required) in spec.items()]
                    for kind, spec in COLUMNS.items()},
        "presets": [{"id": name, "title": preset["title"], "verified": preset["verified"]} for name, preset in presets().items()],
        "limits": {"bytes": MAX_BYTES, "rows": MAX_ROWS, "columns": MAX_COLUMNS, "cell_chars": MAX_CELL_CHARS},
    }


def list_all(project: str) -> list[dict]:
    """그 프로젝트가 가져온 파일들(읽은 순서)."""
    found = []
    for row in evidence.list_all(project):
        if row["source_type"] != "local_file":
            continue
        details = evidence.get(project, row["id"])["meta"].get("import") or {}
        found.append({"evidence_id": row["id"], "level": row["level"], "captured_at": row["captured_at"],
                      **{key: details.get(key) for key in ("kind", "file_name", "rows", "bytes", "rounded", "warnings", "summary")}})
    return found


def table(project: str, evidence_id: str, kind: str | None = None) -> dict:
    """가져온 표(`table.json`). 파일이 저장한 뒤 바뀐 증거와 다른 종류의 표는 쓰지 않는다."""
    with Workspace(project).read() as db:
        found = evidence.for_check(db, project, evidence_id)
    if found is None or found["source_type"] != "local_file":
        raise StateError(f"없는 가져오기: {evidence_id}")
    if found["table"] is None:
        raise StateError(f"가져온 파일 {evidence_id} 가 저장한 뒤에 바뀌어 쓸 수 없다")
    if kind is not None and found["table"]["kind"] != kind:
        raise StateError(f"{evidence_id} 는 {found['table']['kind']} 파일이다({kind} 가 아니다)")
    return found["table"]


# ---- 표 → 계산기 입력 (저장 검사와 플레이북이 같은 함수로 줄을 고른다) ----


def performance_rows(found: dict, selector: dict | None = None) -> list[dict]:
    """`mix.actuals` 에 넣을 줄. 선택자 `{ channel?, date_from?, date_to? }` 로 고른다."""
    selector = selector or {}
    rows = []
    for row in found["rows"]:
        if selector.get("channel") not in (None, row["channel"]):
            continue
        if (selector.get("date_from") or row["date"]) > row["date"] or (selector.get("date_to") or row["date"]) < row["date"]:
            continue
        rows.append({key: row[key] for key in ("channel", "spend", "impressions", "clicks", "conversions", "revenue")})
    return rows


def two_group_input(found: dict) -> dict:
    """`lift.two_group` 의 두 집단: 집단별로 줄을 더한다. 매출·지출이 빈 줄이 있는 집단은 그 값이 없다."""
    groups: dict[str, dict] = {}
    for row in found["rows"]:
        total = groups.setdefault(row["group"], {"users": 0, "conversions": 0, "revenue": Decimal(0), "spend": Decimal(0)})
        total["users"] += row["users"]
        total["conversions"] += row["conversions"]
        for key in ("revenue", "spend"):
            total[key] = None if row[key] is None or total[key] is None else total[key] + numbers.dec(row[key])
    money = {name: {key: None if total[key] is None else numbers.rounded(total[key], "money") for key in ("revenue", "spend")}
             for name, total in groups.items()}
    return {"test": {"users": groups["test"]["users"], "conversions": groups["test"]["conversions"], **money["test"]},
            "control": {"users": groups["control"]["users"], "conversions": groups["control"]["conversions"],
                        "revenue": money["control"]["revenue"]}}


def geo_rows(found: dict) -> list[dict]:
    """`lift.geo_did` 에 넣을 줄."""
    return [{key: row[key] for key in ("date", "geo", "group", "period", "conversions", "spend", "revenue")} for row in found["rows"]]
