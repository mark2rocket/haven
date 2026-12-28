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
from pathlib import Path

from .calc.mix import MAX_ROWS  # 데이터 줄의 상한은 계산기 입력의 상한과 같다
from .contracts import artifact_types, store
from .evidence import store as evidence
from .import_checks import CHECKS, Cells, fold, problem, stated_currencies, warn
from .state import layout, log, projects
from .state.workspace import Ctx, StateError, Workspace

KINDS = ("performance", "lift_two_group", "lift_geo")
MAX_BYTES = 5 * 1024 * 1024
MAX_COLUMNS = 100
MAX_CELL_CHARS = 1_000
PREVIEW_ROWS = 5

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
_PRESETS = Path(__file__).resolve().parent / "import_presets.json"


class ImportRefused(artifact_types.ContractViolation):
    """검증을 통과하지 못한 파일(422). violations: [{field, value, kind, message, allowed, contract, vocab, line, column}]."""


def presets() -> dict:
    """매체 내보내기의 열 이름 후보(표준 열 → 원본 열 이름들). 제안일 뿐이고 사용자가 매핑을 확인한다."""
    return json.loads(_PRESETS.read_text(encoding="utf-8"))["presets"]


def _refuse(kind: str, message: str, column: str | None = None) -> ImportRefused:
    return ImportRefused([problem(None, column, kind, message)])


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


def _texts(body: dict, key: str) -> dict[str, str]:
    """요청의 `{ 글: 글 }` 옵션. 없으면 빈 객체다."""
    given = body.get(key)
    if given is None:
        return {}
    if not isinstance(given, dict) or not all(isinstance(name, str) and isinstance(value, str) for name, value in given.items()):
        raise ValueError(f"{key} 는 값이 문자열인 객체여야 한다")
    return given


def _options(kind: str, body: dict) -> dict:
    """요청의 옵션을 타입까지 확인해 읽는다. 사용자가 정한 것(mapping, constants)이 프리셋보다 먼저다:
    요청의 constants 는 비어 있어도 프리셋의 상수를 대신한다. 프리셋의 상수(`preset_constants`)는 파일에 그 열이 없을 때만 쓴다."""
    preset, dry_run = body.get("preset"), body.get("dry_run", False)
    if preset is not None and (not isinstance(preset, str) or preset not in presets()):
        raise ValueError(f"없는 프리셋(preset): {preset!r} (쓸 수 있는 것: {', '.join(sorted(presets()))})")
    if not isinstance(dry_run, bool):
        raise ValueError("dry_run 은 true 또는 false 다")
    mapping, channel_map = _texts(body, "mapping"), _texts(body, "channel_map")
    unknown = sorted(set(mapping) - set(COLUMNS[kind]))
    if unknown:
        raise ValueError(f"{kind} 의 표준 열이 아니다: {', '.join(unknown)}")
    constants, preset_constants = None, {}
    if body.get("constants") is not None:
        constants = _texts(body, "constants") if kind == "performance" else {}
        both = sorted(set(constants) & set(mapping))
        if both:
            raise ValueError(f"mapping 과 constants 가 같은 열을 정한다: {', '.join(both)}")
        if set(constants) - {"channel"}:
            raise ValueError("constants 는 성과 CSV 의 channel 하나만 정할 수 있다")
    elif preset and kind == "performance":
        preset_constants = presets()[preset]["constants"]
    confirmed = body.get("currency")
    if not isinstance(confirmed, str) or re.fullmatch(r"[A-Z]{3}", confirmed) is None:
        # 통화의 보증은 사용자의 확인이다(부록 I): 매핑 화면에서 확인한 그 파일의 금액 통화를 요청마다 받는다.
        raise ValueError("currency 가 없다: 이 파일의 금액이 어느 통화인지 사용자가 확인한 ISO 4217 코드(대문자 세 글자)를 준다")
    return {"preset": preset, "dry_run": dry_run, "mapping": mapping, "constants": constants, "preset_constants": preset_constants,
            "channel_map": channel_map, "currency": confirmed}


def _mapping(kind: str, header: list[str], given: dict[str, str], preset: str | None) -> tuple[dict[str, str], dict[str, list[str]]]:
    """(표준 열 → 원본 열, 고르지 못한 표준 열 → 그 후보들). 요청의 매핑이 먼저다. 없는 것은 프리셋의 후보 이름들과 표준 열의 이름으로
    찾는다(`fold`: 호환 정규화와 대소문자 무시). 그렇게 찾은 원본 열이 하나일 때만 고른다: 둘 이상이면(`spend` 와 `Spend`, `Results` 와 `Purchases`)
    없는 열이 아니라 사용자가 정할 열이다."""
    candidates = presets()[preset]["columns"] if preset else {}
    mapping, unclear = {}, {}
    for column in COLUMNS[kind]:
        if column in given:
            if given[column] not in header:
                raise ImportRefused([problem(1, column, "missing_column", f"매핑한 원본 열이 파일에 없다: {given[column]}",
                                              given[column], allowed=header)])
            mapping[column] = given[column]
            continue
        wanted = {fold(name) for name in (*candidates.get(column, []), column)}
        found = [name for name in header if fold(name) in wanted]
        if len(found) == 1:
            mapping[column] = found[0]
        elif found:
            unclear[column] = found
    return mapping, unclear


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
    currency = projects.load(project)["currency"]  # 금액 열은 프로젝트 통화다(부록 I). 표에 적어 둔다
    kind = body.get("kind")
    if kind not in KINDS:
        raise ValueError(f"kind 는 {', '.join(KINDS)} 가운데 하나다: {kind!r}")
    file_name = _file_name(body.get("file_name"))
    raw, text, encoding = _decode(body.get("content_base64"))
    options = _options(kind, body)
    channel_map, dry_run = options["channel_map"], options["dry_run"]
    if options["currency"] != currency:  # 환산하지 않는다. 미리보기도 같다
        raise ImportRefused([problem(None, None, "currency_mismatch", f"이 파일의 통화({options['currency']})가 프로젝트의 통화({currency})와"
                                     " 다르다. 금액을 환산하지 않는다: 프로젝트 통화의 파일을 올린다", options["currency"],
                                     allowed=[currency], field="/currency")])
    header, lines = _read(text)
    mapping, unclear = _mapping(kind, header, options["mapping"], options["preset"])
    if options["constants"] is not None:  # 사용자가 정한 상수: 파일의 같은 열보다 먼저다
        constants = options["constants"]
        mapping = {column: source for column, source in mapping.items() if column not in constants}
        unclear = {column: found for column, found in unclear.items() if column not in constants}
    else:  # 프리셋의 상수: 파일에 그 열이 있으면(고르지 못한 열도 있는 열이다) 쓰지 않는다. 다른 채널의 줄을 프리셋의 채널로 덮지 않는다
        constants = {column: value for column, value in options["preset_constants"].items()
                     if column not in mapping and column not in unclear}

    channels = sorted(store.load(project).get("channel_vocab")["channels"])
    cells = Cells(channels, channel_map)
    spec = COLUMNS[kind]
    for column, source in mapping.items():
        # 보조 검사: 금액 열의 이름이 다른 통화를 밝히면 사용자의 확인과 어긋난다. 읽지 않는다(찾은 열, 매핑한 열, 미리보기가 같다).
        other = [code for code in stated_currencies(source) if code != currency] if spec[column][0] == "money" else []
        if other:
            cells.fail(1, column, "currency_mismatch", f"열 이름이 밝힌 통화({', '.join(other)})가 프로젝트의 통화({currency})와 다르다."
                       " 금액을 환산하지 않는다: 프로젝트 통화의 파일을 올린다", source, allowed=[currency])
    # 매핑이 더 필요한 표준 열: 없는 필수 열과, 후보가 여럿이라 고르지 못한 열(필수가 아니어도 조용히 빼지 않는다)
    missing = [column for column, (_, required) in spec.items()
               if column in unclear or (required and column not in mapping and column not in constants)]
    unmapped = [name for name in header if name not in mapping.values()]
    if missing and dry_run and not cells.error_count:
        # 프리셋이나 열 이름이 맞지 않은 것은 오류가 아니다: 매핑 화면이 채울 것을 돌려준다(줄은 아직 읽지 않는다).
        return {"kind": kind, "file_name": file_name, "bytes": len(raw), "encoding": encoding, "columns": header, "mapping": mapping,
                "constants": constants, "channel_map": channel_map, "currency": currency, "rows": len(lines), "rounded": 0,
                "warnings": [], "summary": {},
                "rounded_cells": [], "dry_run": True, "unmapped": unmapped, "missing": missing, "preview": [], "evidence_id": None,
                "level": None, "events": []}
    for column in missing:
        if column in unclear:
            cells.fail(1, column, "ambiguous_column", f"이 표준 열일 수 있는 원본 열이 여럿이다: {', '.join(unclear[column])}."
                       " 어느 열인지 매핑으로 정한다", allowed=unclear[column])
        else:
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
    summary, warnings = ({}, []) if cells.error_count else CHECKS[kind](rows, cells)
    if cells.error_count:
        raise ImportRefused(cells.errors)
    if cells.rounded_count:
        warnings.append(warn("rounded", f"자릿수를 넘는 수 {cells.rounded_count}칸을 반올림해 읽었다(원본은 그대로 저장한다)", cells.rounded_count))
    if cells.formula_like:
        warnings.append(warn("formula_like", f"수식처럼 시작하는 글이 {cells.formula_like}칸 있다. 글로만 저장한다", cells.formula_like))

    details = {"kind": kind, "file_name": file_name, "bytes": len(raw), "encoding": encoding, "columns": header, "mapping": mapping,
               "constants": constants, "channel_map": channel_map, "currency": currency, "rows": len(rows),
               "rounded": cells.rounded_count, "warnings": warnings, "summary": summary}  # 수는 정수뿐이다(증거의 해시에 든다)
    reply = {**details, "rounded_cells": cells.rounded, "dry_run": dry_run, "unmapped": unmapped, "missing": [],
             "preview": rows[:PREVIEW_ROWS], "evidence_id": None, "level": None, "events": []}
    if reply["dry_run"]:
        return reply
    saved = evidence.save_import(project, ctx, file_name=file_name, source=raw, details=details,
                                 table={"kind": kind, "currency": currency, "columns": list(spec), "rows": rows,
                                        "rounded_cells": cells.rounded})
    return {**reply, "evidence_id": saved["evidence_id"], "level": saved["level"], "events": saved["events"]}


def describe() -> dict:
    """가져오기 화면이 그릴 것: 종류별 표준 열, 프리셋, 상한."""
    return {
        "columns": {kind: [{"name": name, "type": form, "required": required} for name, (form, required) in spec.items()]
                    for kind, spec in COLUMNS.items()},
        "presets": [{"id": name, "title": preset["title"], "verified": preset["verified"]} for name, preset in presets().items()],
        "limits": {"bytes": MAX_BYTES, "rows": MAX_ROWS, "columns": MAX_COLUMNS, "cell_chars": MAX_CELL_CHARS},
    }


def excluded_ids(project: str) -> set[str]:
    """감사 로그의 마지막 선택이 현재 표시다. 증거와 색인에는 쓰지 않는다."""
    lines, _ = log.read_from(layout.state_log_file(project), 0, 0)
    excluded = set()
    for line in lines:
        if line["action"] == "import.excluded":
            excluded.add(line["target"]["id"])
        elif line["action"] == "import.restored":
            excluded.discard(line["target"]["id"])
    return excluded


def set_excluded(project: str, evidence_id: str, excluded: bool, ctx: Ctx) -> dict:
    if ctx.actor != "user":
        raise StateError("가져온 성과 파일은 사용자만 빼거나 다시 넣을 수 있습니다.")
    with Workspace(project).write(ctx) as tx:
        row = evidence.row_in(tx.db, project, layout.check_id(evidence_id, "증거 ID"))
        if row is None:
            raise StateError(f"없는 가져오기: {evidence_id}")
        if row["source_type"] != "local_file" or row["source_uri"] != "import:performance":
            raise StateError("가져온 성과 CSV만 빼거나 다시 넣을 수 있습니다.")
        if (evidence_id in excluded_ids(project)) != excluded:
            tx.emit("import.excluded" if excluded else "import.restored", {"kind": "evidence", "id": evidence_id})
    return {"evidence_id": evidence_id, "excluded": excluded}


def list_all(project: str) -> list[dict]:
    """그 프로젝트가 가져온 파일들(읽은 순서)."""
    found = []
    excluded = excluded_ids(project)
    for row in evidence.list_all(project):
        if row["source_type"] != "local_file":
            continue
        details = evidence.get(project, row["id"])["meta"].get("import") or {}
        found.append({"evidence_id": row["id"], "excluded": row["id"] in excluded, "level": row["level"], "captured_at": row["captured_at"],
                      **{key: details.get(key) for key in ("kind", "file_name", "currency", "rows", "bytes", "rounded", "warnings",
                                                           "summary")}})
    return found


def table(project: str, evidence_id: str, kind: str | None = None) -> dict:
    """가져온 표(`table.json`). 파일이 저장한 뒤 바뀐 증거와 다른 종류의 표는 쓰지 않는다.
    표에서 계산기 입력을 만드는 것은 `contracts/recalc.py` 다(플레이북과 저장 검사가 같은 함수를 쓴다)."""
    with Workspace(project).read() as db:
        found = evidence.for_check(db, project, evidence_id)
    if found is None or found["source_type"] != "local_file":
        raise StateError(f"없는 가져오기: {evidence_id}")
    if found["table"] is None:
        raise StateError(f"가져온 파일 {evidence_id} 가 저장한 뒤에 바뀌어 쓸 수 없다")
    if kind is not None and found["table"]["kind"] != kind:
        raise StateError(f"{evidence_id} 는 {found['table']['kind']} 파일이다({kind} 가 아니다)")
    return found["table"]
