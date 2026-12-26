"""승인된 내 작업은 이름이 바뀌어도 한 줄기로 쌓이고, 사본에는 증거 원문을 싣지 않는다."""
import unicodedata

import pytest
from conftest import approved_brief
from test_custom_run import DRAFT, begin
from test_custom_tasks import CREATE, TASK
from test_folders import folder, state
from test_review import PASS, USER, decide

from haven_marketing import exports, folders
from haven_marketing.evidence import store
from haven_marketing.runner import engine
from haven_marketing.state import layout, versions
from haven_marketing.state.workspace import Ctx

NOTICE = "기본 검사만 했습니다(틀의 항목, 출처가 실제로 연 페이지인지). 내용과 숫자는 검증되지 않았습니다."
URL = "https://example.org/news"
QUOTE = "회원에게만 공개한 지난달 광고비 합계는 3,400,000원이고 전환은 120건이다."
PAGE = f"회원 전용 월간 자료입니다.\n{QUOTE}\n다음 달 계획은 따로 알립니다."


def waiting(board, name, *, sensitive=False):
    caller, start = begin(board, name)
    rid = start["run_id"]
    body = "회원만 보는 인용구" if sensitive else "결과 <내용>과 수치"
    page = store.save_page("acme", Ctx(run_id=rid), url=URL, final_url=URL, title="주간 소식",
                           text=body, links=[], via="aside" if sensitive else "builtin", sensitive=sensitive)
    eid = page["evidence_id"]
    draft = {"sections": [{"title": "요약", "body": body}, DRAFT["sections"][1]],
             "sources": [{"section": "요약", "evidence_id": eid}]}
    assert engine.submit("acme", rid, draft, caller, board)["status"] == "reviewing"
    reply = decide(board, engine.get("acme", rid), "pass", "대조한 글 " + body if sensitive else PASS)
    return reply["reason"]["approval_ids"][0], eid


def approve(api, card):
    reply = api.post("/approvals/" + card + "/approve")
    assert reply["run"]["status"] == "succeeded"
    return api.get("/approvals/" + card)["artifact_id"]


def test_approved_copies_keep_first_stem(api, acme, board):
    approved_brief(acme)
    target = folder() / "7 내 작업"
    assert not target.exists()
    task = api.post("/custom-tasks", {**CREATE, "name": "주간/보고.서"})
    card, eid = waiting(board, task["name"])
    assert not (folder() / "7 내 작업").exists()
    aid = approve(api, card)
    first = folder() / "7 내 작업/주간 보고.서 v1.md"
    doc = first.read_text()
    assert NOTICE in doc and doc.index("## 요약") < doc.index("## 다음 주") < doc.index("## 출처")
    assert "결과 &lt;내용&gt;" in doc and "모름" in doc
    for value in ["요약", "주간 소식", URL]:
        assert value in doc.split("## 출처")[1]
    assert eid not in doc and aid not in doc
    api.put("/custom-tasks/" + task["id"], {**TASK, "name": "새 이름", "base_revision": 1})
    assert approve(api, waiting(board, "새 이름")[0]) == aid
    api.post("/custom-tasks", {**CREATE, "name": "주간:보고.서", "request_key": "two"})
    assert approve(api, waiting(board, "주간:보고.서")[0]) != aid
    assert not state(api)["last_error"]
    second = target / "주간 보고.서 v2.md"
    other = target / "주간 보고.서 (2) v1.md"
    assert first.read_text() == doc and second.read_text().startswith("# 새 이름 · v2")
    assert other.read_text().startswith("# 주간:보고.서")
    index = (folder() / "목차.md").read_text()
    assert "새 이름" in index and "브리프 v1.md" in index
    assert all(str(path.relative_to(folder())) in index for path in [first, second, other])


@pytest.mark.parametrize("sensitive", [False, True])
def test_export_and_sensitive_sources(api, acme, board, sensitive):
    api.post("/custom-tasks", CREATE)
    card, eid = waiting(board, TASK["name"], sensitive=sensitive)
    aid = approve(api, card)
    route = "/projects/acme/exports"
    exported = api.post(route, {"artifact_id": aid, "format": "html"})
    html = api.get(route + "/" + exported["file"]).text
    assert NOTICE in html and URL in html and "주간 소식" in html and "요약" in html
    assert aid not in html and eid not in html
    error = api.post(route, {"artifact_id": aid, "format": "csv"}, status=409)["error"]
    assert "내 작업" in error and "HTML" in error and "custom_result" not in error
    if sensitive:
        doc = (folder() / "7 내 작업/주간 보고 v1.md").read_text()
        for text in [html, doc]:
            assert "회원만 보는 인용구" not in text and exports.WITHHELD_QUOTE in text and "모름" in text
        assert versions.read_data(acme, aid)["sections"][0]["body"] == "회원만 보는 인용구"
    else:
        assert "결과 &lt;내용&gt;" in html


def login_copies(api, acme, board, name, page, cited, other, *, title="다음 주"):
    api.post("/custom-tasks", {**CREATE, "name": name, "sections": ["요약", title]})
    caller, start = begin(board, name)
    rid = start["run_id"]
    eid = store.save_page("acme", Ctx(run_id=rid), url=URL, final_url=URL, title="회원 자료",
                          text=page, links=[], via="aside", sensitive=True)["evidence_id"]
    draft = {"sections": [{"title": "요약", "body": cited}, {"title": title, "body": other}],
             "sources": [{"section": "요약", "evidence_id": eid}]}
    assert engine.submit("acme", rid, draft, caller, board)["status"] == "reviewing"
    card, = decide(board, engine.get("acme", rid), "pass", PASS)["reason"]["approval_ids"]
    aid = approve(api, card)
    route = "/projects/acme/exports"
    file = api.post(route, {"artifact_id": aid, "format": "html"})["file"]
    html = api.get(route + "/" + file).text
    doc = (folder() / "7 내 작업" / f"{name} v1.md").read_text()
    assert versions.read_data(acme, aid)["sections"] == draft["sections"]
    return doc, html


def test_login_text_in_section_title_hides_the_section(api, acme, board):
    for text in login_copies(api, acme, board, TASK["name"], PAGE, "요약문", "관련 비공개 세부 내용", title=QUOTE):
        assert QUOTE not in text and "관련 비공개 세부 내용" not in text


@pytest.mark.parametrize("page, cited, copied", [
    ("회원만 보는 광고비", "회원만 보는 광고비", "회원만 보는 광고비"),
    ("회원만 보는 광고비", "지난달 정리", "회원만   보는 광고비"),
    ("페이지의 기록", "비공개 집계 결과", "비공개 집계 결과"),
    (PAGE, "지난달 요약 " + QUOTE, QUOTE),
    (PAGE, "광고비가 늘었다", QUOTE),
    (PAGE.replace("\n", " "), "광고비가 늘었다", QUOTE),
    (QUOTE, "광고비가 늘었다", QUOTE),
    ("다른 자료", "처음입니다! 가린 항목에만 있는 문장입니다. 마지막입니다.", "가린 항목에만 있는 문장입니다."),
    ("앞쪽\n지출   합계는 회원에게만 공개\n뒤쪽", "요약", "지출 합계는 회원에게만 공개"),
    ("지난달 광고비는 회원에게 공개합니다.", "요약", unicodedata.normalize("NFD", "지난달 광고비는 회원에게 공개합니다.")),
    ("지난달에집행한비용은사백만원", "요약", "집행한비용은사백"),
    ("봄 여 름 가 을", "요약", "봄 여 름 가 을"),
])
def test_uncited_section_cannot_repeat_login_text(api, acme, board, page, cited, copied):
    doc, html = login_copies(api, acme, board, TASK["name"], page, cited, "확인할 것 " + copied)
    for text in (doc, html):
        assert copied not in text and text.count(exports.WITHHELD_QUOTE) == 2
        assert "다음 주" in text and "회원 자료" in text and URL in text


@pytest.mark.parametrize("cited, page, other", [
    ("전월 성과", PAGE, "전월에 삼백사십만 원을 집행했다."),
    ("주간", "회원 전용 집계", "주간 계획은 내일 작성한다."),
    ("지난달보고서요약", "지난달보고서요약", "지난달보고서요 금요일에 받았다."),
    ("요약", "지난달\n집행한비용", "지난달 집행한비용은 확인 중이다."),
    ("요약", "지난달. 집행한비용", "지난달. 집행한비용은 확인 중이다."),
    ("이번 달 정리", "주간 보고와 별도 결산", "회원 매출이 늘어 예산 증액을 검토한다."),
])
def test_short_fragments_and_task_names_stay_visible(api, acme, board, cited, page, other):
    name = "주간 보고와 별도 결산"
    doc, html = login_copies(api, acme, board, name, page, cited, other)
    for text in (html, doc):
        assert name in text and other in text
        assert text.count(exports.WITHHELD_QUOTE) == 1
    assert f"{name} v1.md" in (folder() / "목차.md").read_text()


@pytest.mark.parametrize("damage", ["permission", "changed"])
def test_unreadable_login_text_stops_export_with_guidance(api, acme, board, monkeypatch, damage):
    api.post("/custom-tasks", CREATE)
    card, eid = waiting(board, TASK["name"], sensitive=True)
    aid = approve(api, card)
    folders.wait()

    def denied(*args):
        raise PermissionError()

    if damage == "permission":
        monkeypatch.setattr(store, "get", denied)
    else:
        (layout.evidence_dir("acme", eid) / "text.txt").write_text("달라진 글")
    reply = api.post("/projects/acme/exports", {"artifact_id": aid, "format": "html"}, status=409)
    assert "로그인" in reply["error"] and "PermissionError" not in reply["error"]
    api.post("/folders/refill")
    assert state(api)["last_error"]["message"] == reply["error"]


def test_unfamiliar_type_does_not_block_other_outputs(acme, api, monkeypatch):
    approved_brief(acme)
    folders.wait()
    read = folders.list_results
    monkeypatch.setattr(folders, "list_results", lambda meta: [{"type": "unknown", "playbook_id": None}, *read(meta)])
    path = folder() / "1 기획/브리프 v1.md"
    path.unlink()
    api.post("/folders/refill")
    assert path.exists() and "브리프 v1.md" in (folder() / "목차.md").read_text()


def test_unknown_export_is_refused_before_reading_data(api, acme, monkeypatch):
    monkeypatch.setattr(versions, "get", lambda *args: {"type": "unknown", "version": 1})
    reply = api.post("/projects/acme/exports", {"artifact_id": "sample", "format": "html"}, status=409)
    assert "내보낼 수 없는" in reply["error"]


@pytest.mark.parametrize("quote", [QUOTE, PAGE, PAGE.replace("\n", " ")])
def test_copied_login_quote_in_reading_material_stays_private(api, acme, board, quote):
    approved_brief(acme)
    eid = store.save_page("acme", USER, url=URL, final_url=URL, title="자료", text=quote, links=[],
                          via="aside", sensitive=True)["evidence_id"]
    researcher = engine.Caller(actor="agent", agent="haven-researcher")
    rid = engine.start("research.run", "acme", {"request": "조사"}, engine.USER)["run_id"]
    engine.submit("acme", rid, {"questions": ["성과는?"], "urls": []}, researcher)
    fact = {"id": "f1", "text": quote, "quote": quote, "evidence_ids": [eid]}
    result = {"facts": [fact], "inferences": [], "open_questions": []}
    assert engine.submit("acme", rid, result, researcher)["status"] == "succeeded"
    api.post("/custom-tasks", {**CREATE, "reads": ["research"]})
    caller, start = begin(board)
    rid = start["run_id"]
    assert QUOTE in start["input"]["materials"][0]["data"]["facts"][0]["quote"]
    copied = "조사 내용 " + QUOTE.replace(" ", "   ")
    draft = {**DRAFT, "sections": [{"title": "요약", "body": copied}, DRAFT["sections"][1]]}
    assert engine.submit("acme", rid, draft, caller, board)["status"] == "reviewing"
    reply = decide(board, engine.get("acme", rid), "pass", PASS + " " + copied)
    aid = approve(api, reply["reason"]["approval_ids"][0])
    route = "/projects/acme/exports"
    exported = api.post(route, {"artifact_id": aid, "format": "html"})
    html = api.get(route + "/" + exported["file"]).text
    for text in [(folder() / "7 내 작업/주간 보고 v1.md").read_text(), html]:
        assert "3,400,000" not in text and exports.WITHHELD_QUOTE in text and "모름" in text
