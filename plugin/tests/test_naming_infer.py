"""네이밍 규칙 추론(PRD §7.2 온보딩): 예시 이름 20개에서 구분자·순서·대소문자·코드 표를 뽑는다."""
from __future__ import annotations

import pytest

from haven_marketing.contracts import naming_infer, store

CHANNELS = ("meta", "google", "naver", "kakao")
OBJECTIVES = ("conv", "traffic")
EXAMPLES = [
    f"acme_{CHANNELS[index % 4]}_{OBJECTIVES[index % 2]}_promo{index:02d}_2612{index + 1:02d}" for index in range(20)
]


def test_twenty_names_give_separator_order_case_and_code_tables():
    result = naming_infer.infer(EXAMPLES)
    proposal, report = result["rules"], result["report"]
    assert (proposal["separator"], proposal["case"], proposal["charset"]) == ("_", "lower", "ascii")
    assert proposal["levels"]["campaign"] == ["token1", "channel", "token3", "token4", "date"]
    assert proposal["tokens"]["token1"] == {"kind": "code"} and sorted(proposal["codes"]["token1"]) == ["acme"]
    assert sorted(proposal["codes"]["channel"]) == sorted(CHANNELS)
    assert sorted(proposal["codes"]["token3"]) == sorted(OBJECTIVES)
    assert proposal["tokens"]["token4"] == {"kind": "free"}  # 값이 20종이라 코드 표가 아니다
    assert proposal["tokens"]["date"] == {"kind": "date", "format": "YYMMDD"}
    assert (report["examples"], report["matched"], report["unmatched"], report["problems"]) == (20, 20, [], [])
    store.validate("naming_rules", proposal)  # 그대로 계약으로 저장할 수 있다
    assert proposal["levels"]["ad"] == store.default("naming_rules")["levels"]["ad"]  # 다른 단계는 그대로


def test_names_that_do_not_fit_are_reported_not_hidden():
    result = naming_infer.infer([*EXAMPLES, "acme-odd-one", "justoneword"])
    assert result["report"]["matched"] == 20
    assert result["report"]["unmatched"] == ["acme-odd-one", "justoneword"]


def test_another_separator_upper_case_and_korean_are_detected():
    names = [f"ACME-META-봄세일{index}-2026{index + 1:02d}15-{index + 1:03d}" for index in range(6)]
    result = naming_infer.infer(names, level="ad_set")
    proposal = result["rules"]
    assert (proposal["separator"], proposal["case"], proposal["charset"]) == ("-", "upper", "ascii_korean")
    assert proposal["levels"]["ad_set"] == ["token1", "channel", "token3", "date", "seq"]
    assert proposal["tokens"]["date"] == {"kind": "date", "format": "YYYYMMDD"}
    assert proposal["tokens"]["seq"] == {"kind": "seq", "digits": 3}
    assert "META" in proposal["codes"]["channel"]
    assert result["report"]["problems"] == []
    store.validate("naming_rules", proposal)


def test_pasted_csv_takes_the_first_column_and_drops_the_header():
    text = "캠페인 이름,예산\n" + "\n".join(f"{name},1000" for name in EXAMPLES[:5]) + "\n\n"
    assert naming_infer.parse_examples(text) == EXAMPLES[:5]
    assert naming_infer.parse_examples("\n".join(EXAMPLES[:3])) == EXAMPLES[:3]


def test_too_little_to_infer_from_is_refused():
    with pytest.raises(store.ContractError, match="2개 이상"):
        naming_infer.infer(["acme_meta"])
    with pytest.raises(store.ContractError, match="구분자"):
        naming_infer.infer(["alpha", "beta", "gamma"])
    with pytest.raises(store.ContractError, match="없는 이름 단계"):
        naming_infer.infer(EXAMPLES, level="keyword")
