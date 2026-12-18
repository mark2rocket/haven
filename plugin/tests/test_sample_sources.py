"""설치 샘플의 수치와 근거. 실제 프로젝트의 자유 서술에는 이 규칙을 적용하지 않는다."""
import json
import re

import pytest

from haven_marketing import sample
from haven_marketing.contracts import recalc
from haven_marketing.evidence import store as evidence
from haven_marketing.state import versions
from haven_marketing.state.workspace import Workspace

ASSUMPTION = "가정 · 확실성 낮음"

# 한글 수사는 단위나 분수 등과 묶어 읽는다. 단독 '일', '이', '한' 등은 일반 문구에도 흔하다.
_DIGITS = r"\d+(?:[,，]\d{3})*(?:[.．]\d+)?(?:[천만억조]+)?"
_SINO = r"[영공일이삼사오육칠팔구십백천만억조]+"
_ONES = r"한|두|세|네|다섯|여섯|일곱|여덟|아홉"
_NATIVE = rf"(?:(?:열|스물|서른|마흔|쉰|예순|일흔|여든|아흔)(?:{_ONES})?|스무|{_ONES})"
_CARDINAL = rf"(?:{_SINO}(?: *점 *{_SINO})?|{_NATIVE})"
_UNIT = r"(?:[%％]|퍼센트|프로|할|배|명|건|회|번|개(?:월)?|가지|원|세|대|년|월|달|주일|주|일|시간|분|초)"
_FRACTION = rf"(?:{_SINO} *분의 *{_SINO}|{_NATIVE}에 *{_NATIVE})"
# '이 프로젝트'의 '프로'처럼 단위가 다른 단어의 첫 부분일 때는 제외한다.
_AFTER_UNIT = r"(?=[^가-힣]|$|[은는이가을를의에도만와과로다씩당간중여짜]|부터|까지|으로|미만|초과|였다|입니다)"
# '구분' 등은 하나의 낱말로 본다. 수량으로 쓸 때는 '구 분', '세 대'처럼 띄운다.
_KOREAN = (
    rf"(?<![가-힣])(?:{_FRACTION}|(?!구분|이번|이달|세대){_CARDINAL} *{_UNIT}{_AFTER_UNIT}"
    rf"|[일이삼사오육칠팔구]?[십백천만억](?:{_SINO})?(?=이다|입니다|이상|이하|\W|$)"
    rf"|절반|반수|과반|하루|이틀|사흘|나흘)"
)
_AMOUNT = rf"(?:{_DIGITS}(?: *{_UNIT})?|{_KOREAN})"
_RANGE = rf"{_AMOUNT}(?: *(?:[-–—~～]|중) *{_AMOUNT})?"

# 표시 하나가 제외하는 범위는 수량 하나다. 날짜 구간과 연령별 비율은 각각 한 주장이다.
_MARKED = re.compile(
    rf"(?:\d{{4}}-\d{{2}}-\d{{2}}부터 \d{{4}}-\d{{2}}-\d{{2}}까지"
    rf"|{_AMOUNT} 직장인의 비율은 {_AMOUNT}"
    rf"|{_RANGE}(?: 직장인)?)(?: 이상| 이하| 미만| 초과)?"
    rf"(?:입니다|이다|다)?[ \t]*\({re.escape(ASSUMPTION)}\)"
)


def _numbers(value, path=()):
    """구조화된 수치와 표시가 붙지 않은 수량 표현을 찾는다."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"id", "segment_id", "kpi_id", "message_id", "hypothesis_id", "fact_ids", "evidence_ids"}:
                continue
            yield from _numbers(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _numbers(child, (*path, index))
    elif isinstance(value, str):
        rest = _MARKED.sub(" ", value)
        if recalc.has_number(rest) or re.search(_KOREAN, rest):
            yield path, value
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
            pytest.fail(f"근거 없는 수치 {path}: {value}")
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
        pytest.fail(f"근거 없는 수치 {path}: {value}")


@pytest.mark.parametrize("text", [
    '“30대 직장인입니다 (가정 · 확실성 낮음).” 재구매율은 25–38%다.',
    "30대 직장인 (가정 · 확실성 낮음).재구매율은 28.5%다.",
    "30대 직장인 (가정 · 확실성 낮음)！재구매율은 ２８.５％다.",
    "30대 직장인 (가정 · 확실성 낮음), 재구매율 25%",
    "구매자의 절반이 재구매했다.",
])
def test_an_assumption_cannot_cover_another_claim(text):
    assert list(_numbers(text)) == [((), text)]


def test_each_quantity_can_have_its_own_label():
    assert not list(_numbers(f"30대 직장인입니다 ({ASSUMPTION}), 재구매율 28.5% ({ASSUMPTION})"))


@pytest.mark.parametrize("quantity", [
    "삼십 퍼센트", "삼분의 일", "두 달", "이십오 점 오 퍼센트", "사분의 삼", "열두 달", "스물세 명",
    "삼십대", "열에 아홉", "삼십", "한 달", "일주일", "두 배", "백이십 명", "십만 원", "열 명 중 세 명",
    "120명", "1,200건", "25.5–38.5%", "２５．５％～３８．５％", "2.5개월", "3만 원",
])
def test_only_the_labeled_quantity_is_exempt(quantity):
    assert list(_numbers(f"30대 직장인 ({ASSUMPTION}). 예상 {quantity}이다."))
    assert not list(_numbers(f"{quantity} ({ASSUMPTION})"))
    assert list(_numbers(f"가입자 10명, 예상 {quantity} ({ASSUMPTION})"))


def test_non_numeric_korean_words_do_not_require_a_label():
    text = ("일정 변경, 일반 구매자, 주문 수집, 이익, 구매 이유, 구독 기간, 첫 주문, "
            "이번 달, 이달의 차, 고객 구분, 세대별 비교, 조사 대상, 이 프로젝트, 이 주제, 한 주기를")
    assert not list(_numbers(text))
