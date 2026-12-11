"""AC2 계약 강제: 계약 밖 어휘·금지 문자 20건은 저장이 거부되고 위반 필드와 허용 목록이 돌아온다.
"어휘에 추가"한 뒤에는 같은 값이 통과한다. 금지 문자가 든 값은 어휘에 추가할 수도 없다."""
from __future__ import annotations

import pytest
from conftest import naming_data, naming_row, utm_data, utm_row

from haven_marketing.contracts import artifact_types, changes, store
from haven_marketing.state import versions
from haven_marketing.state.workspace import Ctx

AGENT = Ctx(actor="agent", agent="haven-producer", run_id="run_1")
USER = Ctx(actor="user")
NAMING_CHARS = ["a-z", "0-9", "-"]
UTM_CHARS = ["a-z", "0-9", "-", ".", "_", "~", "%XX"]
CHANNELS = ["google", "kakao", "meta", "naver"]
OBJECTIVES = ["app", "aware", "conv", "lead", "traffic"]
SOURCES = ["google", "kakao", "meta", "naver", "newsletter"]


def ad_set_row(**tokens) -> dict:
    values = {"audience": "women-2534", "placement": "feed", "date": "261215", **tokens}
    return {"level": "ad_set", "tokens": values, "name": "_".join(values[token] for token in ("audience", "placement", "date"))}


def ad_row(**tokens) -> dict:
    values = {"creative_code": "cr0001", "format": "img", "date": "261215", **tokens}
    return {"level": "ad", "tokens": values, "name": "_".join(values[token] for token in ("creative_code", "format", "date"))}


# (이름, 유형, 내용, 위반 필드, 위반 값, 허용 목록, 어휘에 추가할 것[(계약, 표, 코드)])
VOCAB = [
    ("네이밍 채널 tiktok", "naming_table", naming_data(naming_row(channel="tiktok")), "/rows/0/tokens/channel", "tiktok", CHANNELS,
     [("naming_rules", "/codes/channel", "tiktok")]),
    ("네이밍 채널 line", "naming_table", naming_data(naming_row(), naming_row(channel="line")), "/rows/1/tokens/channel", "line", CHANNELS,
     [("naming_rules", "/codes/channel", "line")]),
    ("네이밍 목표 retention", "naming_table", naming_data(naming_row(objective="retention")), "/rows/0/tokens/objective", "retention",
     OBJECTIVES, [("naming_rules", "/codes/objective", "retention")]),
    ("네이밍 목표 install", "naming_table", naming_data(naming_row(objective="install")), "/rows/0/tokens/objective", "install",
     OBJECTIVES, [("naming_rules", "/codes/objective", "install")]),
    ("네이밍 게재위치 shorts", "naming_table", naming_data(ad_set_row(placement="shorts")), "/rows/0/tokens/placement", "shorts",
     ["display", "feed", "reels", "search", "story"], [("naming_rules", "/codes/placement", "shorts")]),
    ("네이밍 형식 gif", "naming_table", naming_data(ad_row(format="gif")), "/rows/0/tokens/format", "gif", ["img", "vid"],
     [("naming_rules", "/codes/format", "gif")]),
    ("UTM source tiktok", "utm_table", utm_data(utm_row(utm_source="tiktok")), "/rows/0/utm_source", "tiktok", SOURCES,
     [("utm_rules", "/source_medium", "tiktok"), ("utm_rules", "/source_medium/tiktok", "paid_social")]),
    ("UTM source youtube", "utm_table", utm_data(utm_row(utm_source="youtube", utm_medium="video")), "/rows/0/utm_source", "youtube",
     SOURCES, [("utm_rules", "/source_medium", "youtube"), ("utm_rules", "/source_medium/youtube", "video")]),
    ("UTM medium affiliate", "utm_table", utm_data(utm_row(utm_medium="affiliate")), "/rows/0/utm_medium", "affiliate", ["paid_social"],
     [("utm_rules", "/source_medium/meta", "affiliate")]),
    ("UTM medium retargeting", "utm_table", utm_data(utm_row(utm_source="google", utm_medium="retargeting")), "/rows/0/utm_medium",
     "retargeting", ["cpc", "display"], [("utm_rules", "/source_medium/google", "retargeting")]),
    ("UTM medium social", "utm_table", utm_data(utm_row(utm_source="kakao", utm_medium="social")), "/rows/0/utm_medium", "social",
     ["display", "paid_social"], [("utm_rules", "/source_medium/kakao", "social")]),
    ("UTM 둘째 줄 medium push", "utm_table", utm_data(utm_row(), utm_row(utm_source="newsletter", utm_medium="push")),
     "/rows/1/utm_medium", "push", ["email"], [("utm_rules", "/source_medium/newsletter", "push")]),
]
FORBIDDEN = [
    ("네이밍 대문자", "naming_table", naming_data(naming_row(brand="Acme")), "/rows/0/tokens/brand", "Acme", NAMING_CHARS, None),
    ("네이밍 공백", "naming_table", naming_data(naming_row(brand="acme co")), "/rows/0/tokens/brand", "acme co", NAMING_CHARS, None),
    ("네이밍 구분자", "naming_table", naming_data(naming_row(brand="acme_kr")), "/rows/0/tokens/brand", "acme_kr", NAMING_CHARS, None),
    ("네이밍 한글", "naming_table", naming_data(naming_row(brand="에이크미")), "/rows/0/tokens/brand", "에이크미", NAMING_CHARS, None),
    ("네이밍 코드 자리의 기호", "naming_table", naming_data(naming_row(channel="Meta!")), "/rows/0/tokens/channel", "Meta!", NAMING_CHARS,
     ("naming_rules", "/codes/channel", "Meta!")),
    ("UTM 캠페인 공백·대문자", "utm_table", utm_data(utm_row(utm_campaign="Spring Sale")), "/rows/0/utm_campaign", "Spring Sale",
     UTM_CHARS, None),
    ("UTM 콘텐츠 기호", "utm_table", utm_data(utm_row(utm_content="a&b=c")), "/rows/0/utm_content", "a&b=c", UTM_CHARS, None),
    ("UTM source 공백", "utm_table", utm_data(utm_row(utm_source="Meta Ads")), "/rows/0/utm_source", "Meta Ads", UTM_CHARS,
     ("utm_rules", "/source_medium", "Meta Ads")),
]


def refused(acme, artifact_type: str, data: dict) -> list[dict]:
    with pytest.raises(artifact_types.ContractViolation) as error:
        versions.save_draft(acme, AGENT, artifact_type=artifact_type, title="추적 표", data=data)
    return error.value.violations


def test_there_are_twenty_cases():
    assert len(VOCAB) + len(FORBIDDEN) == 20
    assert len({case[0] for case in VOCAB + FORBIDDEN}) == 20


@pytest.mark.parametrize("case", VOCAB, ids=[case[0] for case in VOCAB])
def test_a_value_outside_the_vocabulary_is_refused_and_passes_once_added(acme, case):
    _, artifact_type, data, field, value, allowed, additions = case

    violations = refused(acme, artifact_type, data)

    found = next(item for item in violations if item["field"] == field)
    assert (found["value"], found["kind"], found["allowed"]) == (value, "vocab", allowed)
    assert found["contract"] in ("naming_rules", "utm_rules") and found["vocab"].startswith("/")
    assert versions.list_versions(acme) == []  # 저장되지 않았다

    for contract, table, code in additions:  # "이 값을 어휘에 추가"
        changes.add_vocab(contract, table, code, USER, project="acme")
    saved = versions.save_draft(acme, AGENT, artifact_type=artifact_type, title="추적 표", data=data)

    contract, table, code = additions[-1]
    assert saved["version"] == 1 and f"{contract}#{table}/{code}" in versions.get(acme, saved["artifact_id"], 1)["vocab_refs"]
    assert code not in store.load("other-project").codes(contract, table)  # 프로젝트에만 더했다


@pytest.mark.parametrize("case", FORBIDDEN, ids=[case[0] for case in FORBIDDEN])
def test_a_forbidden_character_is_refused_and_cannot_be_added_to_the_vocabulary(acme, case):
    _, artifact_type, data, field, value, allowed, addition = case

    violations = refused(acme, artifact_type, data)

    found = next(item for item in violations if item["field"] == field)
    assert (found["value"], found["kind"], found["allowed"]) == (value, "forbidden_char", allowed)
    assert versions.list_versions(acme) == []

    if addition:  # 코드가 들어가는 자리라면 어휘에 추가해 보지만, 글자 규칙 때문에 계약이 받지 않는다
        contract, table, code = addition
        with pytest.raises(store.ContractError):
            changes.add_vocab(contract, table, code, USER, project="acme")
        with pytest.raises(store.ContractError):
            changes.add_vocab(contract, table, code, USER)
        assert code not in store.load("acme").codes(contract, table)
    assert refused(acme, artifact_type, data)  # 여전히 거부된다


def test_vocabulary_added_globally_passes_in_every_project(acme):
    data = naming_data(naming_row(channel="tiktok"))
    refused(acme, "naming_table", data)
    added = changes.add_vocab("naming_rules", "/codes/channel", "tiktok", USER, label="TikTok")
    assert added["scope"] == "global" and store.load("anywhere").get("naming_rules")["codes"]["channel"]["tiktok"] == {"label": "TikTok"}
    assert versions.save_draft(acme, AGENT, artifact_type="naming_table", title="네이밍 표", data=data)["version"] == 1
    with pytest.raises(store.ContractError, match="이미 있는 값"):
        changes.add_vocab("naming_rules", "/codes/channel", "tiktok", USER)
    with pytest.raises(store.ContractError, match="어휘 표"):
        changes.add_vocab("naming_rules", "/codes/season", "fall", USER)


def test_schema_violations_also_come_back_with_the_field_and_the_allowed_values(acme):
    from conftest import brief_data

    violations = refused(acme, "brief", brief_data(budget={"amount": 1000, "currency": "USD"}, market="US"))
    assert {(item["field"], item["kind"], tuple(item["allowed"])) for item in violations} == {
        ("/budget/currency", "schema", ("KRW",)), ("/market", "schema", ("KR",)),
    }
    assert [item["field"] for item in refused(acme, "brief", brief_data(period={"start": "2026-12-15", "end": "2026-12-01"}))] == ["/period/end"]
    assert [item["field"] for item in refused(acme, "brief", brief_data(period={"start": "2026-13-45", "end": "내일"}))] == [
        "/period/end", "/period/start",
    ]
    assert [item["kind"] for item in refused(acme, "naming_table", naming_data({"level": "campaign", "tokens": {"brand": "acme"}, "name": "acme"}))] == ["tokens"]
    wrong_name = {**naming_row(), "name": "acme-meta-conv-261215"}
    assert [(item["kind"], item["allowed"]) for item in refused(acme, "naming_table", naming_data(wrong_name))] == [
        ("name_mismatch", ["acme_meta_conv_261215"]),
    ]
    assert [item["kind"] for item in refused(acme, "utm_table", utm_data(utm_row(utm_campaign=None)))] == ["required"]


def test_contract_put_bumps_the_version_and_refuses_a_stale_edit(acme):
    naming = {key: value for key, value in store.default("naming_rules").items() if key != "version"}
    first = changes.put("naming_rules", {**naming, "version": 99}, USER)
    assert first["version"] == 2  # 받은 version 은 쓰지 않는다
    with pytest.raises(store.ContractError, match="그 사이 계약이 바뀌었다"):
        changes.put("naming_rules", naming, USER, expected_version=1)
    assert changes.put("naming_rules", naming, USER, expected_version=2)["version"] == 3
    with pytest.raises(store.ContractError):  # 스키마를 어기는 내용은 저장되지 않는다
        changes.put("naming_rules", {**naming, "separator": " "}, USER)
    with pytest.raises(store.ContractError, match="범위에만"):
        changes.put("brand_kit", store.default("brand_kit"), USER)
    project = changes.put("brand_kit", {"banned_words": ["최저가"]}, USER, project="acme")
    assert project["version"] == 1 and store.load("acme").get("brand_kit")["banned_words"] == ["최저가"]
    assert store.load("acme").versions()["naming_rules"] == {"global": 3, "project": None}


def test_a_utm_row_whose_final_url_is_not_the_built_one_is_refused(acme):
    """발견 5: 최종 주소는 랜딩 주소에 그 줄의 UTM 값을 붙인 것과 글자까지 같아야 한다(`utm.build` 가 만드는 값)."""
    built = "https://acme.example/fall?ref=home&utm_source=meta&utm_medium=paid_social&utm_campaign=acme_meta_conv_261215#top"
    good = utm_row(landing_url="https://acme.example/fall?ref=home#top", final_url=built)
    assert versions.save_draft(acme, AGENT, artifact_type="utm_table", title="UTM 표", data=utm_data(good))["version"] == 1

    for wrong in (
        "https://evil.example/x?utm_source=Meta Ads&utm_medium=NOT IN VOCAB",  # 다른 주소, 계약 밖 값
        built.replace("utm_source=meta", "utm_source=google"),  # 줄의 값과 다른 source
        built.replace("&utm_campaign=acme_meta_conv_261215", ""),  # 빠진 파라미터
        built.replace("ref=home&", ""),  # 원래 쿼리를 잃음
        built + "&utm_term=extra",  # 줄에 없는 파라미터
    ):
        found = refused(acme, "utm_table", utm_data(utm_row(landing_url="https://acme.example/fall?ref=home#top", final_url=wrong)))
        assert [(item["field"], item["kind"], item["allowed"]) for item in found] == [("/rows/0/final_url", "url_mismatch", [built])]


def test_a_landing_url_that_already_carries_utm_or_credentials_is_refused(acme):
    """발견 5: 쿼리 충돌(랜딩 주소에 이미 utm_* 가 있음)과 사용자 정보가 든 주소는 저장하지 않는다."""
    for landing, reason in (("https://acme.example/fall?utm_source=old", "이미 UTM 쿼리"),
                            ("https://user:pw@acme.example/fall", "사용자 정보")):
        found = refused(acme, "utm_table", utm_data(utm_row(landing_url=landing)))
        assert [(item["field"], item["kind"]) for item in found] == [("/rows/0/landing_url", "query_conflict")]
        assert reason in found[0]["message"]


def test_a_naming_row_must_point_at_the_creative_in_its_name(acme):
    """사소 15: 소재 단계 줄의 creative_code 는 이름에 든 소재 코드와 같아야 한다."""
    tokens = {"creative_code": "cr0001", "format": "img", "date": "261215"}
    row = {"level": "ad", "tokens": tokens, "name": "cr0001_img_261215", "creative_code": "cr0002"}
    found = refused(acme, "naming_table", naming_data(row))
    assert [(item["field"], item["kind"], item["allowed"]) for item in found] == [("/rows/0/creative_code", "link_mismatch", ["cr0001"])]
    versions.save_draft(acme, AGENT, artifact_type="naming_table", title="표", data=naming_data({**row, "creative_code": "cr0001"}))
