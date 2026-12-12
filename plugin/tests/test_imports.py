"""CSV 가져오기(부록 F의 M3 표, I절): 검증, 믿을 수 없는 입력의 방어, 증거 저장, REST."""
from __future__ import annotations

import base64
import json
import re

import pytest
from conftest import read_log
from test_rest_api import _documented_rows, _keys

from haven_marketing import calc, import_checks, imports
from haven_marketing.contracts import recalc
from haven_marketing.contracts import store as contracts_store
from haven_marketing.evidence import store as evidence
from haven_marketing.state import layout
from haven_marketing.state.workspace import Ctx, StateError

USER = Ctx(actor="user")
PERFORMANCE = """date,channel,campaign,spend,impressions,clicks,conversions,revenue
2026-11-01,meta,fall_sale,100000,50000,1000,20,400000
2026-11-01,google,brand,50000,10000,500,10,

2026-11-02,meta,fall_sale,"120,000.50",60000,1200,25.5,500000
"""
TWO_GROUP = """group,users,conversions,revenue,spend
test,6000,700,7000000,400000
test,4000,500,5000000,200000
control,10000,1000,10000000,
"""


def geo_csv(geos: int = 4, pre_days: int = 2, post_days: int = 2, conversions: int = 30) -> str:
    """집단마다 지역 `geos` 개, 사전·사후 며칠씩."""
    lines = ["date,geo,group,period,conversions,spend,revenue"]
    for group in ("test", "control"):
        for index in range(geos):
            for day in range(pre_days):
                lines.append(f"2026-10-{day + 1:02d},{group}{index},{group},pre,{conversions},0,0")
            for day in range(post_days):
                lines.append(f"2026-11-{day + 1:02d},{group}{index},{group},post,{conversions},1000,0")
    return "\n".join(lines) + "\n"


def body(text: str | bytes, kind: str = "performance", **more) -> dict:
    raw = text if isinstance(text, bytes) else text.encode("utf-8")
    return {"kind": kind, "file_name": "export.csv", "content_base64": base64.b64encode(raw).decode("ascii"), "currency": "KRW", **more}


def refused(text: str | bytes, kind: str = "performance", **more) -> list[dict]:
    before = (evidence.list_all("acme"), len(read_log()))
    with pytest.raises(imports.ImportRefused) as caught:
        imports.run("acme", body(text, kind, **more), USER)
    assert (evidence.list_all("acme"), len(read_log())) == before  # 오류가 있는 파일은 아무것도 남기지 않는다
    return caught.value.violations


def where(violations: list[dict]) -> list[tuple]:
    return [(item["line"], item["column"], item["kind"]) for item in violations]


# ---- 저장 ----


def test_a_valid_performance_file_is_saved_as_evidence_with_the_original_bytes(acme):
    before = len(read_log())
    saved = imports.run("acme", body(PERFORMANCE), USER)

    assert (saved["rows"], saved["level"], saved["dry_run"], saved["encoding"]) == (3, "L1", False, "utf-8")
    assert saved["summary"] == {"date_from": "2026-11-01", "date_to": "2026-11-02", "channels": ["google", "meta"]}
    assert saved["mapping"] == {column: column for column in imports.COLUMNS["performance"]} and saved["unmapped"] == []
    folder = layout.evidence_dir("acme", saved["evidence_id"])
    assert (folder / "source.csv").read_bytes() == PERFORMANCE.encode("utf-8")
    table = json.loads((folder / "table.json").read_text(encoding="utf-8"))
    assert table["kind"] == "performance" and table["columns"] == list(imports.COLUMNS["performance"]) and table["rounded_cells"] == []
    assert table["rows"][1] == {"line": 3, "date": "2026-11-01", "channel": "google", "campaign": "brand", "spend": 50000,
                                "impressions": 10000, "clicks": 500, "conversions": 10, "revenue": None}
    assert table["rows"][2]["line"] == 5 and table["rows"][2]["spend"] == 120000.5 and table["rows"][2]["conversions"] == 25.5

    stored = evidence.get("acme", saved["evidence_id"])
    assert (stored["source_type"], stored["level"], stored["intact"], stored["title"]) == ("local_file", "L1", True, "export.csv")
    assert stored["source_uri"] == "import:performance" and stored["meta"]["import"]["rows"] == 3
    lines = read_log()[before:]
    assert [line["action"] for line in lines] == ["evidence.saved", "import.completed"]
    assert lines[1]["target"] == {"kind": "evidence", "id": saved["evidence_id"]}
    assert lines[1]["detail"] == {"kind": "performance", "file": "export.csv", "rows": 3, "bytes": len(PERFORMANCE.encode()), "rounded": 0}
    assert [item["evidence_id"] for item in imports.list_all("acme")] == [saved["evidence_id"]]


def test_a_dry_run_validates_and_previews_but_saves_nothing(acme):
    checked = imports.run("acme", body(PERFORMANCE, dry_run=True), USER)
    assert (checked["dry_run"], checked["evidence_id"], checked["events"], checked["rows"]) == (True, None, [], 3)
    assert checked["preview"][0]["channel"] == "meta" and evidence.list_all("acme") == []


def test_columns_are_mapped_by_request_then_preset_then_name(acme):
    exported = "Day,Campaign name,Amount spent (KRW),Impressions,Link clicks,Results,Memo\n2026-11-01,fall,1000,500,10,2,x\n"
    with_preset = imports.run("acme", body(exported, preset="meta", dry_run=True), USER)
    assert with_preset["mapping"] == {"date": "Day", "campaign": "Campaign name", "spend": "Amount spent (KRW)",
                                      "impressions": "Impressions", "clicks": "Link clicks", "conversions": "Results"}
    assert with_preset["constants"] == {"channel": "meta"} and with_preset["unmapped"] == ["Memo"]
    assert with_preset["preview"][0] == {"line": 2, "date": "2026-11-01", "channel": "meta", "campaign": "fall", "spend": 1000,
                                         "impressions": 500, "clicks": 10, "conversions": 2, "revenue": None}

    own = "날짜,매체,비용,전환\n2026-11-01,페북,1000,2\n"
    mapped = imports.run("acme", body(own, mapping={"date": "날짜", "channel": "매체", "spend": "비용", "conversions": "전환"},
                                      channel_map={"페북": "meta"}, dry_run=True), USER)
    assert mapped["preview"][0]["channel"] == "meta"
    assert where(refused(own, mapping={"date": "날짜", "channel": "매체", "spend": "비용", "conversions": "전환"})) == [
        (2, "channel", "vocab")]

    # 프리셋이 맞지 않는 파일: 미리보기는 오류가 아니라 채울 열을 돌려주고(매핑 화면), 사용자가 매핑하면 끝까지 간다.
    other = "Reporting date,Cost,Purchases\n2026-11-01,1000,2\n"
    unmatched = imports.run("acme", body(other, preset="meta", dry_run=True), USER)
    assert (unmatched["missing"], unmatched["mapping"], unmatched["preview"]) == (["date", "spend"], {"conversions": "Purchases"}, [])
    assert unmatched["unmapped"] == ["Reporting date", "Cost"] and unmatched["rows"] == 1 and with_preset["missing"] == []
    assert where(refused(other, preset="meta")) == [(1, "date", "missing_column"), (1, "spend", "missing_column")]
    finished = imports.run("acme", body(other, preset="meta", mapping={"date": "Reporting date", "spend": "Cost"}), USER)
    assert finished["evidence_id"] and finished["preview"][0]["channel"] == "meta"

    with pytest.raises(ValueError, match="없는 프리셋"):
        imports.run("acme", body(exported, preset="tiktok"), USER)
    with pytest.raises(ValueError, match="표준 열이 아니다"):
        imports.run("acme", body(PERFORMANCE, mapping={"cost": "spend"}), USER)
    assert where(refused(PERFORMANCE, mapping={"spend": "없는 열"})) == [(1, "spend", "missing_column")]


def test_the_presets_are_candidates_that_have_not_been_confirmed_with_real_exports():
    presets = imports.presets()
    assert set(presets) == {"meta", "ga4"}
    for preset in presets.values():
        assert preset["verified"] is False  # 실제 내보내기 파일로 확인하면 그때 true 로 바꾼다
        assert set(preset["columns"]) <= set(imports.COLUMNS["performance"])


# ---- 긴 소수 ----


def test_long_decimals_are_rounded_for_use_and_kept_as_they_were_in_the_source(acme):
    """매체 내보내기의 긴 소수는 거부하지 않는다: 금액 2자리·건수 2자리로 반올림(절반은 올림)해 쓰고 그 사실을 남긴다."""
    text = "date,channel,spend,conversions\n2026-11-01,meta,1000.125,3.14159\n2026-11-02,meta,2000.10,2\n"
    saved = imports.run("acme", body(text), USER)
    assert saved["rounded"] == 2
    assert saved["rounded_cells"] == [{"line": 2, "column": "spend", "from": "1000.125", "to": 1000.13},
                                      {"line": 2, "column": "conversions", "from": "3.14159", "to": 3.14}]
    assert [(item["kind"], item["value"]) for item in saved["warnings"]] == [("rounded", 2)]
    assert imports.table("acme", saved["evidence_id"])["rows"][0]["spend"] == 1000.13
    assert b"1000.125,3.14159" in (layout.evidence_dir("acme", saved["evidence_id"]) / "source.csv").read_bytes()
    assert imports.table("acme", saved["evidence_id"])["rounded_cells"] == saved["rounded_cells"]
    assert evidence.get("acme", saved["evidence_id"])["meta"]["import"]["rounded"] == 2
    assert read_log()[-1]["detail"]["rounded"] == 2

    # 정수여야 하는 열은 반올림하지 않는다
    assert where(refused("group,users,conversions,spend\ntest,100.5,10,1\ncontrol,100,10,\n", "lift_two_group")) == [
        (2, "users", "format")]


# ---- 믿을 수 없는 입력 ----


def test_files_past_the_limits_are_not_read(acme, monkeypatch):
    monkeypatch.setattr(imports, "MAX_BYTES", 200)
    assert where(refused(PERFORMANCE + "x" * 200)) == [(None, None, "too_large")]
    monkeypatch.setattr(imports, "MAX_BYTES", 5 * 1024 * 1024)
    monkeypatch.setattr(imports, "MAX_ROWS", 2)
    assert where(refused(PERFORMANCE)) == [(None, None, "too_large")]
    monkeypatch.setattr(imports, "MAX_ROWS", 50_000)
    assert where(refused("date,channel,spend,conversions\n2026-11-01,meta,1,1" + ",x" * 100 + "\n")) == [(None, None, "too_large")]
    assert where(refused(f"date,channel,campaign,spend,conversions\n2026-11-01,meta,{'가' * 1001},1,1\n")) == [(None, None, "too_large")]


def test_only_utf8_and_utf16_with_a_bom_are_read(acme):
    korean = "date,channel,campaign,spend,conversions\n2026-11-01,meta,가을 세일,1000,2\n"
    for raw, encoding in ((korean.encode("utf-8"), "utf-8"), (b"\xef\xbb\xbf" + korean.encode("utf-8"), "utf-8"),
                          (korean.encode("utf-16"), "utf-16")):
        checked = imports.run("acme", body(raw, dry_run=True), USER)
        assert (checked["encoding"], checked["preview"][0]["campaign"], checked["columns"][0]) == (encoding, "가을 세일", "date")
    assert where(refused(korean.encode("cp949"))) == [(None, None, "encoding")]
    assert where(refused(b"date,channel,spend,conversions\n2026-11-01,meta,1\x00,1\n")) == [(None, None, "encoding")]
    with pytest.raises(ValueError, match="base64"):
        imports.run("acme", {"kind": "performance", "file_name": "a.csv", "content_base64": "쉼표,뿐"}, USER)
    with pytest.raises(ValueError, match="kind"):
        imports.run("acme", body(PERFORMANCE, "creative_folder"), USER)


def test_the_file_name_is_only_a_record_and_never_a_path(acme, home):
    saved = imports.run("acme", {**body(PERFORMANCE), "file_name": "../../../.hermes/config\x00.yaml"}, USER)
    stored = evidence.get("acme", saved["evidence_id"])
    assert stored["title"] == "config.yaml" and saved["file_name"] == "config.yaml"
    folder = layout.evidence_dir("acme", saved["evidence_id"])
    assert sorted(path.name for path in folder.iterdir()) == ["meta.json", "source.csv", "table.json"]
    assert not (home / ".hermes").exists()
    windows = imports.run("acme", {**body(PERFORMANCE, dry_run=True), "file_name": "C:\\Users\\me\\..\\report.csv"}, USER)
    assert windows["file_name"] == "report.csv"


def test_only_plain_numbers_are_numbers_and_formula_like_text_stays_text(acme):
    """수식·부호·지수·기호가 붙은 칸은 수로 읽지 않는다. 글 칸은 글로만 저장하고 건수를 알린다."""
    head = "date,channel,campaign,spend,conversions\n"
    for cell, kind in (("=1+1", "format"), ("+100", "format"), ("-100", "negative"), ("1e3", "format"), ("₩1000", "format"),
                       ("12%", "format"), ("1,00", "format"), ("@SUM(A1)", "format"), ("0x10", "format"), ("NaN", "format"),
                       ("١٢٣", "format")):
        assert where(refused(f'{head}2026-11-01,meta,x,"{cell}",1\n')) == [(2, "spend", kind)], cell
    saved = imports.run("acme", body(f'{head}2026-11-01,meta,"=HYPERLINK(""http://evil.example"",""x"")",1000,1\n'
                                     f"2026-11-02,meta,@cmd,1000,1\n2026-11-03,meta,-sale,1000,1\n"), USER)
    rows = imports.table("acme", saved["evidence_id"])["rows"]
    assert rows[0]["campaign"] == '=HYPERLINK("http://evil.example","x")'  # 글 그대로다. 실행도 해석도 하지 않는다
    assert [(item["kind"], item["value"]) for item in saved["warnings"]] == [("formula_like", 3)]

    from haven_marketing import exports

    assert [exports._cell(row["campaign"])[0] for row in rows] == ["'", "'", "'"]  # 내보낼 때는 수식으로 읽히지 않게 한다


def test_a_broken_csv_is_refused_with_its_line(acme):
    assert where(refused("date,channel,spend,conversions\n")) == [(None, None, "format")]
    assert where(refused("date,date,spend,conversions\n2026-11-01,meta,1,1\n")) == [(None, None, "format")]
    assert where(refused("date,channel,spend,conversions\n2026-11-01,meta,1\n")) == [(2, None, "format")]
    assert where(refused('date,channel,spend,conversions\n2026-11-01,meta,"1,1\n')) == [(None, None, "format")]


# ---- 줄 단위 오류 ----


def test_errors_come_back_with_line_column_and_reason(acme):
    text = ("date,channel,campaign,spend,conversions\n"
            "2026/11/01,meta,a,1000,1\n"  # 날짜 형식
            "2026-11-02,tiktok,a,1000,1\n"  # 계약에 없는 채널
            "2026-11-03,meta,a,-5,1\n"  # 음수
            "2026-11-04,meta,a,,1\n"  # 빈 필수 값
            "2026-02-30,meta,a,1,1\n")  # 없는 날짜
    violations = refused(text)
    assert where(violations) == [(2, "date", "format"), (3, "channel", "vocab"), (4, "spend", "negative"),
                                 (5, "spend", "required"), (6, "date", "format")]
    assert violations[1]["allowed"] == ["google", "kakao", "meta", "naver"]
    assert (violations[1]["contract"], violations[1]["vocab"], violations[1]["value"]) == ("channel_vocab", "/channels", "tiktok")
    assert all(set(item) == {"field", "value", "kind", "message", "allowed", "contract", "vocab", "line", "column"} for item in violations)
    assert where(refused("date,channel,conversions\n2026-11-01,meta,1\n")) == [(1, "spend", "missing_column")]


def test_only_the_first_hundred_errors_are_reported(acme):
    text = "date,channel,spend,conversions\n" + "2026-11-01,meta,-1,1\n" * 150
    assert len(refused(text)) == import_checks.MAX_REPORTED == 100


def test_two_group_files_need_both_groups_and_sane_counts(acme):
    assert where(refused("group,users,conversions,spend\ntest,100,10,1000\n", "lift_two_group")) == [(None, "group", "missing_group")]
    assert where(refused("group,users,conversions,spend\ntest,100,10,\ncontrol,100,120,\n", "lift_two_group")) == [
        (2, "spend", "required"), (3, "conversions", "format")]
    assert where(refused("group,users,conversions,spend\ntest,0,0,1\ncontrol,10,1,\n", "lift_two_group")) == [(2, "users", "format")]
    assert where(refused("group,users,conversions,spend\nholdout,10,1,1\ncontrol,10,1,\n", "lift_two_group")) == [(2, "group", "format")]

    saved = imports.run("acme", body(TWO_GROUP, "lift_two_group"), USER)
    assert saved["warnings"] == [] and saved["summary"] == {"groups": {
        "test": {"users": 10000, "conversions": 1200}, "control": {"users": 10000, "conversions": 1000}}}
    small = imports.run("acme", body("group,users,conversions,spend\ntest,1000,99,1\ncontrol,1000,120,\n", "lift_two_group", dry_run=True), USER)
    assert [(item["kind"], item["value"]) for item in small["warnings"]] == [("small_sample", 99)]


def test_geo_files_are_checked_for_groups_periods_and_duplicates(acme):
    head = "date,geo,group,period,conversions\n"
    both = head + "2026-10-01,seoul,test,pre,5\n2026-11-01,seoul,control,post,5\n2026-10-01,busan,control,pre,5\n2026-11-01,busan,control,post,5\n"
    assert where(refused(both, "lift_geo")) == [(3, "group", "geo_in_two_groups")]
    twice = head + "2026-10-01,seoul,test,pre,5\n2026-10-01,seoul,test,pre,6\n2026-11-01,seoul,test,post,5\n"
    assert (3, "date", "duplicate") in where(refused(twice, "lift_geo"))
    no_post = head + "2026-10-01,seoul,test,pre,5\n2026-10-01,busan,control,pre,5\n2026-11-01,busan,control,post,5\n"
    assert where(refused(no_post, "lift_geo")) == [(2, "period", "missing_period")]
    backwards = head + "2026-11-01,seoul,test,pre,5\n2026-10-01,seoul,test,post,5\n2026-10-01,busan,control,pre,5\n2026-11-01,busan,control,post,5\n"
    assert where(refused(backwards, "lift_geo")) == [(2, "period", "period_order")]
    one_group = head + "2026-10-01,seoul,test,pre,5\n2026-11-01,seoul,test,post,5\n"
    assert where(refused(one_group, "lift_geo")) == [(None, "group", "missing_group")]

    clean = imports.run("acme", body(geo_csv(), "lift_geo", dry_run=True), USER)
    assert clean["warnings"] == [] and clean["summary"] == {"geos": {"test": 4, "control": 4}, "days": {"pre": 2, "post": 2}}
    # 지역 3개, 사전 3일·사후 2일, 집단당 사후 전환 3 × 2 × 10 = 60건
    warned = imports.run("acme", body(geo_csv(geos=3, pre_days=3, conversions=10), "lift_geo", dry_run=True), USER)
    assert [(item["kind"], item["value"]) for item in warned["warnings"]] == [
        ("period_mismatch", 2), ("small_sample", 60), ("ci_unavailable", 3)]


# ---- 가져온 표를 쓰는 쪽 ----


def test_a_file_changed_after_the_import_is_not_used(acme):
    saved = imports.run("acme", body(PERFORMANCE), USER)
    assert imports.table("acme", saved["evidence_id"], "performance")["kind"] == "performance"
    with pytest.raises(StateError, match="performance 파일이다"):
        imports.table("acme", saved["evidence_id"], "lift_geo")
    with pytest.raises(StateError, match="없는 가져오기"):
        imports.table("acme", "ev_00000000000000000000000000")

    source = layout.evidence_dir("acme", saved["evidence_id"]) / "source.csv"
    source.write_bytes(source.read_bytes().replace(b"100000", b"900000"))
    assert evidence.get("acme", saved["evidence_id"])["intact"] is False
    with pytest.raises(StateError, match="바뀌어 쓸 수 없다"):
        imports.table("acme", saved["evidence_id"])
    with pytest.raises(StateError, match="바뀌었다"):
        evidence.mark_matched("acme", USER, saved["evidence_id"])


def test_the_level_rises_to_l2_once_the_referenced_values_are_matched(acme):
    saved = imports.run("acme", body(PERFORMANCE), USER)
    lines = evidence.mark_matched("acme", Ctx(actor="system"), saved["evidence_id"])
    assert [line["action"] for line in lines] == ["evidence.level_changed"]
    assert evidence.get("acme", saved["evidence_id"])["level"] == "L2"
    assert evidence.mark_matched("acme", Ctx(actor="system"), saved["evidence_id"]) == []  # 이미 오른 등급은 다시 올리지 않는다


def test_the_imported_rows_feed_the_calculators(acme):
    contracts = contracts_store.load("acme")
    performance = imports.table("acme", imports.run("acme", body(PERFORMANCE), USER)["evidence_id"])
    assert [row["channel"] for row in recalc.performance_rows(performance)] == ["meta", "google", "meta"]
    assert recalc.performance_rows(performance, {"channel": "meta", "date_from": "2026-11-02", "date_to": "2026-11-02"}) == [
        {"channel": "meta", "spend": 120000.5, "impressions": 60000, "clicks": 1200, "conversions": 25.5, "revenue": 500000}]
    # meta 두 줄: 지출 220000.5, 노출 110000, 클릭 2200, 전환 45.5, 매출 900000
    #   CPM = 220000.5 ÷ 110000 × 1000 = 2000.0045… → 2000.00 / CTR = 2200 ÷ 110000 = 0.02 / CVR = 45.5 ÷ 2200 = 0.0206818… → 0.020682
    #   객단가 = 900000 ÷ 45.5 = 19780.2197… → 19780.22 / CPA = 220000.5 ÷ 45.5 = 4835.1758… → 4835.18 / ROAS = 900000 ÷ 220000.5 = 4.09089… → 4.0909
    observed = calc.run("mix.actuals", {"currency": "KRW", "rows": recalc.performance_rows(performance, {"channel": "meta"})}, contracts)
    assert observed["rows"] == [{"channel": "meta", "spend": 220000.5, "impressions": 110000, "clicks": 2200, "conversions": 45.5,
                                 "revenue": 900000, "cpm": 2000, "ctr": 0.02, "cvr": 0.020682, "aov": 19780.22, "cpa": 4835.18,
                                 "roas": 4.0909}]

    two = imports.table("acme", imports.run("acme", body(TWO_GROUP, "lift_two_group"), USER)["evidence_id"])
    assert recalc.two_group_groups(two) == {"test": {"users": 10000, "conversions": 1200, "revenue": 12000000, "spend": 600000},
                                            "control": {"users": 10000, "conversions": 1000, "revenue": 10000000}}
    analysed = calc.run("lift.two_group", recalc.two_group_groups(two), contracts)
    assert (analysed["rate_test"], analysed["rate_control"], analysed["incremental_conversions"]) == (0.12, 0.1, 200)  # test_calc_lift 의 기준값

    geo = imports.table("acme", imports.run("acme", body(geo_csv(), "lift_geo"), USER)["evidence_id"])
    assert len(recalc.geo_rows(geo)) == 32 and set(recalc.geo_rows(geo)[0]) == {"date", "geo", "group", "period", "conversions", "spend", "revenue"}
    assert calc.run("lift.geo_did", {"rows": recalc.geo_rows(geo)}, contracts)["estimate"] == 0  # 두 집단의 변화가 같다


# ---- REST ----


def test_the_import_routes_answer_with_the_keys_the_appendix_lists(api, acme):
    rows = _documented_rows()
    posted = api.post("/projects/acme/imports", body(PERFORMANCE))
    listed = api.get("/projects/acme/imports")
    for key, actual in ((("POST", "/projects/{}/imports"), posted), (("GET", "/projects/{}/imports"), listed)):
        required, optional = _keys(re.match(r"`(\{.*?\})`", rows[key]).group(1))
        assert required <= set(actual) <= required | optional, (key, sorted(set(actual) ^ required))
    request_keys = _keys(re.search(r"\| `POST /projects/\{id\}/imports` \| `(\{[^`]*\})`", _table_text()).group(1))
    assert request_keys == ({"kind", "file_name", "content_base64", "currency"}, {"mapping", "preset", "constants", "channel_map", "dry_run"})
    listed_keys, _ = _keys(re.search(r"imports\[(\{[^}]*\})\]", rows[("GET", "/projects/{}/imports")]).group(1))
    assert set(listed["imports"][0]) == listed_keys
    assert set(listed["columns"]) == set(imports.KINDS) and listed["columns"]["performance"][0] == {"name": "date", "type": "date", "required": True}
    assert listed["presets"] == [{"id": "meta", "title": "Meta 광고 관리자 내보내기", "verified": False},
                                 {"id": "ga4", "title": "GA4 보고서 내보내기", "verified": False}]
    assert listed["limits"] == {"bytes": 5 * 1024 * 1024, "rows": 50_000, "columns": 100, "cell_chars": 1_000}
    cell_keys, _ = _keys(re.search(r"rounded_cells\[(\{[^}]*\})\]", rows[("POST", "/projects/{}/imports")]).group(1))
    assert cell_keys == {"line", "column", "from", "to"}

    # 가져온 파일은 증거 목록과 증거 한 건에도 보인다(M2 경로)
    assert [item["source_type"] for item in api.get("/projects/acme/evidence")["evidence"]] == ["local_file"]
    one = api.get(f"/evidence/{posted['evidence_id']}")
    assert (one["text"], one["intact"], one["meta"]["import"]["kind"]) == (None, True, "performance")


def _table_text() -> str:
    from test_rest_api import _route_tables

    return _route_tables()[2]


def test_the_import_route_refuses_bad_files_and_bad_requests(api, acme):
    bad = api.post("/projects/acme/imports", body("date,channel,spend,conversions\n2026-11-01,meta,=1+1,1\n"), status=422)
    assert bad["error"] and where(bad["violations"]) == [(2, "spend", "format")]
    assert api.post("/projects/acme/imports", {"kind": "performance", "file_name": "a.csv", "content_base64": "###"}, status=400)["error"]
    assert api.post("/projects/acme/imports", body(PERFORMANCE, "folder"), status=400)["error"]
    assert api.post("/projects/nope/imports", body(PERFORMANCE), status=404)["error"]
    assert api.get("/projects/nope/imports", status=404)["error"]
    assert api.get("/projects/acme/imports")["imports"] == []
