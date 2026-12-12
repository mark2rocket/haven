"""부록 L의 글자 수와 어휘·중복 판정."""
from haven_marketing import calc
from haven_marketing.contracts import changes, store
from haven_marketing.state.workspace import Ctx


def qa(*variants, fmt="ad_copy", placement="feed"):
    payload = dict(channel="meta", placement=placement, format=fmt, variants=list(variants))
    return calc.run("copy.qa", payload, store.load("acme"))


def variant(hook, body="함께 달려요", cta="shop_now"):
    return dict(hook=dict(text=hook, evidence_ids=[]), body=dict(text=body, evidence_ids=[]),
                cta=dict(code=cta, evidence_ids=[]))


def test_counts_before_folding_and_strict_limits(acme):
    result = qa(variant("가 Ａ👋🏽"))
    assert result["counts"] == [{"hook": 5, "body": 6}] and result["ok"]
    assert qa(variant("가" * 40, "나" * 125))["ok"]
    assert [v["kind"] for v in qa(variant("가" * 41, "나" * 126, "missing"))["violations"]] == ["length", "length", "vocab"]
    assert not qa(variant("가"), placement="missing")["ok"]
    assert not qa(variant("가", "나" * 73), placement="reels")["ok"]


def test_brand_is_project_only_and_folding_catches_insertions(acme):
    changes.put("brand_kit", {"banned_words": ["Sale", "최저가"], "tone_rules": ["친근한 어조로 쓴다"]},
                Ctx(actor="user"), project="acme")
    assert store.load("other").get("brand_kit")["banned_words"] == []
    assert qa(variant("ｒｕｎ"))["ok"]
    for text in ["Ｓ a-Ｌ.ｅ", "최\u200b저  가", "최-저가"]:
        assert [v["kind"] for v in qa(variant(text))["violations"]] == ["banned"]


def test_pairwise_jaccard_boundary_and_longform(acme):
    result = qa(variant("abc", "de"), variant("ABC", "ＤＥＦ"))
    assert result["overlaps"] == [{"left": 0, "right": 1, "percent": 80}]
    assert result["violations"][0]["kind"] == "duplicate"
    assert qa(variant("abc", "de"), variant("ABC", "defg"))["ok"]
    for n in (299, 300, 3000, 3001):
        section = {"heading": dict(text="시작", evidence_ids=[]), "body": dict(text="가" * n, evidence_ids=[])}
        assert qa({"sections": [section]}, fmt="longform")["ok"] == (300 <= n <= 3000)


def test_rest_uses_project_vocabulary_and_evidence_line(acme, api):
    item = variant("함께 걸어요", "함께 ３번 걸어 볼까요")
    body = {"project": "acme", "input": dict(channel="meta", placement="feed", format="post", variants=[item])}
    result = api.post("/calc/copy.qa", body)["output"]
    assert result["violations"][0]["field"] == "/variants/0/body/evidence_ids"
    item["body"]["evidence_ids"] = ["ev_example"]
    assert api.post("/calc/copy.qa", body)["output"]["ok"]
    api.put("/contracts/brand_kit", {"content": {"banned_words": ["함께"]}}, project="acme")
    assert not api.post("/calc/copy.qa", body)["output"]["ok"]
    api.put("/contracts/brand_kit", {"content": {"fonts": {"body": "../font.ttf"}}}, project="acme", status=422)
    api.put("/contracts/brand_kit", {"content": {"logo": {"file": "../logo.png"}}}, project="acme", status=422)
    api.put("/contracts/brand_kit", {"content": {"banned_words": ["---"]}}, project="acme", status=422)
    assert api.get("/contracts/brand_kit", project="acme")["versions"] == {"global": None, "project": 1}


def test_old_brand_layer_can_be_recovered_without_loading_old_paths(acme, api):
    import json

    path = store.path("brand_kit", store.PROJECT, "acme")
    path.parent.mkdir(parents=True, exist_ok=True)
    old = dict(version=3, logo={"file": "logo.png"}, fonts={"heading": "Pretendard"}, banned_words=["보장"])
    path.write_text(json.dumps(old), encoding="utf-8")
    url = "/contracts/brand_kit"
    failed = api.get(url, project="acme", status=422)
    assert failed["project_layer"] == old and "source_id" in failed["migration"] and "default" in failed["migration"]
    assert json.loads(path.read_text(encoding="utf-8")) == old
    api.put(url, {"expected_version": 3, "content": {"banned_words": old["banned_words"]}}, project="acme")
    saved = api.get(url, project="acme")
    assert saved["versions"]["project"] == 4 and saved["effective"]["banned_words"] == ["보장"]
    assert saved["effective"]["logo"]["file"] is None


def test_symbols_before_compatibility_expansion_and_final_jamo(acme):
    changes.put("brand_kit", {"banned_words": ["sale", "한정", "abc"]}, Ctx(actor="user"), project="acme")
    for text in ("S™ALE", "Ｓ℠a-lＥ", "ㅎㅏㄴㅈㅓㅇ", "하ㄴ정", "한™정", "ⓐⓑⓒ"):
        assert [v["kind"] for v in qa(variant(text))["violations"]] == ["banned"], text
    assert qa(variant("함께 출발"))["ok"]


def test_symbols_are_optional_individually_in_all_positions(acme):
    from itertools import product

    for term in ("sale", "ⓢⓐⓛⓔ"):
        changes.put("brand_kit", {"banned_words": [term]}, Ctx(actor="user"), project="acme")
        for parts in product("Sⓢ", ("", "™"), "aⓐ", ("", "℠"), "Ｌⓛ", ("", "™"), "eⓔ"):
            text = "".join(parts)
            assert [v["kind"] for v in qa(variant(text))["violations"]] == ["banned"], text
        assert qa(variant("Sx™ⓐLE"))["ok"]  # 실제 글자는 건너뛰지 않는다.
        assert not qa(variant("S™", "ⓐLE"))["ok"]
        assert not qa(variant("S" + "™" * 32 + "ⓐLE"))["ok"]
    changes.put("brand_kit", {"banned_words": ["stale"]}, Ctx(actor="user"), project="acme")
    assert qa(variant("S™ALE"))["ok"]  # ™에서 t만 골라 읽지 않는다.


def test_fillers_do_not_hide_words_or_count_as_content(acme, api):
    api.put("/contracts/brand_kit", {"content": {"banned_words": ["한정"]}}, project="acme")
    for filler in ("\u115f", "\u1160", "\u3164", "\uffa0"):
        result = qa(variant("한" + filler + "정"))
        assert result["counts"][0]["hook"] == 3
        assert [v["kind"] for v in result["violations"]] == ["banned"]
        assert [v["kind"] for v in qa(variant(filler))["violations"]] == ["empty"]
        assert qa(variant("go"), variant("g" + filler + "o"))["overlaps"][0]["percent"] == 100
        api.put("/contracts/brand_kit", {"content": {"banned_words": [filler]}}, project="acme", status=422)
    api.put("/contracts/brand_kit", {"content": {"banned_words": ["한\u3164정"]}}, project="acme")
    assert not qa(variant("한정"))["ok"]


def test_banned_symbols_in_longform_and_cta(acme, api):
    api.put("/contracts/brand_kit", {"content": {"banned_words": ["sale"]}}, project="acme")
    api.put("/contracts/channel_vocab", {"content": {"cta": {"shop_now": {"label": "S™ⓐLE"}}}}, project="acme")
    assert [v["kind"] for v in qa(variant("구매"))["violations"]] == ["banned"]
    sections = [
        {"heading": dict(text="시작", evidence_ids=[]), "body": dict(text="S™", evidence_ids=[])},
        {"heading": dict(text="다음", evidence_ids=[]), "body": dict(text="ⓐLE" + "a" * 300, evidence_ids=[])},
    ]
    result = qa({"sections": sections}, fmt="longform")
    assert [v["kind"] for v in result["violations"]] == ["banned"]
