"""계산기(부록 L): naming.compose·lint, utm.build·lint. 저장 검사와 같은 규칙(contracts/rules.py)을 쓴다."""
from __future__ import annotations

import jsonschema
import pytest
from conftest import naming_row, utm_data, utm_row

from haven_marketing import calc
from haven_marketing.contracts import artifact_types, changes, store
from haven_marketing.state import versions
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")
TOKENS = {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"}


def test_every_calculator_has_an_id_a_version_and_valid_schemas():
    from appendix import section, table_rows

    documented = {name.strip("` ") for row in table_rows(section("## L. 계산기 카탈로그")) for name in row[0].split(",")}
    catalog = calc.catalog()
    assert [item["id"] for item in catalog] == ["naming.compose", "naming.lint", "utm.build", "utm.lint", "evidence.match",
                                                "mix.allocate", "mix.forecast", "mix.actuals", "perf.overview", "lift.design", "lift.two_group", "lift.geo_did",
                                                "copy.qa", "image.compose", "image.qa"]
    assert {item["id"] for item in catalog} <= documented
    for item in catalog:
        assert item["version"] and item["title"]
        jsonschema.Draft202012Validator.check_schema(item["input_schema"])
        jsonschema.Draft202012Validator.check_schema(item["output_schema"])


def test_compose_joins_tokens_in_the_level_order_with_the_contract_separator(acme):
    contracts = store.load("acme")
    out = calc.run("naming.compose", {"items": [
        {"level": "campaign", "tokens": dict(reversed(TOKENS.items()))},
        {"level": "ad", "tokens": {"creative_code": "cr0007", "format": "vid", "date": "261215"}, "creative_code": "cr0007"},
        {"level": "keyword", "tokens": {"x": "y"}},
        {"level": "campaign", "tokens": {"brand": "acme"}},
    ]}, contracts)
    assert [row["name"] for row in out["rows"]] == ["acme_meta_conv_261215", "cr0007_vid_261215", None, None]
    assert [(item["field"], item["kind"]) for item in out["violations"]] == [("/items/2/level", "vocab"), ("/items/3/tokens", "tokens")]
    assert out["violations"][1]["allowed"] == ["brand", "channel", "objective", "date"]

    changes.put("naming_rules", {"separator": "-"}, USER, project="acme")  # 프로젝트 계약이 바뀌면 결과도 따른다
    assert calc.run("naming.compose", {"items": [{"level": "campaign", "tokens": TOKENS}]}, store.load("acme"))["rows"][0]["name"] == \
        "acme-meta-conv-261215"


def test_naming_lint_finds_what_the_storage_check_finds_plus_duplicates(acme):
    contracts = store.load("acme")
    rows = [
        naming_row(), naming_row(),  # 같은 이름 두 번
        naming_row(channel="tiktok"), naming_row(brand="Acme Kr"), naming_row(date="261340"),
        {**naming_row(), "name": "acme-meta-conv-261215"},
    ]
    found = calc.run("naming.lint", {"rows": rows}, contracts)
    assert found["ok"] is False
    assert [(item["field"], item["kind"]) for item in found["violations"]] == [
        ("/rows/2/tokens/channel", "vocab"), ("/rows/3/tokens/brand", "forbidden_char"), ("/rows/4/tokens/date", "format"),
        ("/rows/5/name", "name_mismatch"), ("/rows/1/name", "duplicate")]
    assert calc.run("naming.lint", {"rows": [naming_row(), naming_row(channel="google")]}, contracts) == {"ok": True, "violations": []}
    # 저장 검사와 같은 위반이다.
    with pytest.raises(artifact_types.ContractViolation) as refused:
        versions.save_draft(acme, Ctx(actor="agent"), artifact_type="naming_table", title="표",
                            data={"schema_version": 1, "playbook_version": "t", "brief_id": None, "rows": [naming_row(channel="tiktok")]})
    lint = calc.run("naming.lint", {"rows": [naming_row(channel="tiktok")]}, contracts)["violations"]
    assert refused.value.violations == lint


def test_utm_build_encodes_values_and_appends_them_to_the_landing_url(acme):
    contracts = store.load("acme")
    out = calc.run("utm.build", {"items": [
        {"landing_url": "https://acme.example/fall?ref=home#top", "utm_source": "Meta", "utm_medium": "paid_social",
         "utm_campaign": "  Spring Sale 봄 ", "utm_content": "a&b=c", "utm_term": None},
        {"landing_url": "https://acme.example/fall?utm_source=old", "utm_source": "meta", "utm_medium": "paid_social"},
        {"landing_url": "http://acme.example/", "utm_source": "meta", "utm_medium": "paid_social"},
    ]}, contracts)
    first = out["rows"][0]
    assert (first["utm_source"], first["utm_campaign"], first["utm_content"], first["utm_term"]) == (
        "meta", "spring-sale-%EB%B4%84", "a%26b%3Dc", None)
    assert first["final_url"] == ("https://acme.example/fall?ref=home&utm_source=meta&utm_medium=paid_social"
                                  "&utm_campaign=spring-sale-%EB%B4%84&utm_content=a%26b%3Dc#top")
    assert [row["final_url"] for row in out["rows"][1:]] == [None, None]
    assert [(item["field"], item["kind"]) for item in out["violations"]] == [
        ("/items/1/landing_url", "query_conflict"), ("/items/2/landing_url", "query_conflict")]
    # 만든 줄은 저장 검사를 그대로 통과한다(발견 5: 최종 주소는 이 계산기가 만든 것과 같아야 한다).
    assert calc.run("utm.lint", {"rows": [first]}, contracts) == {"ok": True, "violations": []}
    assert versions.save_draft(acme, Ctx(actor="agent"), artifact_type="utm_table", title="UTM", data=utm_data(first))["version"] == 1


def test_utm_lint_checks_encoding_vocabulary_required_values_conflicts_and_duplicates(acme):
    contracts = store.load("acme")
    rows = [
        utm_row(), utm_row(),  # 같은 최종 주소 두 번
        utm_row(utm_source="tiktok"), utm_row(utm_medium="affiliate"), utm_row(utm_campaign="Spring Sale"),
        utm_row(utm_campaign=None), utm_row(landing_url="https://acme.example/?utm_medium=x"),
        utm_row(final_url="https://evil.example/"),
    ]
    found = calc.run("utm.lint", {"rows": rows}, contracts)
    assert [(item["field"], item["kind"]) for item in found["violations"]] == [
        ("/rows/2/utm_source", "vocab"), ("/rows/3/utm_medium", "vocab"), ("/rows/4/utm_campaign", "forbidden_char"),
        ("/rows/5/utm_campaign", "required"), ("/rows/6/landing_url", "query_conflict"), ("/rows/7/final_url", "url_mismatch"),
        ("/rows/1/final_url", "duplicate")]
    assert calc.run("utm.lint", {"rows": [utm_row(), utm_row(utm_content="b")]}, contracts) == {"ok": True, "violations": []}


def test_an_unknown_calculator_or_a_wrong_input_is_refused(acme):
    with pytest.raises(calc.CalcError, match="없는 계산기: unknown.qa"):
        calc.run("unknown.qa", {}, store.load("acme"))
    with pytest.raises(calc.CalcError) as refused:
        calc.run("utm.build", {"items": [{"landing_url": "https://a.example"}]}, store.load("acme"))
    assert any("utm_source" in problem for problem in refused.value.problems)


def test_utm_encoding_is_the_same_for_equal_text_and_does_not_encode_twice(acme):
    """사소 13: 같은 글자는 자모 조합 방식(NFC·NFD)과 무관하게 같은 값이 되고, 이미 인코딩된 값은 한 번 더 인코딩하지 않는다."""
    import unicodedata

    from haven_marketing.calc import utm

    rules_ = store.load("acme").get("utm_rules")
    composed, decomposed = unicodedata.normalize("NFC", "봄 세일 café"), unicodedata.normalize("NFD", "봄 세일 café")
    assert composed != decomposed and utm.encode(composed, rules_) == utm.encode(decomposed, rules_)
    assert utm.encode("fall%20sale", rules_) == "fall%20sale"
    assert utm.encode("a%2fb", rules_) == "a%2Fb"
    assert utm.encode("50% off", rules_) == "50%25-off"
    for value in ("Spring Sale 봄", "a&b=c", "50% off", "fall%20sale", "100%zz"):
        once = utm.encode(value, rules_)
        assert utm.encode(once, rules_) == once, value
