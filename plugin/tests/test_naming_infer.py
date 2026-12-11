"""네이밍 규칙 추론(PRD §7.2 온보딩): 예시 이름 20개에서 구분자·순서·대소문자·코드 표를 뽑는다."""
from __future__ import annotations

from datetime import date

import pytest

from haven_marketing.contracts import naming_infer, store

CHANNELS = ("meta", "google", "naver", "kakao")
OBJECTIVES = ("conv", "traffic")
TODAY = date(2026, 12, 11)
EXAMPLES = [
    f"acme_{CHANNELS[index % 4]}_{OBJECTIVES[index % 2]}_promo{index:02d}_2612{index + 1:02d}" for index in range(20)
]


def test_twenty_names_give_separator_order_case_and_code_tables():
    result = naming_infer.infer(EXAMPLES, today=TODAY)
    proposal, report = result["rules"], result["report"]
    assert (proposal["separator"], proposal["case"], proposal["charset"]) == ("_", "lower", "ascii")
    # 값이 기존 코드 표에 다 있는 자리는 그 토큰이고, 그 사이에 하나 남은 자리는 이 단계의 기존 자유값 토큰이다.
    assert proposal["levels"]["campaign"] == ["brand", "channel", "objective", "token4", "date"]
    assert proposal["tokens"]["brand"] == {"kind": "free"} and "brand" not in proposal["codes"]
    assert proposal["tokens"]["token4"] == {"kind": "free"}  # 값이 20종이라 코드 표가 아니다
    assert proposal["tokens"]["date"] == {"kind": "date", "format": "YYMMDD"}
    assert (report["examples"], report["matched"], report["unmatched"], report["problems"]) == (20, 20, [], [])
    assert report["changes"] == ["새 토큰 token4 (free)", "campaign 단계의 토큰 순서: brand · channel · objective · date → brand · channel · objective · token4 · date"]
    store.validate("naming_rules", proposal)  # 그대로 계약으로 저장할 수 있다
    assert proposal["levels"]["ad"] == store.default("naming_rules")["levels"]["ad"]  # 다른 단계는 그대로


def test_inference_never_drops_or_redefines_what_the_examples_do_not_mention():
    """발견 8: 예시에 없는 기존 코드를 지우지 않고, 다른 단계가 함께 쓰는 토큰의 모양을 바꾸지 않는다."""
    default = store.default("naming_rules")
    names = [f"acme_{('meta', 'google')[index % 2]}_conv_26{index % 12 + 1:02d}15" for index in range(20)]
    proposal = naming_infer.infer(names, today=TODAY)["rules"]
    assert proposal["levels"]["campaign"] == default["levels"]["campaign"]  # 같은 순서: 바뀌는 것이 없다
    assert proposal["codes"] == default["codes"] and proposal["tokens"] == default["tokens"]  # kakao·naver, aware·lead·app 이 남는다
    assert naming_infer.infer(names, today=TODAY)["report"]["changes"] == []

    # ad_set 예시의 날짜가 YYYYMMDD 여도 campaign·ad 가 쓰는 date 토큰(YYMMDD)은 그대로다. 새 토큰이 생긴다.
    ad_sets = [f"women30_{('feed', 'story', 'reels')[index % 3]}_202612{index + 1:02d}" for index in range(9)]
    result = naming_infer.infer(ad_sets, level="ad_set", today=TODAY)
    assert result["rules"]["levels"]["ad_set"] == ["audience", "placement", "date_yyyymmdd"]
    assert result["rules"]["tokens"]["date"] == default["tokens"]["date"]
    assert result["rules"]["tokens"]["date_yyyymmdd"] == {"kind": "date", "format": "YYYYMMDD"}
    assert sorted(result["rules"]["codes"]["placement"]) == sorted(default["codes"]["placement"])
    assert "새 토큰 date_yyyymmdd (date)" in result["report"]["changes"]
    store.validate("naming_rules", result["rules"])


def test_new_codes_are_added_to_the_existing_table_and_reported():
    names = [f"acme_{('meta', 'tiktok')[index % 2]}_{('conv', 'traffic')[index % 2]}_2612{index + 1:02d}" for index in range(10)]
    result = naming_infer.infer(names, today=TODAY)
    assert sorted(result["rules"]["codes"]["channel"]) == ["google", "kakao", "meta", "naver", "tiktok"]
    assert result["report"]["changes"] == ["channel 코드 추가: tiktok"]


def test_six_digit_numbers_far_from_today_are_a_serial_not_a_date():
    """발견 8: 100101… 은 2010년 날짜로도 읽히지만 집행 시기일 수 없으니 일련번호다."""
    names = [f"acme_meta_conv_{100101 + index}" for index in range(8)]
    proposal = naming_infer.infer(names, today=TODAY)["rules"]
    assert proposal["levels"]["campaign"] == ["brand", "channel", "objective", "seq"]
    assert proposal["tokens"]["seq"] == {"kind": "seq", "digits": 6}
    assert proposal["tokens"]["date"] == store.default("naming_rules")["tokens"]["date"]


def test_names_that_do_not_fit_are_reported_not_hidden():
    result = naming_infer.infer([*EXAMPLES, "acme-odd-one", "justoneword"], today=TODAY)
    assert result["report"]["matched"] == 20
    assert result["report"]["unmatched"] == ["acme-odd-one", "justoneword"]


def test_another_separator_upper_case_and_korean_are_detected():
    names = [f"ACME-META-봄세일{index}-2026{index + 1:02d}15-{index + 1:03d}" for index in range(6)]
    result = naming_infer.infer(names, level="ad_set", today=TODAY)
    proposal = result["rules"]
    assert (proposal["separator"], proposal["case"], proposal["charset"]) == ("-", "upper", "ascii_korean")
    assert proposal["levels"]["ad_set"] == ["token1", "channel", "token3", "date_yyyymmdd", "seq"]
    assert proposal["tokens"]["date_yyyymmdd"] == {"kind": "date", "format": "YYYYMMDD"}
    assert proposal["tokens"]["date"] == {"kind": "date", "format": "YYMMDD"}  # 다른 단계가 쓰는 토큰은 그대로
    assert proposal["tokens"]["seq"] == {"kind": "seq", "digits": 3}
    assert sorted(proposal["codes"]["channel"]) == ["GOOGLE", "KAKAO", "META", "NAVER"]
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
