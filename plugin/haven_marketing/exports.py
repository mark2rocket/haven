"""내보내기(부록 F·I): 산출물 버전을 CSV 나 HTML 파일로 `workspaces/<slug>/exports/` 에 쓴다. 게이트 없이 된다(PRD §7).

CSV 는 표 산출물(네이밍 표, UTM 표)만 된다. HTML 은 모든 유형이 된다.
"""
from __future__ import annotations

import csv
import errno
import html
import io
import re
from datetime import datetime

from . import enums
from .calc import numbers
from .calc.evidence import literal_text
from .contracts import performance_summary, rules
from .evidence import store as evidence
from .state import layout, versions
from .state.atomic import atomic_write
from .state.workspace import Ctx, StateError, Workspace, guard_path, read_regular

FORMATS = ("csv", "html")
BASIC_NOTICE = "기본 검사만 했습니다(틀의 항목, 출처가 실제로 연 페이지인지). 내용과 숫자는 검증되지 않았습니다."
WITHHELD_QUOTE = "(로그인 세션으로 읽은 증거의 인용구라 내보내지 않는다)"
WITHHELD_TASK_TEXT = "로그인 자료를 보호하기 위해 이 글을 가렸습니다."
_MIN_FRAGMENT = 16
_UTM_COLUMNS = ("landing_url", *rules.UTM_PARAMS, "final_url", "creative_code")
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


class UnreadableLoginSource(StateError):
    """원문 대조를 못 해 사본을 만들 수 없는 경우."""


def _cell(value: object) -> str:
    """CSV 칸. 스프레드시트가 수식으로 읽을 수 있는 글은 앞에 ' 를 붙인다."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(_FORMULA_START) else text


def table(artifact_type: str, data: dict) -> tuple[list[str], list[list[object]]]:
    """표 산출물의 열과 줄(부록 I의 내보내기 스키마)."""
    rows = data.get("rows") or []
    if artifact_type == "naming_table":
        tokens = sorted({token for row in rows for token in row["tokens"]})
        if "level" in tokens or "name" in tokens:
            raise StateError("네이밍 표의 예약 열과 토큰이 겹친다")
        if "creative_code" not in tokens:
            tokens.append("creative_code")
        values = []
        for row in rows:
            code = row.get("creative_code")
            if code is None:
                code = row["tokens"].get("creative_code")
            if row["tokens"].get("creative_code", code) != code:
                raise StateError("네이밍 표의 소재 코드와 연결 키가 다르다")
            cells = {**row["tokens"], "creative_code": code}
            values.append([row["level"], row["name"], *(cells.get(token) for token in tokens)])
        return ["level", "name", *tokens], values
    if artifact_type == "utm_table":
        return list(_UTM_COLUMNS), [[row.get(column) for column in _UTM_COLUMNS] for row in rows]
    if artifact_type == "custom_result":
        raise StateError("내 작업 결과는 표가 아닙니다. HTML로 내보내 주세요.")
    raise StateError(f"{artifact_type} 유형은 CSV 로 내보낼 수 없다 (HTML 로 내보낸다)")


def csv_bytes(artifact_type: str, data: dict) -> bytes:
    columns, rows = table(artifact_type, data)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    writer.writerows([[_cell(value) for value in row] for row in rows])
    return buffer.getvalue().encode("utf-8-sig")  # BOM: 엑셀이 한글을 깨지 않게


def _windows(text):
    # 앞뒤에 말을 덧붙이거나 문장 일부만 옮겨도 최소 길이만큼 연속해서 겹치면 찾는다.
    for start in range(len(text) - _MIN_FRAGMENT + 1):
        if text[start] == " ":
            continue
        end = start + _MIN_FRAGMENT
        if text[end - 1] == " ":
            end += 1  # 공백 하나로 줄인 글이므로 그 다음 글자까지 대조한다.
        yield text[start:end]


def _fragments(text):
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?。！？])\s+", line):
            yield from _windows(literal_text(sentence))


def _login_fragments(values, originals):
    """긴 페이지 전부를 색인하지 않고 결과에 실제로 들어간 조각만 남긴다."""
    if not originals:
        return set()
    candidates = {part for value in values for part in _windows(literal_text(value))}
    return candidates.intersection(part for text in originals for part in _fragments(text))


def source_labels(project: str, zone=None) -> dict[str, str]:
    labels = {}
    for page in evidence.list_all(project):
        label = f"{page['title'] or '제목 없음'} · {page['source_uri']}"
        if zone is not None:
            date = datetime.fromisoformat(page["captured_at"]).astimezone(zone).date()
            label += f" · 읽은 날 {date}"
        labels[page["id"]] = label
    return labels


def custom_copy(project: str, data: dict, *, labels: dict[str, str], login_pages: set[str], material_quotes: set[str],
                comment: str | None = None) -> tuple[dict, str | None]:
    """해당 판을 만든 실행의 로그인 원문과 읽을 자료의 인용구만 본문·검수 의견과 대조한다."""
    hidden = set()
    sources = []
    for ref in data["sources"]:
        key = ref["evidence_id"]
        if key not in labels or key in login_pages:
            hidden.add(ref["section"])
        sources.append(f"{ref['section']} · {labels.get(key, '기록 없음')}")

    originals = set(material_quotes)
    for key in login_pages:
        try:
            saved = evidence.get(project, key)
        except (OSError, StateError):
            saved = None
        if not saved or not saved["intact"] or saved["text"] is None:
            raise UnreadableLoginSource("로그인 페이지의 원문을 확인할 수 없습니다. 저장된 자료를 확인한 뒤 다시 시도해 주세요.")
        originals.add(saved["text"])

    bodies = [s["body"] for s in data["sections"] if s["title"] not in hidden]
    if comment:
        bodies.append(comment)
    matches = _login_fragments(bodies, originals)

    def redact(value):
        if matches and not matches.isdisjoint(_windows(literal_text(value))):
            return WITHHELD_TASK_TEXT
        return value

    sections = [{"title": s["title"], "body": WITHHELD_TASK_TEXT if s["title"] in hidden else redact(s["body"])}
                for s in data["sections"]]
    return {"sections": sections, "sources": sources}, redact(comment) if comment else comment


def without_sensitive(project: str, data, *, withheld: set[str] | None = None):
    """로그인 증거의 인용구와 그 안에서 그대로 옮긴 주장을 가린다(부록 K)."""
    pages = {row["id"]: row for row in evidence.list_all(project)}
    sensitive = {key for key, row in pages.items() if row["sensitive"]}

    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if not isinstance(value, dict):
            return value
        cleaned = {key: clean(item) for key, item in value.items()}
        cited = value.get("evidence_ids")
        if "quote" in value and isinstance(cited, list) and sensitive.intersection(item for item in cited if isinstance(item, str)):
            cleaned["quote"] = WITHHELD_QUOTE
            text, quote = value.get("text"), value["quote"]
            if withheld is not None and isinstance(quote, str) and literal_text(quote):
                withheld.add(quote)  # 내 작업에서 줄 경계를 대조할 때까지 보존한다.
            if isinstance(text, str) and isinstance(quote, str) and literal_text(text) in literal_text(quote):
                cleaned["text"] = WITHHELD_QUOTE
        return cleaned

    return clean(data) if sensitive else data


def redact_quotes(value, quotes: set[str], sources: dict[str, str] | None = None):
    """로그인 원문이나 가린 글이 섞이면 그 글 전체를 가린다."""
    if not quotes and sources is None:
        return value
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "evidence_ids" and sources is not None:
                item = [sources.get(eid, "기록 없음") for eid in item]
            result[key] = redact_quotes(item, quotes, sources)
        return result
    if isinstance(value, list):
        return [redact_quotes(item, quotes, sources) for item in value]
    if isinstance(value, str):
        plain = literal_text(value)
        if any(quote in plain for quote in quotes):
            return WITHHELD_QUOTE
    return value


def _material_quotes(workspace: Workspace, found: dict) -> set[str]:
    # 작성 뒤 리서치가 갱신되거나 보관돼도 해당 판을 읽는다.
    quotes = set()
    for pointer, digest in found["deps_hash_map"].items():
        aid = pointer.partition("#")[0]
        for item in versions.list_versions(workspace, aid):
            if item["type"] == "research" and item["content_hash"] == digest:
                source = versions.read_data(workspace, aid, item["version"])
                without_sensitive(workspace.project, source, withheld=quotes)
                break
    return quotes


def _html_value(value: object) -> str:
    if isinstance(value, dict):
        items = "".join(f"<dt>{html.escape(str(key))}</dt><dd>{_html_value(item)}</dd>" for key, item in value.items())
        return f"<dl>{items}</dl>"
    if isinstance(value, list):
        return "<ul>" + "".join(f"<li>{_html_value(item)}</li>" for item in value) + "</ul>"
    if isinstance(value, float):
        return f"{numbers.dec(value):f}"  # 필드의 십진값 그대로(작은 비율을 지수 표기로 적지 않는다)
    return html.escape("" if value is None else str(value))


def _html(found: dict, data: dict) -> bytes:
    if found["type"] == "custom_result":
        body = "".join(f"<h2>{html.escape(s['title'])}</h2><p style='white-space:pre-wrap'>{html.escape(s['body'])}</p>"
                       for s in data["sections"])
        body += "<h2>출처</h2>" + _html_value(data["sources"] or ["없음"])
    elif found["type"] in ("naming_table", "utm_table"):
        columns, rows = table(found["type"], data)
        head = "".join(f"<th>{html.escape(column)}</th>" for column in columns)
        body_rows = "".join("<tr>" + "".join(f"<td>{_html_value(value)}</td>" for value in row) + "</tr>" for row in rows)
        body = f"<table><thead><tr>{head}</tr></thead><tbody>{body_rows}</tbody></table>"
    else:
        shown = {key: value for key, value in data.items() if key not in ("schema_version", "playbook_version", "contract_versions")}
        if found["type"] == "performance_summary":
            unused = shown.pop("unused_files")
            if unused:
                shown["쓰지 않은 파일"] = [f"{item['file_name']} · {performance_summary.UNUSED_REASONS[item['reason']]}"
                                        for item in unused]
            body = f"<p>{performance_summary.NOTICE}</p>" + _html_value(shown)
        else:
            body = _html_value(shown)
    title = html.escape(f"{found['title']} v{found['version']}")
    if found["type"] == "custom_result":
        meta = BASIC_NOTICE
    else:
        meta = html.escape(f"{found['type']} · {found['artifact_id']} · {found['status']} · {found['content_hash'][:12]}")
    page = (
        f'<!doctype html>\n<html lang="ko"><head><meta charset="utf-8"><title>{title}</title>'
        "<style>body{font-family:sans-serif;margin:2rem}table{border-collapse:collapse}th,td{border:1px solid #ccc;"
        "padding:.3rem .6rem;text-align:left}dt{font-weight:600}dd{margin:0 0 .5rem 1rem}</style></head>"
        f"<body><h1>{title}</h1><p>{meta}</p>{body}</body></html>\n"
    )
    return page.encode("utf-8")


def export(project: str, artifact_id: str, ctx: Ctx, *, version: int | None = None, format: str = "csv") -> dict:
    """버전 하나를 파일로 쓴다. version 을 주지 않으면 유효 버전이다. 같은 버전·형식은 같은 파일을 덮어쓴다."""
    if format not in FORMATS:
        raise StateError(f"없는 내보내기 형식: {format} (쓸 수 있는 것: {', '.join(FORMATS)})")
    workspace = Workspace(project)
    found = versions.get(workspace, artifact_id, version)
    if found["type"] not in enums.values("artifact_type"):
        raise StateError("내보낼 수 없는 산출물 유형입니다.")
    data = versions.read_data(workspace, artifact_id, found["version"])
    if found["type"] == "custom_result" and format == "html":
        opened = evidence.pages_by_run(project, sensitive_only=True)
        data, _ = custom_copy(project, data, labels=source_labels(project), login_pages=opened.get(found["run_id"], set()),
                              material_quotes=_material_quotes(workspace, found))
    else:
        data = without_sensitive(project, data)
    content = csv_bytes(found["type"], data) if format == "csv" else _html(found, data)
    name = f"{found['type']}-{artifact_id}-v{found['version']}.{format}"
    path = layout.exports_dir(project) / name
    with workspace.write(ctx) as tx:
        guard_path(path)
        try:
            atomic_write(path, content)
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise StateError("내보내기 임시 파일에 심볼릭 링크가 있다") from None
            raise
        tx.emit("export.completed", {"kind": "artifact", "id": artifact_id, "version": found["version"]},
                hashes={"content_hash": found["content_hash"]}, detail={"format": format, "file": name, "bytes": len(content)})
    return {"file": name, "path": str(path), "format": format, "bytes": len(content), "artifact_id": artifact_id,
            "version": found["version"], "events": tx.lines}


def read_file(project: str, name: str) -> bytes:
    """내보낸 파일의 내용. 이름은 exports/ 바로 아래의 파일이어야 한다."""
    folder = layout.exports_dir(layout.check_id(project, "프로젝트"))
    path = folder / name
    if path.parent != folder or name.startswith("."):
        raise StateError(f"없는 내보내기 파일: {name}")
    return read_regular(path)


def list_files(project: str) -> list[dict]:
    folder = layout.exports_dir(layout.check_id(project, "프로젝트"))
    guard_path(folder)
    if not folder.is_dir():
        return []
    files = sorted(path for path in folder.iterdir() if not path.name.startswith(".") and not path.is_symlink() and path.is_file())
    return [{"file": path.name, "bytes": path.stat().st_size, "format": path.suffix.lstrip(".")} for path in files]


def as_text(content: bytes) -> str:
    return content.decode("utf-8-sig")


