"""CSV 가져오기의 옵션(부록 F·I): 요청이 정한 것이 프리셋보다 먼저다, 모호한 열은 고르지 않는다, 통화를 적는다, 타입이 틀린 옵션은 받지 않는다."""
from __future__ import annotations

import pytest
from test_imports import PERFORMANCE, TWO_GROUP, USER, body, geo_csv, refused, where

from haven_marketing import imports
from haven_marketing.evidence import store as evidence
from haven_marketing.state import projects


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
    assert where(refused(twice)) == [(1, "spend", "ambiguous_column")]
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


def test_a_preset_constant_does_not_stand_in_for_an_ambiguous_column(acme):
    """`channel` 과 `Channel` 이 함께 있는 파일: 열이 없는 것이 아니라 고르지 못한 것이다. 프리셋의 상수(meta)가 그 자리를 채우지 않는다."""
    twice = "date,channel,Channel,spend,impressions,clicks,conversions\n2026-01-01,google,google,900,1000,10,1\n"
    preview = imports.run("acme", body(twice, preset="meta", dry_run=True), USER)
    assert (preview["missing"], preview["constants"], preview["preview"]) == (["channel"], {}, [])
    (problem,) = refused(twice, preset="meta")
    assert (problem["line"], problem["column"], problem["kind"], problem["allowed"]) == (1, "channel", "ambiguous_column", ["channel", "Channel"])
    assert imports.list_all("acme") == []
    # 필수가 아닌 열도 같다(조용히 빠지는 매출이 없다). 사용자가 고르면 읽는다.
    optional = "date,channel,spend,conversions,revenue,Revenue\n2026-01-01,google,900,1,5000,0\n"
    assert imports.run("acme", body(optional, dry_run=True), USER)["missing"] == ["revenue"]
    assert where(refused(optional)) == [(1, "revenue", "ambiguous_column")]
    picked = imports.run("acme", body(twice, preset="meta", mapping={"channel": "Channel"}), USER)
    assert (picked["constants"], picked["preview"][0]["channel"]) == ({}, "google")
    # 프리셋의 후보 둘이 함께 있는 파일도 같다: 결과 3건과 구매 1건 가운데 어느 것이 전환인지 고르지 않는다.
    both = "Day,Amount spent,Results,Purchases\n2026-01-01,900,3,1\n"
    assert imports.run("acme", body(both, preset="meta", dry_run=True), USER)["missing"] == ["conversions"]
    (problem,) = refused(both, preset="meta")
    assert (problem["column"], problem["kind"], problem["allowed"]) == ("conversions", "ambiguous_column", ["Results", "Purchases"])
    assert imports.run("acme", body(both, preset="meta", mapping={"conversions": "Purchases"}), USER)["preview"][0]["conversions"] == 1


@pytest.mark.parametrize("header", ["Amount spent (KRW)", "amount spent (krw)", "spend_krw", "Amount spent KRW"])
def test_a_money_column_named_in_another_currency_is_not_stored_as_the_project_currency(acme, header):
    """프로젝트 통화가 USD 인데 금액 열 이름이 KRW 라고 밝힌 파일: 900 원이 900 달러로 저장되지 않는다(환산하지 않는다)."""
    projects.update("acme", {"currency": "USD"}, USER)
    rows = "impressions,clicks,conversions\n2026-01-01,{},1000,10,1\n".format
    mapped = {"constants": {"channel": "meta"}, "mapping": {"spend": header}, "currency": "USD"}  # 사용자는 달러 파일이라고 확인했다
    # 사용자가 매핑한 열, 그 미리보기, 프리셋이 이름으로 찾은 열(대소문자 무시)이 같다.
    tried = [(f"date,{header}," + rows(900), mapped), (f"date,{header}," + rows(900), {**mapped, "dry_run": True})]
    if header.casefold() == "amount spent (krw)":
        tried.append((f"Day,{header},Impressions,Link clicks,Purchases\n2026-01-01,900,1000,10,1\n", {"preset": "meta", "currency": "USD"}))
    for text, options in tried:
        (problem,) = refused(text, **options)
        assert (problem["line"], problem["column"], problem["kind"], problem["value"], problem["allowed"]) == (
            1, "spend", "currency_mismatch", header, ["USD"])
    assert imports.list_all("acme") == []
    # 같은 통화라고 밝힌 열과, 통화를 밝히지 않은 열은 받는다(뒤의 것은 프로젝트 통화로 본다: 부록 I 의 한계).
    for name in (header.replace("KRW", "USD").replace("krw", "usd"), "Amount spent"):
        saved = imports.run("acme", body(f"date,{name}," + rows(900), constants={"channel": "meta"}, mapping={"spend": name}, currency="USD"), USER)
        assert (saved["currency"], saved["preview"][0]["spend"]) == ("USD", 900)


def test_the_revenue_of_a_lift_file_is_checked_the_same_way(acme):
    named = "group,users,conversions,Revenue (USD),spend\ntest,10000,1200,12000,600000\ncontrol,10000,1000,10000,\n"
    assert where(refused(named, kind="lift_two_group", mapping={"revenue": "Revenue (USD)"})) == [(1, "revenue", "currency_mismatch")]


def test_a_number_past_the_input_limit_is_refused_with_its_cell(acme):
    for cell in ("60599999999998990", "99999999999999999999.99"):
        assert where(refused(f"date,channel,spend,conversions\n2026-01-01,meta,{cell},1\n")) == [(2, "spend", "format")]


def test_a_currency_written_with_look_alike_letters_is_read_the_way_the_mapping_reads_it(acme):
    """열 이름의 K 가 켈빈 기호(U+212A)여도, 전각 글자여도 통화 코드로 읽는다: 열을 찾는 것과 통화를 찾는 것이 같은 정규화를 쓴다."""
    projects.update("acme", {"currency": "USD"}, USER)
    kelvin = "Amount spent (\u212aRW)"
    exported = f"Day,{kelvin},Impressions,Link clicks,Purchases\n2026-01-01,900,1000,10,1\n"
    for more in ({}, {"dry_run": True}):  # 프리셋이 `Amount spent (KRW)` 로 알아보고 고른 열이다
        (problem,) = refused(exported, preset="meta", currency="USD", **more)
        assert (problem["column"], problem["kind"], problem["value"], problem["allowed"]) == ("spend", "currency_mismatch", kelvin, ["USD"])
    wide = "지출 (\uff2b\uff32\uff37)"  # 전각 ＫＲＷ
    own = f"date,channel,{wide},conversions\n2026-01-01,meta,900,1\n"
    assert where(refused(own, mapping={"spend": wide}, currency="USD")) == [(1, "spend", "currency_mismatch")]
    assert imports.list_all("acme") == []
    # 같은 정규화로 열도 찾는다: 전각으로 적은 표준 열 이름은 그 열이다.
    full = "date,channel,\uff53\uff50\uff45\uff4e\uff44,conversions\n2026-01-01,meta,900,1\n"
    assert imports.run("acme", body(full, currency="USD", dry_run=True), USER)["mapping"]["spend"] == "\uff53\uff50\uff45\uff4e\uff44"


@pytest.mark.parametrize("kind, text", [("performance", PERFORMANCE), ("lift_two_group", TWO_GROUP), ("lift_geo", geo_csv())])
def test_the_user_confirms_the_currency_of_every_file(acme, api, kind, text):
    """통화의 보증은 사용자의 확인이다(부록 I): 요청의 `currency` 가 없으면 받지 않고, 프로젝트 통화와 다르면 저장하지 않는다."""
    confirmed = body(text, kind)
    assert confirmed["currency"] == "KRW" and api.post("/projects/acme/imports", {**confirmed, "dry_run": True})["currency"] == "KRW"
    for wrong in ({key: value for key, value in confirmed.items() if key != "currency"}, {**confirmed, "currency": None},
                  {**confirmed, "currency": "krw"}, {**confirmed, "currency": "KRWW"}, {**confirmed, "currency": 410}):
        for more in ({}, {"dry_run": True}):
            assert "currency" in api.post("/projects/acme/imports", {**wrong, **more}, status=400)["error"]
    for more in ({}, {"dry_run": True}):
        (problem,) = api.post("/projects/acme/imports", {**confirmed, "currency": "USD", **more}, status=422)["violations"]
        assert (problem["field"], problem["kind"], problem["value"], problem["allowed"]) == ("/currency", "currency_mismatch", "USD", ["KRW"])
    assert imports.list_all("acme") == []
    assert api.post("/projects/acme/imports", confirmed)["evidence_id"]
