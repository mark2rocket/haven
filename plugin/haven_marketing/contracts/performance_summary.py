"""성과 요약의 저장 계약과 모델이 읽을 수 있는 범위."""
from .. import calc
from ..calc import numbers
from . import recalc

CALCULATOR = "perf.overview"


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
        period=output["properties"]["period"], calculator=_object(id=_TEXT, version=_TEXT),
        calc_evidence_id=_TEXT, output=output, interpretation=INTERPRETATION,
    )


def model_input(output):
    return {key: output[key] for key in ("rows", "daily", "weekly")} | {
        "warnings": [w for w in output["warnings"] if w["field"].startswith(("/rows/", "/daily/", "/weekly/"))]}


def for_agent(kind, data):
    if kind != "performance_summary":
        return data
    return {"output": model_input(data["output"]), "interpretation": data["interpretation"]}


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
            "files": snapshot["files"], "period": snapshot["period"], "output": output}


def check_summary(data, check):
    for problem in violations(data["interpretation"]):
        check.fail("/interpretation" + problem["field"], None, problem["kind"], problem["message"], [])
    snapshot = {"files": data["files"], "period": data["period"], "currency": data["output"]["currency"]}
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
    for key, expected in (("output", output), ("calculator", recalc.used(CALCULATOR))):
        if not numbers.same(data[key], expected):
            check.fail("/" + key, None, "calc_mismatch", "계산기로 다시 구한 값과 다릅니다.", [])
    if not numbers.same(saved["calc"], record(snapshot, output)):
        check.fail("/calc_evidence_id", None, "calc_record_mismatch", "성과 요약과 계산 기록이 다릅니다.", [])
