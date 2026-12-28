"""성과 요약의 저장 계약과 모델이 읽을 수 있는 범위."""
import json
from collections import Counter, defaultdict

from .. import calc
from ..calc import numbers
from . import recalc

CALCULATOR = "perf.overview"
# 검수 응답에는 해석(최대 12,000자), 사용자 원문, 제출 지시도 들어간다.
MODEL_INPUT_LIMIT = 20_000
NOTICE = "매체가 보고한 수치이며 광고의 증분 효과를 뜻하지 않습니다."
UNUSED_REASONS = {"damaged": "손상", "currency_mismatch": "통화가 다름", "excluded": "사용자가 뺌"}


def _object(**fields):
    return {"type": "object", "required": list(fields), "additionalProperties": False, "properties": fields}


_TEXT = {"type": "string", "pattern": r"\S"}
INTERPRETATION = _object(
    summary={**_TEXT, "maxLength": 2000},
    cautions={"type": "array", "minItems": 1, "maxItems": 20, "items": {**_TEXT, "maxLength": 500}},
)


def schema(contracts):
    # 출력의 열, 경고와 수의 자릿수는 계산기와 같은 선언을 쓴다.
    output = calc.get(CALCULATOR).output_schema
    source = _object(evidence_id=_TEXT, content_hash={"type": "string", "pattern": "^[0-9a-f]{64}$"})
    return _object(
        schema_version={"const": 1}, playbook_version=_TEXT, contract_versions={"type": "object"},
        files={"type": "array", "items": source, "minItems": 1, "uniqueItems": True},
        unused_files={"type": "array", "items": _object(file_name=_TEXT, reason={"enum": list(UNUSED_REASONS)})},
        missing_days={"type": "array", "items": _object(channel=_TEXT, metric=_TEXT,
                                                        missing_days={"type": "integer", "minimum": 1})},
        period=output["properties"]["period"], calculator=_object(id=_TEXT, version=_TEXT),
        calc_evidence_id=_TEXT, output=output, interpretation=INTERPRETATION,
    )


def missing_days(rows):
    # 계산기 경고의 빈 칸 수와 달리 같은 날 여러 캠페인에서 비어도 하루다.
    days = defaultdict(set)
    for row in rows:
        for metric in ("impressions", "clicks", "revenue"):
            if row[metric] is None:
                days[row["channel"], metric].add(row["date"])
    return [{"channel": channel, "metric": metric, "missing_days": len(dates)}
            for (channel, metric), dates in sorted(days.items())]


def ratio_warnings(output, groups):
    counts = Counter()
    for warning in output["warnings"]:
        if warning["kind"] != "undefined_ratio":
            continue
        group, *_, metric = warning["field"].lstrip("/").split("/")
        if group in groups:
            counts[group, metric] += 1
    return [{"group": group, "metric": metric, "undefined_ratios": count}
            for (group, metric), count in sorted(counts.items())]


def model_input(output, missing, unused):
    counts = Counter(item["reason"] for item in unused)
    for daily in (True, False):
        groups = ("rows", "daily", "weekly") if daily else ("rows", "weekly")
        result = {key: output[key] for key in groups}
        result.update(daily_included=daily, warnings=missing + ratio_warnings(output, groups))
        result["unused_files"] = {"total": len(unused), **{reason: counts[reason] for reason in UNUSED_REASONS}}
        if len(json.dumps(result, ensure_ascii=False)) <= MODEL_INPUT_LIMIT:
            return result
    raise calc.CalcError(["기간이 너무 깁니다. 기간을 줄여 다시 요청해 주세요."])


def for_agent(kind, data):
    if kind != "performance_summary":
        return data
    return {"output": model_input(data["output"], data["missing_days"], data["unused_files"]),
            "interpretation": data["interpretation"]}


def violations(text):
    fields = [("/summary", text["summary"]), *((f"/cautions/{i}", t) for i, t in enumerate(text["cautions"]))]
    return [{"field": field, "kind": "number_in_text", "message": recalc.NUMBER_IN_TEXT}
            for field, value in fields if recalc.has_number(value)]


def source_rows(snapshot, check):
    from ..performance import selected_rows

    rows = []
    for i, source in enumerate(snapshot["files"]):
        field = f"/files/{i}"
        found = recalc._evidence(check, field, source["evidence_id"], "local_file")
        if found is None:
            continue
        table = found["table"]
        if found["content_hash"] != source["content_hash"]:
            check.fail(field, None, "snapshot_changed", "시작할 때와 파일 내용이 다릅니다.", [])
        elif not table or table["kind"] != "performance":
            check.fail(field, None, "evidence_type", "성과 CSV가 아닙니다.", [])
        elif table["currency"] != snapshot["currency"]:
            check.fail(field, None, "currency_mismatch", "통화가 다릅니다.", [])
        else:
            before = len(rows)
            rows.extend(selected_rows(table["rows"], **snapshot["period"]))
            if len(rows) == before:
                check.fail(field, None, "calc_input", "선택한 기간의 성과가 없습니다.", [])
    return rows


def record(snapshot, output):
    return {"calculator_id": CALCULATOR, "calculator_version": calc.get(CALCULATOR).version,
            "files": snapshot["files"], "unused_files": snapshot["unused_files"], "period": snapshot["period"], "output": output}


def check_summary(data, check):
    for problem in violations(data["interpretation"]):
        check.fail("/interpretation" + problem["field"], None, problem["kind"], problem["message"], [])
    snapshot = {"files": data["files"], "unused_files": data["unused_files"],
                "period": data["period"], "currency": data["output"]["currency"]}
    rows = source_rows(snapshot, check)
    saved = recalc._evidence(check, "/calc_evidence_id", data["calc_evidence_id"], "calc")
    if check.violations:
        return
    try:
        output = calc.run(CALCULATOR, {"rows": rows, "currency": snapshot["currency"], **data["period"]}, check.contracts)
    except calc.CalcError:
        check.fail("/files", None, "calc_input", "선택한 자료를 다시 계산할 수 없습니다.", [])
        return
    # 일반 대조 오류는 기대값을 싣는다. 여기서는 캠페인 이름이 재시도나 로그로 가지 않게 한다.
    for key, expected in (("output", output), ("missing_days", missing_days(rows)), ("calculator", recalc.used(CALCULATOR))):
        if not numbers.same(data[key], expected):
            check.fail("/" + key, None, "calc_mismatch", "계산기로 다시 구한 값과 다릅니다.", [])
    if not numbers.same(saved["calc"], record(snapshot, output)):
        check.fail("/calc_evidence_id", None, "calc_record_mismatch", "성과 요약과 계산 기록이 다릅니다.", [])
