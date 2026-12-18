"""설치 샘플의 수치와 근거. 실제 프로젝트의 자유 서술에는 이 규칙을 적용하지 않는다."""
import json
import re

from haven_marketing import sample
from haven_marketing.contracts import recalc
from haven_marketing.evidence import store as evidence
from haven_marketing.state import versions
from haven_marketing.state.workspace import Workspace

ASSUMPTION = "가정 · 확실성 낮음"


def _numbers(value, path=()):
    """숫자 필드와 글에 섞인 유니코드 수 문자를 찾는다. 한 문장의 표시로 다음 문장을 덮지 않는다."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"id", "segment_id", "kpi_id", "message_id", "hypothesis_id", "fact_ids", "evidence_ids"}:
                continue
            yield from _numbers(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _numbers(child, (*path, index))
    elif isinstance(value, str):
        for sentence in re.split(r"\n|(?<=[.!?。])\s+", value):
            if recalc.has_number(sentence):
                yield path, sentence
    elif type(value) in (int, float):
        yield path, value


def test_sample_sources_survive_the_playbooks(hermes):
    fixed = json.loads((sample.samples_dir() / "project/sample.json").read_text(encoding="utf-8"))
    project = sample.create()
    workspace = Workspace(project)
    items = {v["type"]: v for v in versions.list_versions(workspace)}

    def read(kind):
        item = items[kind]
        return versions.read_data(workspace, item["artifact_id"], item["version"])

    plan = read("media_plan")
    brief = read("brief")
    assert plan["brief_id"] == items["brief"]["artifact_id"]
    assert plan["period"] == brief["period"] and plan["total_budget"] == brief["budget"]["amount"]
    summary = plan["rationale"]["summary"]
    assert "브리프" in summary and "기간" in summary and "예산" in summary and ASSUMPTION in summary

    # 배분·예측은 저장 시 계산기 재실행과 대조한다. 여기서는 계산에 들어간 값의 출처를 본다.
    reasons = {row["channel"]: row["reason"] for row in plan["rationale"]["channels"]}
    inputs = {row["channel"]: row for row in fixed["mix"]["assume"]["channels"]}
    for row in plan["channels"]:
        proposed = inputs[row["channel"]]
        assert row["share"] == proposed["share"]
        reason = reasons[row["channel"]]
        assert "비중" in reason and ASSUMPTION in reason
        for key, given in row["assumptions"].items():
            if given is None:
                assert proposed[key] is None
                continue
            if given["source"] == "imported":
                assert proposed[key] is None
                source = evidence.get(project, given["evidence_id"])
                assert source["source_type"] == "local_file" and source["level"] == "L2"
                assert source["title"] in reason
            else:
                assert proposed[key] == given["value"]
                assert given["source"] == "llm_guess" and "추정" in reason, (row["channel"], key)

    report = read("research")
    strategy = read("strategy")
    assert strategy["research_id"] == items["research"]["artifact_id"]
    for data in (strategy, report):
        body = {k: v for k, v in data.items() if k not in {
            "schema_version", "playbook_version", "contract_versions", "brief_id", "research_id", "warnings"}}
        for path, value in _numbers(body):
            assert isinstance(value, str) and ASSUMPTION in value, (path, value)
    assert ASSUMPTION in strategy["positioning"]["benefit"]
    assert ASSUMPTION in strategy["positioning"]["reason_to_believe"]
    assert all(ASSUMPTION in row["proof"] for row in strategy["messages"])
    assert all(ASSUMPTION in row["then"] for row in strategy["hypotheses"])
    assert all(ASSUMPTION in row["text"] for row in report["inferences"])
    assert len(report["facts"]) == len(fixed["research"]["extract"]["facts"])
    for fact in report["facts"]:
        assert ASSUMPTION in fact["text"] and fact["evidence_ids"]
        for source_id in fact["evidence_ids"]:
            source = evidence.get(project, source_id)
            assert source["level"] == "L2" and fact["quote"] in source["text"]


def test_sample_numbers_have_a_visible_basis():
    fixed = json.loads((sample.samples_dir() / "project/sample.json").read_text(encoding="utf-8"))
    fixed.pop("$comment", None)  # 문서 절 번호
    # 설치 시 출처를 연결하는 구조화된 값은 위 테스트에서 확인한다.
    for path, value in _numbers(fixed):
        if path in {("brief", "draft", "budget", "amount"), ("brief", "draft", "period", "start"),
                    ("brief", "draft", "period", "end")}:
            continue
        if path[:2] == ("tracking", "items") and path[3:] == ("tokens", "date"):
            assert value == fixed["brief"]["draft"]["period"]["start"].replace("-", "")[2:]
            continue
        if len(path) == 5 and path[:3] == ("mix", "assume", "channels") and path[-1] in ("share", *recalc.ASSUMPTION_KEYS):
            assert type(value) in (int, float)
            continue
        if path[:3] == ("content", "score", "scores") and path[4:] in {("fit",), ("feasibility",)}:
            assert ASSUMPTION in fixed["content"]["score"]["scores"][path[3]]["reason"]
            continue
        assert isinstance(value, str) and ASSUMPTION in value, (path, value)
