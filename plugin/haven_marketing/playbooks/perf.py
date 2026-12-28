"""성과 요약. 시작할 때 고른 파일만 읽고 캠페인별 표는 계산 기록과 산출물에만 남긴다."""
from .. import calc, performance
from ..contracts import artifact_types, performance_summary as summary, recalc, store
from ..evidence import store as evidence
from ..folders.documents import performance_lines
from ..runner.playbook import StepFailed
from ..runner.records import RunError
from ..state import versions
from . import find


def _calculate(snapshot, rows, contracts):
    try:
        output = calc.run(summary.CALCULATOR, {"rows": rows, "currency": snapshot["currency"], **snapshot["period"]}, contracts)
    except calc.CalcError as error:
        raise calc.CalcError(["성과 자료의 수치와 기간을 확인해 주세요."]) from error
    missing = summary.missing_days(rows)
    return output, missing, summary.model_input(output, missing, snapshot["unused_files"])


def snapshot(project, args):
    try:
        result, rows, files = performance.select(project, **args)
    except calc.CalcError as error:
        raise RunError(str(error)) from error
    if result["overlaps"]:
        keys = {key for overlap in result["overlaps"] for key in overlap["evidence_ids"]}
        names = ", ".join(item["file_name"] for item in result["files"] if item["evidence_id"] in keys)
        raise RunError(f"매체와 날짜가 겹치는 파일이 있습니다. {names}. 가져오기 목록에서 한쪽을 빼 주세요.")
    if not files:
        if result["available"]:
            raise RunError("선택한 기간에 해당하는 성과 자료가 없습니다.")
        reasons = []
        if result["damaged"]:
            reasons.append("손상된 파일을 다시 가져와 주세요.")
        if result["currency_mismatch"]:
            reasons.append(f"파일과 프로젝트의 통화가 다릅니다. {result['currency']} 자료를 가져와 주세요.")
        if result["excluded"]:
            reasons.append("가져오기 목록에서 뺀 파일을 다시 넣어 주세요.")
        raise RunError("쓸 수 있는 성과 자료가 없습니다. " + (" ".join(reasons) or "성과 CSV를 가져와 주세요."))
    unused = [{"file_name": item["file_name"], "reason": reason}
              for reason in summary.UNUSED_REASONS for item in result[reason]]
    selected = {"files": files, "unused_files": unused, "currency": result["currency"], "period": result["period"]}
    # 실제 직렬화 크기로 카드 생성 전에 판정한다. 계산 증거는 실행의 계산 단계에서만 쓴다.
    try:
        _calculate(selected, rows, store.load(project))
    except calc.CalcError as error:
        raise RunError(str(error)) from error
    return selected


def _load(context):
    # 단계 파일에는 원본 줄을 복사하지 않는다. 계산 직전에 이 목록으로 원본을 열어 해시까지 대조한다.
    with context.workspace.read() as db:
        for source in context.args["files"]:
            found = evidence.row_in(db, context.project, source["evidence_id"])
            if not found or found["source_uri"] != "import:performance" or found["content_hash"] != source["content_hash"]:
                raise StepFailed("시작할 때 고른 성과 자료를 찾지 못했습니다.")
    return context.args


def _compute(context):
    snapshot = context.outputs["load"]
    if snapshot != context.args:
        raise StepFailed("불러온 자료가 시작할 때와 다릅니다.")
    with context.workspace.read() as db:
        check = artifact_types.Check(context.contracts, lambda key: evidence.for_check(db, context.project, key))
        rows = summary.source_rows(snapshot, check)
    if check.violations:
        raise StepFailed("시작할 때 고른 성과 자료를 확인할 수 없습니다.", check.violations)
    try:
        output, missing, inputs = _calculate(snapshot, rows, context.contracts)
    except calc.CalcError as error:
        raise StepFailed(str(error)) from error
    saved = evidence.save_calc(context.project, context.ctx, record=summary.record(context.args, output), title="성과 요약 계산")
    return {"calc_evidence_id": saved["evidence_id"], "input": inputs, "missing_days": missing}


def _save(context):
    key = context.outputs["compute"]["calc_evidence_id"]
    record = evidence.get(context.project, key)["calc"]
    if not record:
        raise StepFailed("성과 요약 계산 기록이 손상되었습니다.")
    data = {"schema_version": 1, "playbook_version": "perf.summarize@" + find("perf.summarize").version,
            "files": context.args["files"], "unused_files": context.args["unused_files"], "period": context.args["period"],
            "calculator": recalc.used(summary.CALCULATOR), "calc_evidence_id": key, "output": record["output"],
            "missing_days": context.outputs["compute"]["missing_days"], "interpretation": context.outputs["interpret"]}
    title = f"성과 요약 · {data['period']['date_from']} ~ {data['period']['date_to']}"
    saved = versions.save_draft(context.workspace, context.ctx, artifact_type="performance_summary",
                                artifact_id=(context.previous or {}).get("artifact_id"), title=title,
                                data=data, view_md="\n".join(["# " + title, *performance_lines(data), ""]))
    versions.mark_checked(context.workspace, context.ctx, saved["artifact_id"], saved["version"])
    for source in data["files"]:
        evidence.mark_matched(context.project, context.ctx, source["evidence_id"])
    return {"artifact_id": saved["artifact_id"], "version": saved["version"], "calc_evidence_id": key}


STEPS = {
    "load": {"run": _load},
    "compute": {"run": _compute},
    "interpret": {"inputs": lambda context: context.outputs["compute"]["input"],
                  "schema": lambda context: summary.INTERPRETATION,
                  "check": lambda context, result: summary.violations(result)},
    "save": {"run": _save},
}
