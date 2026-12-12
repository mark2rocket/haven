"""미디어 플랜(부록 C.5·F·L): 저장, 표 편집과 증분 반영(모델 없이 새 버전), 미측정·추정 건수.

수는 전부 계산기가 낸다. 여기서는 입력 필드를 고치고 `contracts/recalc.py` 로 다시 계산해 저장한다.
저장 검사가 같은 계산을 한 번 더 해서 대조한다(다르면 저장되지 않는다).
"""
from __future__ import annotations

import jsonschema

from .approvals import cards
from .calc import mix, numbers
from .contracts import artifact_types, recalc, store
from .evidence import store as evidence
from .state import versions
from .state.workspace import Ctx, StateError, Workspace

_PATCH = {"type": "number"}
_OPTIONAL_PATCH = {"type": ["number", "null"]}
REVISION_SCHEMA = {
    "type": "object", "required": ["base_version"], "additionalProperties": False,
    "anyOf": [{"required": ["total_budget"]}, {"required": ["channels"]}, {"required": ["apply_lift"]}],
    "properties": {
        "base_version": {"type": "integer", "minimum": 1},
        "total_budget": _PATCH,
        "channels": {"type": "array", "minItems": 1, "items": {
            "type": "object", "required": ["channel"], "additionalProperties": False,
            "properties": {"channel": {"type": "string"}, "share": _PATCH, "min_share": _OPTIONAL_PATCH, "max_share": _OPTIONAL_PATCH,
                           "assumptions": {"type": "object", "additionalProperties": False, "properties": {
                               "cpm": _PATCH, "ctr": _PATCH, "cvr": _PATCH, "aov": _OPTIONAL_PATCH, "incrementality": _OPTIONAL_PATCH}}}}},
        "apply_lift": {"type": "object", "required": ["artifact_id"], "additionalProperties": False,
                       "properties": {"artifact_id": {"type": "string"}, "acknowledge_warnings": {"type": "boolean"}}},
    },
}


def assumption(value: int | float, source: str, evidence_id: str | None = None, date_from: str | None = None,
               date_to: str | None = None) -> dict:
    """배분표의 가정치 하나(부록 B 의 Assumption)."""
    return {"value": value, "source": source, "evidence_id": evidence_id, "date_from": date_from, "date_to": date_to}


# ---- 보기 ----


def _shown(value: int | float | None, suffix: str = "") -> str:
    """필드 값을 그대로 적는다(천 단위 쉼표만 넣는다). 없는 값은 —."""
    if value is None:
        return "—"
    return (f"{int(value):,}" if float(value).is_integer() else f"{value:,}") + suffix


def view(data: dict) -> str:
    """사람이 읽는 배분표(view.md). 수는 전부 필드 값을 틀에 끼운 것이다."""
    labels = {"imported": "가져옴", "user_input": "사용자 입력", "benchmark": "벤치마크", "measured": "측정값", "llm_guess": "추정"}
    forecast = {row["channel"]: row for row in data["forecast"]["rows"]}
    budget = {row["channel"]: row["budget"] for row in data["allocation"]["rows"]}

    def cell(given: dict | None) -> str:
        return "—" if given is None else f"{_shown(given['value'])} ({labels[given['source']]})"

    lines = [f"# 배분표 ({data['currency']}, 총예산 {_shown(data['total_budget'])})", "",
             "| 채널 | 비중 | 예산 | CPM | CTR | CVR | 객단가 | 증분 계수 |", "|---|---|---|---|---|---|---|---|"]
    for item in data["channels"]:
        given = item["assumptions"]
        lines.append(f"| {item['channel']} | {_shown(item['share'])} | {_shown(budget[item['channel']])} | {cell(given['cpm'])} |"
                     f" {cell(given['ctr'])} | {cell(given['cvr'])} | {cell(given['aov'])} | {cell(given['incrementality'])} |")
    lines += ["", "# 예측", "", "| 채널 | 노출 | 클릭 | 전환 | CPA | 매출 | ROAS | 증분 전환 | iCPA | iROAS |", "|---|---|---|---|---|---|---|---|---|---|"]
    keys = ("impressions", "clicks", "conversions", "cpa", "revenue", "roas", "incremental_conversions", "icpa", "iroas")
    for name, row in [*forecast.items(), ("합계", data["forecast"]["total"])]:
        lines.append(f"| {name} | " + " | ".join(_shown(row[key]) for key in keys) + " |")
    lines += ["", "# 근거", data["rationale"]["summary"], *[f"- {item['channel']}: {item['reason']}" for item in data["rationale"]["channels"]]]
    warnings = recalc.plan_warnings(data)
    if warnings:
        lines += ["", "# 경고", *[f"- {item['field']}: {item['message']}" for item in warnings]]
    return "\n".join(lines) + "\n"


# ---- 저장 ----


def save(workspace: Workspace, ctx: Ctx, data: dict, *, basis: dict[str, str | None], title: str | None = None,
         artifact_id: str | None = None, expected_version: int | None = None) -> dict:
    """계산기 재실행 검사를 통과한 미디어 플랜 버전을 저장하고 검사 통과로 올린다.
    `basis` 는 이 내용이 읽은 상위 필드와 읽은 때의 해시다(읽은 뒤에 상위가 바뀌었으면 카드가 drifted 가 된다).
    가져온 값이 다시 구한 값과 같았으므로(저장 검사) 그 파일의 증거를 대조 통과 등급으로 올린다."""
    saved = versions.save_draft(workspace, ctx, artifact_type="media_plan", title=title, artifact_id=artifact_id, data=data,
                                deps=list(basis), basis=basis, expected_version=expected_version, view_md=view(data))
    events = [*saved["events"], *versions.mark_checked(workspace, ctx, saved["artifact_id"], saved["version"])["events"]]
    imported = {given["evidence_id"] for item in data["channels"] for given in item["assumptions"].values()
                if given is not None and given["source"] == "imported"}
    for evidence_id in sorted(imported):
        events += evidence.mark_matched(workspace.project, ctx, evidence_id)
    return {**saved, "status": "checked", "events": events}


# ---- 표 편집과 증분 반영 ----


def _measured(workspace: Workspace, plan: dict, wanted: dict) -> tuple[str, dict, dict[str, str | None]]:
    """반영할 증분 분석(유효 버전): (채널, 가정치, 읽은 근거 { 키: 해시 }). 경고가 있는 결과는 확인(`acknowledge_warnings`)이 있어야 반영한다."""
    found = versions.get(workspace, wanted["artifact_id"])
    if found["type"] != "incrementality":
        raise StateError(f"{wanted['artifact_id']} 는 증분 분석이 아니다 ({found['type']})")
    lift = versions.read_data(workspace, wanted["artifact_id"], found["version"])
    if lift["kind"] == "design":
        raise StateError("설계에는 반영할 측정값이 없다. 분석 결과를 반영한다")
    if lift["channel"] not in [item["channel"] for item in plan["channels"]]:
        raise StateError(f"이 미디어 플랜에 {lift['channel']} 채널이 없다")
    warnings = recalc.lift_warnings(lift)
    if warnings and not wanted.get("acknowledge_warnings"):
        raise artifact_types.ContractViolation([{
            "field": "/apply_lift/acknowledge_warnings", "value": None, "kind": "needs_acknowledgement",
            "message": f"이 분석 결과에는 경고가 {len(warnings)}건 있다. 확인한 뒤 반영한다: " + " / ".join(item["message"] for item in warnings),
            "allowed": sorted({item["kind"] for item in warnings}), "contract": None, "vocab": None}])
    lift, read = versions.read_fields(workspace, wanted["artifact_id"], found["version"], [f"/{lift['kind']}/incrementality_factor"])
    return lift["channel"], assumption(lift[lift["kind"]]["incrementality_factor"], "measured", lift["calc_evidence_id"]), read


def _factor_keys(workspace: Workspace, basis: dict, channels: set[str]) -> list[str]:
    """근거 키 가운데 그 채널들의 증분 계수를 읽은 것(증분 분석의 `…/incrementality_factor`)."""
    found = []
    for key in basis:
        lift_id, _, pointer = key.partition("#")
        if channels and pointer.endswith("/incrementality_factor") and versions.read_data(workspace, lift_id)["channel"] in channels:
            found.append(key)
    return found


def revise(project: str, artifact_id: str, body: dict, ctx: Ctx) -> dict:
    """배분표를 고친 새 버전을 만들고 승인 카드를 올린다(모델을 부르지 않는다, 실행도 없다).
    고친 가정치의 출처는 `user_input` 이 되고, 손대지 않은 값은 출처와 근거를 그대로 가진다.
    `apply_lift` 는 그 채널의 증분 계수를 증분 분석의 측정값(`measured`)으로 바꾼다. 이전 버전은 바뀌지 않는다."""
    problems = sorted(jsonschema.Draft202012Validator(REVISION_SCHEMA).iter_errors(body), key=lambda error: list(map(str, error.absolute_path)))
    if problems:
        raise ValueError("; ".join(f"{'/'.join(str(part) for part in error.absolute_path) or '본문'}: {error.message}" for error in problems))
    workspace = Workspace(project)
    listed = versions.list_versions(workspace, artifact_id)
    if not listed:
        raise StateError(f"없는 산출물: {artifact_id}")
    latest = listed[-1]
    if latest["type"] != "media_plan":
        raise StateError(f"{artifact_id} 는 미디어 플랜이 아니다 ({latest['type']})")
    if body["base_version"] != latest["version"]:
        raise StateError(f"v{body['base_version']} 는 가장 최근 버전이 아니다(v{latest['version']}). 최근 버전을 고친다")
    base = versions.read_data(workspace, artifact_id, latest["version"])
    channels = {item["channel"]: {**item, "assumptions": dict(item["assumptions"])} for item in base["channels"]}
    replaced: set[str] = set()  # 증분 계수가 바뀌거나 지워진 채널: 종전 계수의 근거(증분 분석)를 더는 읽지 않는다
    named = [patch["channel"] for patch in body.get("channels", [])]
    repeated = sorted({name for name in named if named.count(name) > 1})
    if repeated:  # 같은 채널을 두 번 고치면 앞의 것이 조용히 덮인다: 받지 않는다
        raise ValueError(f"channels: 같은 채널이 두 번 있다: {', '.join(repeated)}")
    for index, patch in enumerate(body.get("channels", [])):
        if patch["channel"] not in channels:
            raise artifact_types.ContractViolation([{
                "field": f"/channels/{index}/channel", "value": patch["channel"], "kind": "channels",
                "message": "이 미디어 플랜에 없는 채널이다. 채널을 더하거나 빼려면 플랜을 다시 만든다", "allowed": sorted(channels),
                "contract": None, "vocab": None}])
        row = channels[patch["channel"]]
        row.update({key: patch[key] for key in ("share", "min_share", "max_share") if key in patch})
        for key, value in patch.get("assumptions", {}).items():
            current = row["assumptions"][key]
            if value is None:
                row["assumptions"][key] = None
            elif current is None or not numbers.same(current["value"], value):
                row["assumptions"][key] = assumption(value, "user_input")
            if key == "incrementality" and row["assumptions"][key] is not current:
                replaced.add(patch["channel"])
    # 고치는 버전이 읽은 근거를 그대로 물려받는다(다시 읽지 않은 상위의 해시를 새것으로 바꾸지 않는다):
    # 그 뒤에 상위가 바뀌었으면 새 버전의 카드도 drifted 가 되어 사용자가 확인한다. 다시 읽은 것(apply_lift)만 지금의 해시다.
    basis = dict(latest["deps_hash_map"])
    measured = read = None
    if "apply_lift" in body:
        channel, measured, read = _measured(workspace, base, body["apply_lift"])
        channels[channel]["assumptions"]["incrementality"] = measured
        replaced.add(channel)
    for key in _factor_keys(workspace, basis, replaced):
        del basis[key]
    if read:
        basis.update(read)  # 계수를 읽은 바로 그 버전의 해시
    inputs = {**base, "total_budget": body.get("total_budget", base["total_budget"]), "channels": list(channels.values())}
    data = {**inputs, **recalc.compute_plan(inputs, store.load(project))}
    # 같은 버전을 보고 고친 두 요청 가운데 늦은 쪽은 버전을 만들지 못한다(StateError → 409).
    saved = save(workspace, ctx, data, basis=basis, artifact_id=artifact_id, expected_version=latest["version"] + 1)
    # 그 사이 더 새로운 버전이 생겼으면 카드를 만들지 않는다: 옛 버전의 카드가 최신 버전의 카드를 밀어내지 못한다.
    card = cards.create(workspace, ctx, artifact_id, saved["version"], latest_only=True)
    return {"artifact_id": artifact_id, "version": saved["version"], "approval_id": card["id"], "status": card["status"],
            "warnings": recalc.plan_warnings(data), "events": [*saved["events"], *card["events"]]}


# ---- 신뢰 지표 ----


def unmeasured(project: str) -> dict | None:
    """미측정·추정 건수(부록 L): 유효 미디어 플랜의 `llm_guess` 가정치(CPM·CTR·CVR·객단가) 수 + 측정값이 아닌 증분 계수 수.
    증분 계수는 `not_measured` 로만 센다(모델이 추정한 증분 계수도 한 번이다. 경고는 따로 둘 다 붙는다).
    유효 미디어 플랜이 없으면 None 이다(0건과 다르다)."""
    workspace = Workspace(project)
    plans = [item for item in versions.list_versions(workspace) if item["type"] == "media_plan" and item["effective"] and not item["archived"]]
    if not plans:
        return None
    guessed = unverified = 0
    for item in plans:
        for row in versions.read_data(workspace, item["artifact_id"], item["version"])["channels"]:
            given = row["assumptions"]
            guessed += sum(1 for key in mix.RATES if given[key] is not None and given[key]["source"] == mix.GUESS)
            unverified += 1 if given["incrementality"] is None or given["incrementality"]["source"] != mix.MEASURED else 0
    return {"count": guessed + unverified, "llm_guess": guessed, "not_measured": unverified, "plans": len(plans)}
