"""프로젝트의 성과 CSV 선택과 겹침 검사. 지표는 perf.overview가 낸다."""
from collections import defaultdict
from datetime import date
from itertools import combinations

from . import calc, imports
from .calc.performance import check_period
from .contracts import store
from .evidence import store as evidence
from .state import projects


def _overlaps(owners: dict) -> list[dict]:
    """한 파일 안의 여러 캠페인은 한 번만 센다. 중간에 빈 날이 있으면 구간을 나눈다."""
    shared = defaultdict(list)
    for (channel, day), ids in owners.items():
        for pair in combinations(ids, 2):
            shared[channel, pair].append(day)

    overlaps = []
    for (channel, pair), days in sorted(shared.items()):
        previous = None
        for day in sorted(days):
            current = date.fromisoformat(day)
            if previous is None or (current - previous).days != 1:
                overlaps.append({"evidence_ids": list(pair), "channel": channel, "date_from": day, "date_to": day})
            else:
                overlaps[-1]["date_to"] = day
            previous = current
    return overlaps


def selected_rows(source: list, date_from: str, date_to: str):
    for row in source:
        if date_from <= row["date"] <= date_to:
            yield {k: row[k] for k in imports.COLUMNS["performance"]}


def select(project: str, date_from: str | None = None, date_to: str | None = None) -> tuple[dict, list, list]:
    """한 번 읽은 증거에서 대시보드 상태, 계산할 줄, 실행에 고정할 파일을 함께 고른다."""
    currency = projects.load(project)["currency"]
    check_period(date_from, date_to)
    excluded = imports.excluded_ids(project)
    owners = defaultdict(dict)
    candidates = []
    result = {"currency": currency, "files": [], "excluded": [], "currency_mismatch": [], "damaged": [],
              "available": None, "period": None, "state": "empty", "output": None}
    for record in evidence.list_all(project):
        if record["source_type"] != "local_file" or record["source_uri"] != "import:performance":
            continue
        key = record["id"]
        verified = evidence.verified_import(project, record)
        if verified is None:
            result["damaged"].append({"evidence_id": key, "file_name": record["title"], "reason": "snapshot_changed",
                                      "excluded": key in excluded})
            continue
        details, table = verified
        info = {"evidence_id": key, "file_name": details["file_name"], "currency": table["currency"],
                "rows": details["rows"], **details["summary"]}
        if key in excluded:
            result["excluded"].append(info)
        elif table["currency"] != currency:
            result["currency_mismatch"].append({**info, "reason": "currency_mismatch"})
        else:
            candidates.append((info, table["rows"], record["content_hash"]))
            for row in table["rows"]:
                owners[row["channel"], row["date"]][key] = None

    result["overlaps"] = _overlaps(owners)
    if not candidates:
        return result, [], []
    available = result["available"] = {"date_from": min(info["date_from"] for info, _, _ in candidates),
                                       "date_to": max(info["date_to"] for info, _, _ in candidates)}
    # 한쪽만 고른 날짜가 자료 범위 밖이어도 역순인 기간을 보내지 않는다.
    start = date_from or min(available["date_from"], date_to or available["date_to"])
    end = date_to or max(available["date_to"], start)
    result["period"] = {"date_from": start, "date_to": end}
    if result["overlaps"]:
        result["state"] = "overlap"
        result["files"] = [info for info, _, _ in candidates]
        return result, [], []

    rows, files = [], []
    for info, source, digest in candidates:
        before = len(rows)
        rows.extend(selected_rows(source, start, end))
        if len(rows) != before:
            result["files"].append(info)
            files.append({"evidence_id": info["evidence_id"], "content_hash": digest})
    if rows:
        result["state"] = "ready"
    return result, rows, files


def read(project: str, date_from: str | None = None, date_to: str | None = None) -> dict:
    result, rows, _ = select(project, date_from, date_to)
    if rows:
        result["output"] = calc.run("perf.overview", {"currency": result["currency"], "rows": rows, **result["period"]}, store.load(project))
    return result
