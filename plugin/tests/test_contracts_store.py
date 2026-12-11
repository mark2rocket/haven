"""계약 파일(부록 E): 기본값, 스키마, 전역 + 프로젝트 덮어쓰기, 버전."""
from __future__ import annotations

import json

import pytest

from haven_marketing import enums
from haven_marketing.contracts import rules, store
from haven_marketing.state import layout

NAMES = enums.values("contract_name")


def write_layer(name: str, scope: str, content: dict, project: str | None = None) -> None:
    path = store.path(name, scope, project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("name", NAMES)
def test_every_contract_ships_a_schema_and_a_default_that_passes_it(name):
    store.validate(name, store.default(name))
    assert store.default(name)["version"] == 1
    assert store.schema(name)["$schema"].endswith("2020-12/schema")


def test_contract_files_are_named_as_in_the_appendix():
    assert [store.file_name(name) for name in NAMES] == [
        "brief.schema.json", "channel_vocab.json", "naming_rules.json", "utm_rules.json", "evidence_rules.json", "brand_kit.json",
    ]
    assert store.path("channel_vocab", "global") == layout.global_contracts_dir() / "channel_vocab.json"
    assert store.path("brand_kit", "project", "acme") == layout.project_contracts_dir("acme") / "brand_kit.json"


def test_a_contract_is_refused_outside_its_scope():
    for name, scope in (("brief", "project"), ("evidence_rules", "project"), ("brand_kit", "global")):
        with pytest.raises(store.ContractError, match="범위에만"):
            store.path(name, scope, "acme")


def test_without_user_files_the_shipped_defaults_apply():
    contracts = store.load("acme")
    assert contracts.get("channel_vocab") == store.default("channel_vocab")
    assert contracts.versions()["channel_vocab"] == {"global": 1, "project": None}
    assert contracts.versions()["brand_kit"] == {"global": None, "project": None}


def test_a_project_file_overrides_the_global_file_key_by_key():
    write_layer("channel_vocab", "global", {**store.default("channel_vocab"), "version": 4})
    write_layer(
        "channel_vocab", "project",
        {"version": 2, "channels": {"tiktok": {"label": "TikTok"}, "kakao": None}, "cta": {"shop_now": {"label": "구매"}}},
        "acme",
    )
    effective = store.load("acme").get("channel_vocab")
    assert sorted(effective["channels"]) == ["google", "meta", "naver", "tiktok"]  # 하나 더하고 하나 뺐다
    assert effective["cta"]["shop_now"] == {"label": "구매"} and "learn_more" in effective["cta"]
    assert effective["placements"] == store.default("channel_vocab")["placements"]  # 안 건드린 키는 전역 그대로
    store.validate("channel_vocab", effective)
    assert store.load("acme").versions()["channel_vocab"] == {"global": 4, "project": 2}
    assert sorted(store.load("other").get("channel_vocab")["channels"]) == ["google", "kakao", "meta", "naver"]


def test_arrays_and_scalars_are_replaced_whole():
    write_layer("naming_rules", "project", {"version": 1, "separator": "-", "levels": {"campaign": ["channel", "date"]}}, "acme")
    effective = store.load("acme").get("naming_rules")
    assert effective["separator"] == "-" and effective["levels"]["campaign"] == ["channel", "date"]
    assert effective["levels"]["ad"] == store.default("naming_rules")["levels"]["ad"]


def test_vocab_references_resolve_against_the_merged_contract():
    write_layer("channel_vocab", "project", {"version": 1, "channels": {"kakao": None}}, "acme")
    contracts = store.load("acme")
    assert store.ref("channel_vocab", "channels", "meta") == "channel_vocab#/channels/meta"
    assert contracts.has("channel_vocab#/channels/meta") and not contracts.has("channel_vocab#/channels/kakao")
    assert contracts.codes("utm_rules", "/source_medium/google") == ["cpc", "display"]
    assert contracts.codes("utm_rules", "/source_medium/nowhere") == []


def test_validation_names_the_field_that_breaks_the_schema():
    broken = {**store.default("channel_vocab"), "channels": {"Tik Tok": {"label": "x"}}, "extra": 1}
    with pytest.raises(store.ContractError) as refused:
        store.validate("channel_vocab", broken)
    assert any(problem.startswith("/channels") for problem in refused.value.problems)
    assert any("extra" in problem for problem in refused.value.problems)


def test_brief_contract_must_stay_a_schema_with_the_appendix_fields():
    brief = store.default("brief")
    without_budget = {**brief, "required": [name for name in brief["required"] if name != "budget"]}
    with pytest.raises(store.ContractError):
        store.validate("brief", without_budget)
    with pytest.raises(store.ContractError, match="JSON 스키마가 아니다"):
        store.validate("brief", {**brief, "properties": {**brief["properties"], "goal": {"type": "nonsense"}}})


def test_naming_rules_must_be_consistent_with_their_own_character_rules():
    naming = store.default("naming_rules")
    cases = {
        "코드에 구분자": {**naming, "codes": {**naming["codes"], "channel": {"paid_social": {"label": "x"}}}},
        "코드에 대문자": {**naming, "codes": {**naming["codes"], "channel": {"Meta": {"label": "x"}}}},
        "정의 없는 토큰": {**naming, "levels": {"campaign": ["brand", "season"]}},
        "코드 표 없는 코드 토큰": {**naming, "tokens": {**naming["tokens"], "brand": {"kind": "code"}}},
    }
    for label, broken in cases.items():
        with pytest.raises(store.ContractError):
            store.validate("naming_rules", broken)
            pytest.fail(label)


def test_token_character_rules():
    naming = store.default("naming_rules")  # 구분자 _, 소문자, ascii
    assert rules.naming_allowed(naming) == ["a-z", "0-9", "-"]
    assert rules.naming_token_problem("spring-sale", naming) is None
    for bad in ("spring_sale", "Spring", "봄세일", "spring sale", "sale!", ""):
        assert rules.naming_token_problem(bad, naming), bad
    korean = {**naming, "charset": "ascii_korean", "separator": "-", "case": "any"}
    assert rules.naming_allowed(korean) == ["a-z", "A-Z", "0-9", "가-힣", "_"]
    assert rules.naming_token_problem("봄_Sale", korean) is None and rules.naming_token_problem("봄-sale", korean)
    assert rules.naming_value_problem("date", "261211", naming) is None
    assert rules.naming_value_problem("date", "261340", naming) and rules.naming_value_problem("date", "20261211", naming)
    assert rules.naming_value_problem("creative_code", "cr0001", naming) is None
    assert rules.naming_value_problem("creative_code", "cr1", naming)


def test_utm_value_rules():
    utm = store.default("utm_rules")
    assert rules.utm_value_problem("spring-sale_2026.v1", utm) is None
    assert rules.utm_value_problem("%EB%B4%84", utm) is None  # 인코딩된 한글
    for bad in ("Spring", "spring sale", "a&b", "봄", "a=b", "x#y", ""):
        assert rules.utm_value_problem(bad, utm), bad
    assert rules.utm_value_problem("Spring", {**utm, "encoding": {"case": "any", "space": "-"}}) is None
