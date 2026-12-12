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
