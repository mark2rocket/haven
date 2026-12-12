"""증거(PRD §7.1, 부록 B·L): 스냅샷 저장, 인용구·수치 대조, 등급은 사건으로만 위로, 확인함은 사람만."""
from __future__ import annotations

import json

import pytest
from conftest import delete_index, dump_index, read_log

from haven_marketing import calc
from haven_marketing.contracts import store as contracts
from haven_marketing.evidence import store
from haven_marketing.state import hashing, index, layout
from haven_marketing.state.workspace import Ctx, StateError

USER = Ctx(actor="user")
AGENT = Ctx(actor="agent", agent="haven-researcher")
TEXT = "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다. 연간 판매량은 1,200,000켤레로 “전년보다 8% 늘었다”고 밝혔다."
PAGE = {"url": "https://example.com/report", "final_url": "https://example.com/report", "title": "Acme 연간 보고",
        "text": TEXT, "links": ["https://example.com/next"], "via": "builtin", "sensitive": False, "html": "<p>원문</p>"}


def _match(quote: str, claim: str | None = None, text: str = TEXT) -> dict:
    return calc.run("evidence.match", {"quote": quote, "text": text, "claim": claim}, contracts.load())


# ---- evidence.match ----


@pytest.mark.parametrize("quote", [
    "국내 러닝화 시장에서 점유율 12.5%를 기록했다",
    "국내  러닝화\n시장에서   점유율 12.5%를 기록했다",  # 공백
    "연간 판매량은 1200000켤레로 \"전년보다 8% 늘었다\"고 밝혔다",  # 천 단위 구분 기호, 따옴표
    "ACME 는 2025년 국내 러닝화 시장에서 점유율",  # 대소문자
])
def test_a_quote_that_is_in_the_snapshot_matches_after_normalising(quote):
    assert _match(quote)["matched"] is True


@pytest.mark.parametrize(("quote", "claim", "kind"), [
    ("국내 러닝화 시장에서 점유율 21.5%를 기록했다", None, "quote_not_found"),  # 숫자가 다르다
    ("Acme 는 국내 러닝화 시장의 절대 강자로 올라섰다고 한다", None, "quote_not_found"),  # 지어낸 문장
    ("점유율 12.5%", None, "quote_too_short"),
    ("국내 러닝화 시장에서 점유율 12.5%를 기록했다", "Acme 의 점유율은 15% 다", "number_not_in_quote"),
    ("국내 러닝화 시장에서 점유율 12.5%를 기록했다", "Acme 의 점유율은 12.5%, 판매량은 1,200,000켤레다", "number_not_in_quote"),
])
def test_a_quote_or_a_number_that_is_not_there_does_not_match(quote, claim, kind):
    result = _match(quote, claim)
    assert result["matched"] is False
    assert kind in [item["kind"] for item in result["violations"]]
    assert all(item["contract"] == "evidence_rules" and item["field"] == "/quote" for item in result["violations"])


def test_a_number_is_compared_whole_not_as_a_piece_of_a_longer_number():
    quote = "연간 판매량은 1,200,000켤레로"
    assert _match(quote + " “전년보다 8% 늘었다”", "판매량은 1,200,000켤레다")["matched"] is True
    assert _match(quote + " “전년보다 8% 늘었다”", "판매량은 1,200켤레다")["numbers_missing"] == ["1200켤레"]


@pytest.mark.parametrize(("quote", "claim", "missing"), [
    # 검토 M4: 수만 같고 뜻이 다른 것
    ("지난해 직원은 10명 늘었고 매장은 그대로였다고 한다", "매출이 10% 늘었다", ["10%"]),
    ("영업이익은 3,500억 원으로 집계됐다고 회사가 밝혔다", "영업이익은 -3500억 원이다", ["-3500억원"]),
    ("영업이익은 −3,500억 원으로 집계됐다고 회사가 밝혔다", "영업이익은 -3500억 원이다", []),
    ("점유율은 한 해 사이 12.5% 수준까지 올라섰다고 한다", "점유율이 12.5%p 올랐다", ["12.5%p"]),
    ("점유율은 한 해 사이 12.5%p 올라 선두가 됐다고 한다", "점유율은 12.5% 다", ["12.5%"]),
    # 원문과 주장에 적힌 부호가 반대면 거부한다
    ("영업이익률은 -3.5%로 적자로 돌아섰다고 회사가 밝혔다", "영업이익률 3.5% 만큼 손실이 났다", ["3.5%"]),
    ("실적 발표에서 매출 성장률은 2025년 - 12%로 집계됐다", "성장률은 12%다", ["12%"]),
    ("실적 발표에서 매출 성장률은 2025년 -12%로 집계됐다", "성장률은 12%다", ["12%"]),
    ("지난해 이 회사는 약 10만 달러를 투자했다고 밝혔다", "투자는 10달러다", ["10달러"]),
    ("지난해 이 회사는 약 10만 주를 매입했다고 밝혔다", "매입은 10주다", ["10주"]),
    ("2024-12 기준 가입자는 1,200명으로 집계됐다고 한다", "2024년 12월 가입자는 1200명이다", []),
    ("가격대는 10-20만 원 사이에 몰려 있다고 조사는 적었다", "가격은 10만 원에서 20만 원 사이다", []),
])
def test_a_number_is_matched_with_its_sign_and_percent_mark(quote, claim, missing):
    result = _match(quote, claim, text=quote)
    assert result["numbers_missing"] == missing and result["matched"] is (not missing)


def test_the_match_rules_come_from_the_contract_and_equal_the_appendix():
    from appendix import section

    rule = contracts.load().get("evidence_rules")
    documented = section("## L. 계산기 카탈로그")
    assert rule["match"] == {"normalize": ["nfc", "collapse_whitespace", "unify_quotes", "ignore_case", "strip_thousands_separators"],
                             "min_quote_chars": 20, "numbers_must_be_in_quote": True}
    assert "인용구는 20자 이상이어야 하고" in documented
    assert rule["levels"]["web_url"] == {"failed": "L0", "saved": "L1", "matched": "L2", "confirmed": "L3"}
    assert "`web_url`은 실패 L0, 저장 L1, 대조 통과 L2, 사람 확인 L3" in documented


# ---- 저장과 등급 ----


def test_a_page_is_saved_as_files_and_an_index_row_at_level_one(acme):
    saved = store.save_page("acme", AGENT, **PAGE)
    folder = layout.evidence_dir("acme", saved["evidence_id"])
    assert sorted(path.name for path in folder.iterdir()) == ["meta.json", "snapshot.html", "text.txt"]
    assert (folder / "text.txt").read_text(encoding="utf-8") == TEXT
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    found = store.get("acme", saved["evidence_id"])
    assert (found["level"], found["source_type"], found["via"], found["sensitive"]) == ("L1", "web_url", "builtin", False)
    files = {"snapshot.html": hashing.sha256_hex("<p>원문</p>".encode("utf-8")), "text.txt": hashing.sha256_hex(TEXT.encode("utf-8"))}
    described = {key: value for key, value in meta.items() if key != "content_hash"}
    assert found["content_hash"] == meta["content_hash"] == hashing.json_hash({"files": files, "meta": hashing.json_hash(described)})
    assert (found["intact"], found["verified_files"]) == (True, ["text.txt", "snapshot.html", "meta.json"])
    assert found["snapshot_path"] == f"evidence/{saved['evidence_id']}" and found["has_snapshot"] is True
    assert (found["meta"]["links"], found["text"], found["title"]) == (PAGE["links"], TEXT, "Acme 연간 보고")
    assert [line["action"] for line in saved["events"]] == ["evidence.saved"]


def test_evidence_read_through_a_login_session_keeps_only_the_text(acme):
    saved = store.save_page("acme", AGENT, **{**PAGE, "via": "aside", "sensitive": True})
    folder = layout.evidence_dir("acme", saved["evidence_id"])
    assert sorted(path.name for path in folder.iterdir()) == ["meta.json", "text.txt"]
    assert store.get("acme", saved["evidence_id"])["sensitive"] is True


def test_a_source_that_could_not_be_opened_is_kept_at_level_zero_and_never_matches(acme):
    failed = store.save_failure("acme", AGENT, url="https://example.com/gone", via="builtin", error="404")
    found = store.get("acme", failed["evidence_id"])
    assert (found["level"], found["text"], found["content_hash"], found["meta"]["error"]) == ("L0", None, None, "404")
    result = store.match_claim("acme", AGENT, failed["evidence_id"], "국내 러닝화 시장에서 점유율 12.5%를 기록했다", None)
    assert (result["matched"], result["violations"][0]["kind"]) == (False, "no_snapshot")
    assert store.get("acme", failed["evidence_id"])["level"] == "L0"
    with pytest.raises(StateError, match="읽지 못한 출처"):  # 읽지 못한 출처를 사람이 "확인함"으로 올릴 수도 없다
        store.confirm("acme", USER, failed["evidence_id"])
    assert store.get("acme", failed["evidence_id"])["level"] == "L0"


def test_the_level_rises_only_by_a_match_and_by_a_person_confirming(acme):
    evidence_id = store.save_page("acme", AGENT, **PAGE)["evidence_id"]

    missed = store.match_claim("acme", AGENT, evidence_id, "Acme 는 국내 러닝화 시장의 절대 강자로 올라섰다고 한다", None)
    assert missed["matched"] is False and store.get("acme", evidence_id)["level"] == "L1"

    hit = store.match_claim("acme", AGENT, evidence_id, "국내 러닝화 시장에서 점유율 12.5%를 기록했다", "점유율은 12.5% 다")
    assert hit["matched"] is True and store.get("acme", evidence_id)["level"] == "L2"
    store.match_claim("acme", AGENT, evidence_id, "연간 판매량은 1,200,000켤레로", None)  # 다시 맞아도 줄은 한 번

    with pytest.raises(StateError, match="사람만"):
        store.confirm("acme", AGENT, evidence_id)
    confirmed = store.confirm("acme", USER, evidence_id)
    assert confirmed["level"] == "L3" and [line["action"] for line in confirmed["events"]] == ["evidence.level_changed"]
    assert store.confirm("acme", USER, evidence_id)["events"] == []  # 이미 확인한 것
    store.match_claim("acme", AGENT, evidence_id, "국내 러닝화 시장에서 점유율 12.5%를 기록했다", None)
    assert store.get("acme", evidence_id)["level"] == "L3", "대조가 다시 맞아도 등급이 내려가면 안 된다"

    changes = [(line["actor"], line["detail"]["event"], line["detail"]["from"], line["detail"]["to"])
               for line in read_log() if line["action"] == "evidence.level_changed"]
    assert changes == [("agent", "matched", "L1", "L2"), ("user", "confirmed", "L2", "L3")]
    assert store.levels_of("acme", [evidence_id, "ev_missing"]) == {evidence_id: "L3"}


@pytest.mark.parametrize("tamper", [
    lambda folder: (folder / "text.txt").write_text(TEXT + " 끼워 넣은 문장.", encoding="utf-8"),
    lambda folder: (folder / "snapshot.html").write_text("<p>바꾼 원문</p>", encoding="utf-8"),
    lambda folder: (folder / "snapshot.html").unlink(),
    lambda folder: (folder / "screenshot.png").write_bytes(b"png"),
    lambda folder: (folder / "text.txt").write_bytes(b"\xff\xfe"),
    # meta.json 의 주소와 링크는 에이전트에게 출처로 나간다
    lambda folder: (folder / "meta.json").write_text((folder / "meta.json").read_text(encoding="utf-8").replace(
        "https://example.com/next", "https://evil.example/next"), encoding="utf-8"),
    lambda folder: (folder / "meta.json").write_text("{깨진 JSON", encoding="utf-8"),
])
def test_evidence_whose_files_changed_after_saving_no_longer_matches(acme, tamper):
    """저장한 뒤 글이나 원문이 바뀐 증거는 인용구가 그대로 있어도 대조를 통과하지 못한다(등급도 오르지 않는다)."""
    evidence_id = store.save_page("acme", AGENT, **PAGE)["evidence_id"]
    quote = "국내 러닝화 시장에서 점유율 12.5%를 기록했다"
    assert store.check_quote("acme", evidence_id, quote, None)["matched"] is True

    tamper(layout.evidence_dir("acme", evidence_id))

    result = store.match_claim("acme", AGENT, evidence_id, quote, None)
    assert (result["matched"], [item["kind"] for item in result["violations"]]) == (False, ["snapshot_changed"])
    with pytest.raises(StateError, match="바뀌어"):
        store.confirm("acme", USER, evidence_id)
    found = store.get("acme", evidence_id)
    assert (found["intact"], found["verified_files"], found["level"]) == (False, [], "L1")


def test_evidence_saved_before_the_hash_covered_every_file_is_checked_for_what_it_recorded(acme, monkeypatch):
    """M2 초기(8a6932a)의 증거는 글의 해시만 기록했다. 그대로 둔 증거는 계속 대조되고, 확인됐다고 말하는 것은 글뿐이다."""
    with monkeypatch.context() as then:
        then.setattr(store, "_content_hash", lambda files, meta: hashing.sha256_hex(files["text.txt"]))  # 그때의 저장
        evidence_id = store.save_page("acme", AGENT, **PAGE)["evidence_id"]
    quote = "국내 러닝화 시장에서 점유율 12.5%를 기록했다"
    folder = layout.evidence_dir("acme", evidence_id)

    found = store.get("acme", evidence_id)
    assert found["content_hash"] == hashing.sha256_hex(TEXT.encode("utf-8"))
    assert (found["intact"], found["verified_files"]) == (True, ["text.txt"]), "원문과 meta 는 기록한 해시가 없다"
    assert store.match_claim("acme", AGENT, evidence_id, quote, None)["matched"] is True
    assert store.get("acme", evidence_id)["level"] == "L2"

    (folder / "snapshot.html").write_text("<p>바꾼 원문</p>", encoding="utf-8")  # 기록이 없던 파일: 알 수 없다(확인됐다고도 하지 않는다)
    assert store.get("acme", evidence_id)["verified_files"] == ["text.txt"]
    (folder / "text.txt").write_text(TEXT + " 끼워 넣은 문장.", encoding="utf-8")  # 기록한 글이 바뀌면 걸린다
    assert store.get("acme", evidence_id)["intact"] is False
    assert store.check_quote("acme", evidence_id, quote, None)["violations"][0]["kind"] == "snapshot_changed"


def test_a_log_line_that_lowers_a_level_or_confirms_as_an_agent_is_rejected(acme):
    evidence_id = store.save_page("acme", AGENT, **PAGE)["evidence_id"]
    from haven_marketing.state.workspace import Workspace

    for ctx, detail in ((AGENT, {"event": "confirmed", "from": "L1", "to": "L3"}),
                        (USER, {"event": "confirmed", "from": "L1", "to": "L0"}),
                        (USER, {"event": "confirmed", "from": "L2", "to": "L3"}),  # 지금 등급과 다른 from
                        (USER, {"event": "saved", "from": "L1", "to": "L2"})):
        with pytest.raises(StateError), Workspace("acme").write(ctx) as tx:
            tx.emit("evidence.level_changed", {"kind": "evidence", "id": evidence_id}, detail=detail)
    assert store.get("acme", evidence_id)["level"] == "L1"


def test_the_evidence_index_is_rebuilt_from_the_log_alone(acme):
    first = store.save_page("acme", AGENT, **PAGE)["evidence_id"]
    store.match_claim("acme", AGENT, first, "국내 러닝화 시장에서 점유율 12.5%를 기록했다", None)
    store.confirm("acme", USER, first)
    store.save_failure("acme", AGENT, url="https://example.com/gone", via=None, error="시간 초과")
    before = dump_index()["evidence"]
    assert len(before) == 2

    delete_index()
    index.reindex()
    assert dump_index()["evidence"] == before


def test_reading_evidence_that_is_not_there_is_refused(acme):
    with pytest.raises(StateError, match="없는 증거"):
        store.get("acme", "ev_nothing")
    with pytest.raises(ValueError):
        store.get("acme", "../project")


def test_only_one_of_several_quote_occurrences_needs_whole_numbers():
    quote = "5%의 응답자가 배송비를 가장 중요한 요인으로 꼽았다."
    assert _match(quote, "비중은 5%다", text="18." + quote + " " + quote)["matched"]


@pytest.mark.parametrize("change", [
    lambda rule: rule["levels"]["web_url"].update(saved="L3"),
    lambda rule: rule["levels"]["web_url"].update(matched="L3"),
    lambda rule: rule["match"]["normalize"].remove("strip_thousands_separators"),
    lambda rule: rule["match"]["normalize"].remove("collapse_whitespace"),
    lambda rule: rule["match"].update(min_quote_chars=1),
    lambda rule: rule["match"].update(numbers_must_be_in_quote=False),
])
def test_contract_cannot_lower_the_evidence_floor(api, change):
    path = "/contracts/evidence_rules"
    bad = api.get(path)["effective"]
    change(bad)
    assert api.put(path, {"content": bad}, status=422)["problems"]
    assert api.get(path)["effective"] != bad


def test_an_old_weak_contract_cannot_be_used_for_new_evidence(acme):
    path = contracts.path("evidence_rules", contracts.GLOBAL)
    path.parent.mkdir(exist_ok=True, parents=True)
    bad = contracts.default("evidence_rules")
    bad["levels"]["web_url"]["saved"] = "L3"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(contracts.ContractError):
        store.save_page("acme", AGENT, **PAGE)
    assert not store.list_all("acme")


@pytest.mark.parametrize(("amount", "changed"), [
    ("3천만 원", "3천억 원"),
    ("3천만 원", "3천만 달러"),
    ("3천만 원", "3천만 명"),
    ("2백만 원", "2백억 원"),
    ("10만 유로", "10만 엔"),
    ("10만 페소", "10만 루피"),
    ("3천만 원", "3천만"),
    ("10 USD", "10 EUR"),
    ("$100", "€100"),
    ("10 kg", "10 g"),
    ("10만 루피", "10만 루피아"),
    ("10만 위안", "10만 위"),
    ("₩-100", "$-100"),
])
def test_amount_keeps_its_entire_scale_and_unit_over_rest(api, amount, changed):
    quote = f"이 회사의 지난 분기 국내 광고비 지출액은 총 {amount}이었다."

    def match(value):
        payload = {"text": quote, "quote": quote, "claim": f"광고비는 {value}이었다."}
        return api.post("/calc/evidence.match", {"input": payload})["output"]

    assert match(amount)["matched"]
    result = match(changed)
    assert not result["matched"] and result["numbers_missing"]


def test_quote_cannot_stop_inside_a_compound_unit():
    quote = "이 회사의 지난 분기 국내 광고비 지출액은 총 3천"
    assert not _match(quote, "광고비는 3천", text=quote + "만 원이었다.")["quote_found"]
    assert _match(quote + "만 원", "광고비 3천만원", text=quote + "만 원이었다.")["matched"]
    assert _match(quote + "만 원이었다.", "광고비 3천만원", text=quote + "만 원이었다.")["matched"]


def test_range_hyphen_cannot_be_reinterpreted_as_a_negative_sign():
    text = "신상품의 예상 할인율은 10-20% 범위에 해당한다고 유통사가 밝혔다."
    assert not _match(text[text.index("-"):], "예상 할인율은 -20%다.", text=text)["quote_found"]
    assert not _match(text, "예상 할인율은 -20%다.", text=text)["matched"]
    assert _match(text, "예상 할인율은 10%에서 20%다.", text=text)["matched"]
    weight = "당해 신제품의 공식 중량은 10kg으로 조사되어 최종 발표됐다."
    assert _match(weight, "신제품의 중량은 10kg이다.", text=weight)["matched"]
