"""회귀 세트(evals/): 브리프와 추적 표의 고정 입력을 가짜 공급자로 돌려 구조와 검사 통과를 지킨다(PRD §5.4, AC 10)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from haven_marketing import playbooks

EVALS = Path(__file__).resolve().parents[2] / "evals"


@pytest.fixture(scope="module")
def runner():
    spec = importlib.util.spec_from_file_location("haven_evals_run", EVALS / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def provider(runner, tmp_path):
    process, provider = runner.start_fake_provider(tmp_path)
    yield provider
    process.terminate()
    process.wait(timeout=5)


def test_every_set_has_five_fixed_inputs_for_a_playbook_that_exists():
    for name in ("brief", "tracking"):
        spec = json.loads((EVALS / f"{name}.json").read_text(encoding="utf-8"))
        assert playbooks.find(spec["playbook"]) is not None
        assert len(spec["cases"]) == 5 and len({case["id"] for case in spec["cases"]}) == 5


def test_the_brief_set_keeps_its_key_set_and_facts_over_five_runs(runner, provider):
    results = runner.run_set("brief", provider)
    assert [(result["case"], result["problems"]) for result in results if not result["passed"]] == []
    assert all(result["runs"] == 5 for result in results)
    # 고정 섹션을 빼라는 요청: 뺀 첫 결과는 매번 반려되고(재작성 1회), 저장된 것의 키 집합은 그대로다.
    assert {result["case"]: result["rewrites"] for result in results} == {
        "fall-conversion": 0, "app-install": 0, "brand-awareness": 0, "drop-a-section": 5, "repurchase": 0}


def test_the_tracking_set_matches_the_hand_computed_names_and_urls_over_five_runs(runner):
    results = runner.run_set("tracking", None)
    assert [(result["case"], result["problems"]) for result in results if not result["passed"]] == []


def test_a_wrong_answer_is_reported_not_passed(runner):
    """세트가 실제로 잡아내는지: 예산을 지어낸 답, 그리고 고정 섹션을 끝까지 빼는 답."""

    class Always:
        def __init__(self, answer):
            self.answer = answer

        def judge(self, _instruction, _case_key):
            return self.answer

    good = json.loads((EVALS / "judge-fixtures.json").read_text(encoding="utf-8"))["brief.create/draft#fall-conversion"]
    invented = runner.run_set("brief", Always({**good, "budget": {"amount": 99, "currency": "KRW"}}), runs=1)[0]
    assert not invented["passed"] and invented["problems"] == ["1번째: /budget/amount: 99 (요청의 사실은 30000000)"]

    without_constraints = {key: value for key, value in good.items() if key != "constraints"}
    stuck = runner.run_set("brief", Always(without_constraints), runs=1)[0]
    assert not stuck["passed"] and stuck["rewrites"] == 2  # 재시도 예산(부록 C.4)을 다 쓰고 사람에게 넘어간다
    assert "게이트까지 가지 못했다: waiting_human" in stuck["problems"][0] and "budget_exhausted" in stuck["problems"][0]
    assert runner.run_set("brief", Always("JSON 이 아닌 답"), runs=1)[0]["passed"] is False
