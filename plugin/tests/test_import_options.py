"""CSV 가져오기의 옵션(부록 F·I): 요청이 정한 것이 프리셋보다 먼저다, 모호한 열은 고르지 않는다, 통화를 적는다, 타입이 틀린 옵션은 받지 않는다."""
from __future__ import annotations

import pytest
from test_imports import PERFORMANCE, USER, body, refused, where

from haven_marketing import imports
from haven_marketing.evidence import store as evidence


def test_what_the_request_says_comes_before_the_preset(acme):
    """프리셋은 후보일 뿐이다: 사용자가 정한 매핑과 상수가 프리셋의 상수를 이긴다. 다른 채널의 줄이 프리셋의 채널로 읽히지 않는다."""
    exported = "date,src,spend,impressions,clicks,conversions\n2026-01-01,google,900,1000,10,1\n"
    mapped = imports.run("acme", body(exported, preset="meta", mapping={"channel": "src"}), USER)
    assert (mapped["mapping"]["channel"], mapped["constants"], mapped["preview"][0]["channel"]) == ("src", {}, "google")
    assert imports.table("acme", mapped["evidence_id"])["rows"][0]["channel"] == "google"
    # 매핑을 주지 않아도 같다: 파일에 채널 열이 있으면 프리셋의 상수가 그 열을 덮지 않는다.
    named = "date,channel,spend,impressions,clicks,conversions\n2026-01-01,google,900,1000,10,1\n"
    kept = imports.run("acme", body(named, preset="meta"), USER)
    assert (kept["mapping"]["channel"], kept["constants"], kept["preview"][0]["channel"]) == ("channel", {}, "google")
    assert imports.table("acme", kept["evidence_id"])["rows"][0]["channel"] == "google"
    # 사용자가 상수를 직접 정하면 그 값이 파일의 열보다 먼저다(사용자가 정한 것이다).
    forced = imports.run("acme", body(named, constants={"channel": "meta"}, dry_run=True), USER)
    assert ("channel" not in forced["mapping"], forced["preview"][0]["channel"]) == (True, "meta")
    # 요청의 상수는 비어 있어도 프리셋의 상수를 대신한다: 채널 열이 없으면 채울 것으로 돌아온다.
    emptied = imports.run("acme", body("date,spend,conversions\n2026-01-01,900,1\n", preset="meta", constants={}, dry_run=True), USER)
    assert emptied["constants"] == {} and emptied["missing"] == ["channel"]
    chosen = imports.run("acme", body("date,spend,conversions\n2026-01-01,900,1\n", preset="meta", constants={"channel": "google"},
                                      dry_run=True), USER)
    assert chosen["preview"][0]["channel"] == "google"
    with pytest.raises(ValueError, match="mapping 과 constants 가 같은 열"):
        imports.run("acme", body(exported, mapping={"channel": "src"}, constants={"channel": "meta"}), USER)


def test_columns_that_differ_only_in_case_are_never_picked_silently(acme):
    """`spend` 와 `Spend` 가 함께 있으면 이름으로 고르지 않는다: 어느 열인지 사용자가 정한다. 조용히 0 이 되는 지출이 없다."""
    twice = "date,channel,spend,Spend,conversions\n2026-01-01,meta,900,0,1\n"
    preview = imports.run("acme", body(twice, dry_run=True), USER)
    assert preview["missing"] == ["spend"] and "spend" not in preview["mapping"] and preview["unmapped"] == ["spend", "Spend"]
    assert where(refused(twice)) == [(1, "spend", "missing_column")]
    picked = imports.run("acme", body(twice, mapping={"spend": "spend"}), USER)
    assert picked["preview"][0]["spend"] == 900


def test_the_imported_table_records_the_currency_its_amounts_are_in(acme):
    """가져온 금액은 그때의 프로젝트 통화다(부록 I). 표가 그 통화를 적어 두고, 다른 통화의 플랜은 그 값을 쓰지 못한다."""
    saved = imports.run("acme", body(PERFORMANCE), USER)
    assert saved["currency"] == "KRW" and imports.table("acme", saved["evidence_id"])["currency"] == "KRW"
    assert imports.list_all("acme")[0]["currency"] == "KRW"


@pytest.mark.parametrize("change, message", [
    ({"preset": []}, "preset"), ({"preset": {"meta": 1}}, "preset"), ({"dry_run": "false"}, "dry_run"), ({"dry_run": 0}, "dry_run"),
    ({"mapping": ["date"]}, "mapping"), ({"constants": "meta"}, "constants"), ({"channel_map": [1]}, "channel_map"),
])
def test_options_of_the_wrong_type_are_bad_requests_not_guesses(api, acme, change, message):
    before = len(evidence.list_all("acme"))
    assert message in api.post("/projects/acme/imports", body(PERFORMANCE, **change), status=400)["error"]
    assert len(evidence.list_all("acme")) == before  # "false" 나 0 이 저장으로도 미리보기로도 읽히지 않는다
