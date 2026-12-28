"""산출물 유형 등록부: 유형마다 data.json 의 JSON 스키마와 어휘 계약 검사.

버전 저장(state/versions.py)은 여기 등록된 유형만 받고, 스키마와 계약을 통과해야 저장한다(PRD §3.3, §7.2).
위반은 필드, 값, 허용 목록과 함께 돌려준다. 통과하면 그 버전이 쓴 어휘 참조(vocab_refs)를 돌려주고,
계약에서 그 어휘가 지워지면 버전에 근거 낡음이 붙는다.
새 유형을 만드는 노드는 TYPES 에 스키마와 검사를 더한다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

import jsonschema

from .. import calc, enums
from ..calc import numbers
from ..calc.evidence import match as evidence_match
from ..state import hashing
from . import asset, content, custom_result, performance_summary, recalc, rules
from .store import ContractSet, ref

_PACKAGE = Path(__file__).resolve().parent
UTM_PARAMS = rules.UTM_PARAMS
FACT_MIN_LEVEL = "L2"  # 확인된 사실이 기대는 증거의 최저 등급(PRD §7.1)


class ContractViolation(Exception):
    """스키마 또는 계약 위반으로 저장을 거부한다. violations: [{field, value, kind, message, allowed, contract, vocab}]."""

    def __init__(self, violations: list[dict]) -> None:
        super().__init__("; ".join(f"{item['field']}: {item['message']}" for item in violations))
        self.violations = violations


# 증거 ID → {level, text}(text 는 스냅샷 글, 없으면 None). 없는 증거는 None. 저장하는 쪽이 같은 쓰기 안에서 읽어 넘긴다.
EvidenceReader = Callable[[str], "dict | None"]


class UnknownArtifactType(Exception):
    """스키마가 등록되지 않은 유형은 저장할 수 없다."""


class Check:
    """검사 한 번의 결과를 모은다."""

    def __init__(self, contracts: ContractSet, evidence: EvidenceReader | None = None) -> None:
        self.contracts = contracts
        self.evidence = evidence
        self.violations: list[dict] = []
        self.refs: set[str] = set()

    def fail(self, field: str, value: object, kind: str, message: str, allowed: list[str],
             contract: str | None = None, vocab: str | None = None) -> None:
        self.violations.append({
            "field": field, "value": value, "kind": kind, "message": message, "allowed": allowed,
            "contract": contract, "vocab": vocab,
        })

    def vocab(self, field: str, value: object, contract: str, *table: str) -> bool:
        """값이 그 계약의 그 표(코드가 키인 객체)에 있어야 한다. 있으면 참조를 기록한다."""
        pointer = "".join("/" + hashing.pointer_escape(token) for token in table)
        allowed = self.contracts.codes(contract, pointer)
        if not isinstance(value, str) or value not in allowed:
            self.fail(field, value, "vocab", f"{contract} 계약의 {pointer} 에 없는 값이다", allowed, contract, pointer)
            return False
        self.refs.add(ref(contract, *table, value))
        return True


def _resolved(node: object) -> object:
    """스키마 파일의 두 키를 푼다: `x-haven-number: <종류>` 는 그 종류의 자릿수 선언(calc/numbers.py)으로,
    `x-haven-calc-output: <계산기>` 는 그 계산기의 출력 스키마로(`nullable` 이면 null 도 받는다). 자릿수와 출력 모양의 원본은 하나다."""
    if isinstance(node, list):
        return [_resolved(item) for item in node]
    if not isinstance(node, dict):
        return node
    if "x-haven-calc-output" in node:
        output = calc.get(node["x-haven-calc-output"]).output_schema
        return {**output, "type": [output["type"], "null"]} if node.get("nullable") else output
    resolved = {key: _resolved(value) for key, value in node.items() if key != "x-haven-number"}
    if "x-haven-number" in node:
        resolved[hashing.SCALE_KEYWORD] = numbers.SCALES[node["x-haven-number"]]
    return resolved


def _packaged_schema(name: str) -> Callable[[ContractSet], dict]:
    return lambda contracts: _resolved(json.loads((_PACKAGE / "artifact_schemas" / f"{name}.schema.json").read_text(encoding="utf-8")))


def _check_brief(data: dict, check: Check) -> None:
    # 브리프 스키마는 사용자가 고치는 계약이다. 기간이 부록의 모양(start·end 문자열)일 때만 날짜를 본다.
    period = data.get("period")
    if not isinstance(period, dict):
        return
    days = {}
    for edge in ("start", "end"):
        if not isinstance(period.get(edge), str):
            continue
        try:
            days[edge] = date.fromisoformat(period[edge])
        except ValueError:
            check.fail(f"/period/{edge}", period[edge], "format", "YYYY-MM-DD 형식의 날짜가 아니다", ["YYYY-MM-DD"], "brief")
    if len(days) == 2 and days["end"] < days["start"]:
        check.fail("/period/end", period["end"], "format", "종료일이 시작일보다 앞선다", [f">= {period['start']}"], "brief")


def _check_naming_table(data: dict, check: Check) -> None:
    naming = check.contracts.get("naming_rules")
    for index, row in enumerate(data["rows"]):
        base = f"/rows/{index}"
        if not check.vocab(f"{base}/level", row["level"], "naming_rules", "levels"):
            continue
        order = naming["levels"][row["level"]]
        tokens = row["tokens"]
        if set(tokens) != set(order):
            check.fail(f"{base}/tokens", sorted(tokens), "tokens", f"{row['level']} 단계의 토큰은 {', '.join(order)} 이다", order,
                       "naming_rules", f"/levels/{row['level']}")
            continue
        for token in order:
            field, value = f"{base}/tokens/{hashing.pointer_escape(token)}", tokens[token]
            problem = rules.naming_token_problem(value, naming)
            if problem:
                check.fail(field, value, "forbidden_char", problem, rules.naming_allowed(naming), "naming_rules")
            elif naming["tokens"][token]["kind"] == "code":
                check.vocab(field, value, "naming_rules", "codes", token)
            else:
                problem = rules.naming_value_problem(token, value, naming)
                if problem:
                    check.fail(field, value, "format", problem, [], "naming_rules", f"/tokens/{token}")
        expected = naming["separator"].join(tokens[token] for token in order)
        if row["name"] != expected:
            check.fail(f"{base}/name", row["name"], "name_mismatch", "이름이 토큰을 순서대로 이은 것과 다르다", [expected],
                       "naming_rules")
        code = row.get("creative_code")
        if code is not None and not rules.is_creative_code(code, naming):
            rule = naming["creative_code"]
            check.fail(f"{base}/creative_code", code, "format", "소재 코드 모양이 아니다",
                       [f"{rule['prefix']} + 숫자 {rule['digits']}자리"], "naming_rules", "/creative_code")
        elif code is not None:
            in_name = [tokens[token] for token in order if naming["tokens"][token]["kind"] == "creative_code"]
            if any(value != code for value in in_name):  # 줄이 가리키는 소재와 이름에 든 소재 코드가 다르다
                check.fail(f"{base}/creative_code", code, "link_mismatch", "이름의 소재 코드와 다르다", in_name, "naming_rules")


def _check_utm_table(data: dict, check: Check) -> None:
    utm = check.contracts.get("utm_rules")
    allowed_chars = rules.utm_allowed(utm)
    for index, row in enumerate(data["rows"]):
        base = f"/rows/{index}"
        before = len(check.violations)
        for param in utm["required_params"]:
            if row.get(param) in (None, ""):
                check.fail(f"{base}/{param}", row.get(param), "required", "필수 UTM 파라미터가 비었다", [], "utm_rules",
                           "/required_params")
        bad = False
        for param in UTM_PARAMS:
            value = row.get(param)
            problem = None if value in (None, "") else rules.utm_value_problem(value, utm)
            if problem:
                bad = bad or param in ("utm_source", "utm_medium")
                check.fail(f"{base}/{param}", value, "forbidden_char", problem, allowed_chars, "utm_rules", "/encoding")
        if not bad and check.vocab(f"{base}/utm_source", row["utm_source"], "utm_rules", "source_medium"):
            check.vocab(f"{base}/utm_medium", row["utm_medium"], "utm_rules", "source_medium", row["utm_source"])
        landing_problem = rules.utm_landing_problem(row["landing_url"])
        if landing_problem:
            check.fail(f"{base}/landing_url", row["landing_url"], "query_conflict", landing_problem, [], "utm_rules")
        if len(check.violations) == before:
            # 값이 모두 맞을 때만 주소를 대조한다. 최종 주소는 코드가 만든 것과 글자까지 같아야 한다(`utm.build`).
            expected = rules.utm_final_url(row["landing_url"], row)
            if row["final_url"] != expected:
                check.fail(f"{base}/final_url", row["final_url"], "url_mismatch",
                           "최종 주소가 랜딩 주소에 이 줄의 UTM 값을 붙인 것과 다르다", [expected], "utm_rules")


def _check_research(data: dict, check: Check) -> None:
    """확인된 사실은 인용구가 증거의 스냅샷 글에 그대로 있고 그 증거가 L2 이상이어야 저장된다(PRD §7.1).
    통과하지 못하는 항목은 저장 전에 미확인으로 내려야 한다. 대조 규칙은 `evidence.match` 와 같은 함수다."""
    if check.evidence is None:
        raise RuntimeError("research 유형의 검사에는 증거를 읽는 손잡이가 필요하다")
    order = enums.values("evidence_level")
    seen: set[str] = set()
    for group in ("facts", "inferences", "open_questions"):
        for index, item in enumerate(data[group]):
            if item["id"] in seen:
                check.fail(f"/{group}/{index}/id", item["id"], "duplicate", "항목 ID가 겹친다", [])
            seen.add(item["id"])
    for index, fact in enumerate(data["facts"]):
        base = f"/facts/{index}"
        for position, evidence_id in enumerate(fact["evidence_ids"]):
            field = f"{base}/evidence_ids/{position}"
            found = check.evidence(evidence_id)
            if found is None:
                check.fail(field, evidence_id, "evidence_missing", "없는 증거다", [], "evidence_rules")
                continue
            if not found["intact"]:
                check.fail(field, evidence_id, "snapshot_changed", "이 증거의 파일이 저장한 뒤에 바뀌었다", [], "evidence_rules")
                continue
            if found["text"] is None:
                check.fail(field, evidence_id, "no_snapshot", "이 증거에는 대조할 스냅샷 글이 없다", [], "evidence_rules")
                continue
            for problem in evidence_match({"quote": fact["quote"], "text": found["text"], "claim": fact["text"]},
                                          check.contracts)["violations"]:
                key = "text" if problem["field"] == "/claim" else "quote"
                check.fail(f"{base}/{key}", fact[key], problem["kind"], f"{problem['message']} (증거 {evidence_id})", [],
                           "evidence_rules", "/match")
            if order.index(found["level"]) < order.index(FACT_MIN_LEVEL):
                check.fail(field, evidence_id, "evidence_level", f"증거가 {found['level']} 등급이다. 사실은 {FACT_MIN_LEVEL} 이상이어야 한다",
                           [level for level in order if order.index(level) >= order.index(FACT_MIN_LEVEL)], "evidence_rules", "/levels")
    facts = {fact["id"] for fact in data["facts"]}
    for index, inference in enumerate(data["inferences"]):
        for position, fact_id in enumerate(inference["fact_ids"]):
            if fact_id not in facts:
                check.fail(f"/inferences/{index}/fact_ids/{position}", fact_id, "fact_missing",
                           "이 버전의 확인된 사실에 없는 ID다", sorted(facts))


def warning(field: str, kind: str, message: str) -> dict:
    """저장을 막지 않고 산출물에 실려 화면과 승인 카드에 보이는 경고(위반과 같은 모양)."""
    return {"field": field, "value": None, "kind": kind, "message": message, "allowed": [], "contract": None, "vocab": None}


def strategy_warnings(data: dict) -> list[dict]:
    """전략의 경고(PRD §5.2): 기준선이 없는 KPI. 코드가 붙이고 저장 검사가 같은 함수로 다시 구해 대조한다."""
    return [warning(f"/kpis/{index}/baseline", "no_baseline", f"KPI {kpi['name']} 의 기준선이 없다. 목표를 판정할 기준이 없다")
            for index, kpi in enumerate(data["kpis"]) if kpi["baseline"] is None]


def _check_strategy(data: dict, check: Check) -> None:
    """어휘 계약(타기팅 키, 채널, 게재위치, 입찰, CTA), 항목 ID 의 연결, 경고. 필수 섹션과 가설의 세 칸은 스키마가 본다.
    서술의 수(타깃 연령, 기간)는 계산기가 검증하지 않는다(부록 L)."""
    ids: dict[str, set[str]] = {}
    for group in ("kpis", "segments", "messages", "hypotheses"):
        ids[group] = set()
        for index, item in enumerate(data[group]):
            if item["id"] in ids[group]:
                check.fail(f"/{group}/{index}/id", item["id"], "duplicate", "항목 ID가 겹친다", [])
            ids[group].add(item["id"])
    for index, segment in enumerate(data["segments"]):
        for position, target in enumerate(segment["targeting"]):
            check.vocab(f"/segments/{index}/targeting/{position}/key", target["key"], "channel_vocab", "targeting_keys")
    for index, message in enumerate(data["messages"]):
        base = f"/messages/{index}"
        if message["segment_id"] not in ids["segments"]:
            check.fail(f"{base}/segment_id", message["segment_id"], "segment_missing", "이 전략의 세그먼트에 없는 ID다", sorted(ids["segments"]))
        if check.vocab(f"{base}/channel", message["channel"], "channel_vocab", "channels"):
            if message["channel"] in check.contracts.get("channel_vocab")["placements"]:
                check.vocab(f"{base}/placement", message["placement"], "channel_vocab", "placements", message["channel"])
            else:
                check.fail(f"{base}/placement", message["placement"], "vocab", f"channel_vocab 계약에 {message['channel']} 의 게재위치 표가 없다",
                           [], "channel_vocab", f"/placements/{message['channel']}")
        check.vocab(f"{base}/bid_strategy", message["bid_strategy"], "channel_vocab", "bid_strategies")
        check.vocab(f"{base}/cta", message["cta"], "channel_vocab", "cta")
    for index, hypothesis in enumerate(data["hypotheses"]):
        if hypothesis["kpi_id"] not in ids["kpis"]:
            check.fail(f"/hypotheses/{index}/kpi_id", hypothesis["kpi_id"], "kpi_missing", "이 전략의 KPI에 없는 ID다", sorted(ids["kpis"]))
    if data["warnings"] != strategy_warnings(data):
        check.fail("/warnings", None, "warnings_mismatch", "경고가 코드가 다시 구한 것과 다르다", [])


@dataclass(frozen=True)
class TypeSpec:
    schema: Callable[[ContractSet], dict]
    check: Callable[[dict, Check], None] | None = None
    warnings: Callable[[dict], list[dict]] | None = None  # 그 버전에 실린 경고(승인 카드의 `warnings`)
    assign_id: Callable | None = None
    reads_evidence: bool = False  # 검사가 증거를 읽는다: 검사 통과로 올릴 때 한 번 더 본다(그 사이 증거가 바뀌었을 수 있다)


TYPES: dict[str, TypeSpec] = {
    "custom_result": TypeSpec(lambda contracts: custom_result.SCHEMA, custom_result.check_result, reads_evidence=True),
    "asset": TypeSpec(lambda contracts: asset.SCHEMA, asset.check_asset, asset.warnings, assign_id=asset.assign),
    "copy": TypeSpec(content.copy_schema, content.check_copy, reads_evidence=True),
    "creative_brief": TypeSpec(lambda contracts: content.BRIEF, content.check_brief),
    "content_plan": TypeSpec(lambda contracts: content.PLAN, content.check_plan),
    "brief": TypeSpec(lambda contracts: contracts.get("brief"), _check_brief),
    "naming_table": TypeSpec(_packaged_schema("naming_table"), _check_naming_table),
    "utm_table": TypeSpec(_packaged_schema("utm_table"), _check_utm_table),
    "research": TypeSpec(_packaged_schema("research"), _check_research, reads_evidence=True),
    "media_plan": TypeSpec(_packaged_schema("media_plan"), recalc.check_media_plan, recalc.plan_warnings, reads_evidence=True),
    "performance_summary": TypeSpec(performance_summary.schema, performance_summary.check_summary,
                                    lambda data: data["output"]["warnings"], reads_evidence=True),
    "incrementality": TypeSpec(_packaged_schema("incrementality"), recalc.check_incrementality, recalc.lift_warnings, reads_evidence=True),
    "strategy": TypeSpec(_packaged_schema("strategy"), _check_strategy, lambda data: data["warnings"]),
}


def schema_for(artifact_type: str, contracts: ContractSet) -> dict:
    if artifact_type not in TYPES:
        raise UnknownArtifactType(f"{artifact_type} 유형의 data.json 스키마가 아직 등록되지 않았다")
    return TYPES[artifact_type].schema(contracts)


def _pointer(path) -> str:
    return "".join("/" + hashing.pointer_escape(str(part)) for part in path)


def check(artifact_type: str, data: object, contracts: ContractSet, evidence: EvidenceReader | None = None) -> list[str]:
    """스키마와 어휘 계약을 본다. 통과하면 이 내용이 쓴 어휘 참조 목록, 아니면 ContractViolation.
    증거를 인용하는 유형(research)은 evidence 로 증거를 읽는다."""
    schema = schema_for(artifact_type, contracts)
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    violations = [
        {
            "field": _pointer(error.absolute_path), "value": error.instance if not isinstance(error.instance, (dict, list)) else None,
            "kind": "schema", "message": error.message,
            "allowed": [str(item) for item in error.validator_value] if error.validator == "enum" else [],
            "contract": "brief" if artifact_type == "brief" else None, "vocab": None,
        }
        for error in sorted(validator.iter_errors(data), key=lambda error: _pointer(error.absolute_path))
    ]
    if violations:
        if artifact_type == "performance_summary":
            # 스키마 검사 오류에는 캠페인 원문이 있을 수 있다. 재시도와 감사 기록에는 규칙만 보낸다.
            for item in violations:
                item.update(value=None, message="성과 요약의 필수 항목, 형식과 글자 수를 확인해 주세요.")
        raise ContractViolation(violations)
    result = Check(contracts, evidence)
    spec = TYPES[artifact_type]
    if spec.check is not None:
        spec.check(data, result)
    if result.violations:
        raise ContractViolation(result.violations)
    return sorted(result.refs)


def warnings(artifact_type: str, data: dict) -> list[dict]:
    """그 버전에 실린 경고. 경고를 내지 않는 유형은 빈 목록이다."""
    spec = TYPES.get(artifact_type)
    return list(spec.warnings(data)) if spec and spec.warnings else []


def violations(artifact_type: str, data: dict, contracts: ContractSet) -> list[dict]:
    """그 유형의 어휘·글자 검사만 돌려 위반 목록을 돌려준다(스키마는 보지 않는다). 계산기의 lint 가 저장 검사와 같은 규칙을 쓴다."""
    result = Check(contracts)
    TYPES[artifact_type].check(data, result)
    return result.violations
