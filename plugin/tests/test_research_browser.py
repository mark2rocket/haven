"""읽기 전용 브라우저 어댑터(부록 K): 가드, 고정된 추출 식, 요청 걸러내기, 이동과 다운로드 거부. 가짜 CDP·가짜 CLI 로만 시험한다."""
from __future__ import annotations

import json
import os
import stat
import sys

import pytest

from haven_marketing.browser import cdp, core, repl, urls

PAGE = "https://shop.example.com/report"
TEXT = "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다."
PAGES = {PAGE: {"title": "Acme 연간 보고", "text": TEXT, "links": ["https://shop.example.com/next", "https://other.example.org/"],
                "html": "<html><body><p>원문</p></body></html>"}}
READ_ONLY_METHODS = {
    "Target.createTarget", "Target.attachToTarget", "Target.closeTarget", "Network.enable", "Network.setBypassServiceWorker",
    "Emulation.setScriptExecutionDisabled", "Page.setDownloadBehavior", "Page.enable", "Page.setLifecycleEventsEnabled",
    "Page.getFrameTree", "Fetch.enable", "Fetch.continueRequest", "Fetch.failRequest", "Page.navigate", "Runtime.evaluate",
    "Page.captureScreenshot",
}


def gate(url: str) -> str:
    return urls.check(url, block=["blocked.example.net"])


def test_a_page_is_read_in_a_guarded_new_tab_with_the_fixed_expression_only(fake_cdp):
    fake = fake_cdp(PAGES)
    page = cdp.CdpBrowser(fake.endpoint, gate).open(PAGE)

    assert (page.url, page.title, page.text, page.html, page.png) == (PAGE, "Acme 연간 보고", TEXT, PAGES[PAGE]["html"], None)
    assert page.links == ("https://shop.example.com/next", "https://other.example.org/")
    methods = fake.methods()
    assert set(methods) <= READ_ONLY_METHODS, set(methods) - READ_ONLY_METHODS
    # 가드는 페이지를 열기 전에 건다: 스크립트 실행 끔, 다운로드 거부.
    for guard in ("Emulation.setScriptExecutionDisabled", "Page.setDownloadBehavior", "Fetch.enable"):
        assert methods.index(guard) < methods.index("Page.navigate")
    calls = dict(fake.calls)
    assert calls["Emulation.setScriptExecutionDisabled"] == {"value": True}
    assert calls["Page.setDownloadBehavior"] == {"behavior": "deny"}
    assert [params["expression"] for method, params in fake.calls if method == "Runtime.evaluate"] == [core.PAGE_DATA]
    assert methods[0] == "Target.createTarget" and methods[-1] == "Target.closeTarget"  # 새 탭을 열고 닫는다
    assert calls["Target.createTarget"] == {"url": "about:blank"}
    with pytest.raises(Exception):  # 페이지는 만든 뒤에 바뀌지 않는다
        page.text = "바꾼 글"


def test_a_screenshot_is_taken_only_when_asked(fake_cdp):
    fake = fake_cdp(PAGES)
    assert cdp.CdpBrowser(fake.endpoint, gate).open(PAGE, screenshot=True).png.startswith(b"\x89PNG")
    assert fake.methods().count("Page.captureScreenshot") == 1


def test_only_same_origin_passive_get_requests_of_the_page_are_let_through(fake_cdp):
    requests = [
        {"url": "https://shop.example.com/style.css", "type": "Stylesheet"},
        {"url": "https://shop.example.com/logo.png", "type": "Image"},
        {"url": "https://cdn.example.org/tracker.png", "type": "Image"},  # 다른 출처
        {"url": "http://shop.example.com/logo.png", "type": "Image"},  # 다른 스킴
        {"url": "https://shop.example.com:8443/logo.png", "type": "Image"},  # 다른 포트
        {"url": "https://shop.example.com/api", "type": "XHR"},
        {"url": "https://shop.example.com/app.js", "type": "Script"},
        {"url": "https://shop.example.com/submit", "method": "POST", "type": "Document"},
        {"url": "https://shop.example.com/frame.html", "type": "Document", "frame": "frame-2"},  # 다른 프레임
        {"url": "https://shop.example.com/logo.png?access_token=abc", "type": "Image"},  # 비밀 값이 실린 주소
        {"url": "http://127.0.0.1/admin.png", "type": "Image"},
    ]
    fake = fake_cdp({PAGE: {**PAGES[PAGE], "requests": requests}})
    cdp.CdpBrowser(fake.endpoint, gate).open(PAGE)
    assert fake.decisions == [(PAGE, "continue"), (requests[0]["url"], "continue"), (requests[1]["url"], "continue"),
                              *[(request["url"], "fail") for request in requests[2:]]]


@pytest.mark.parametrize(("pages", "message"), [
    ({PAGE: {"redirect": "https://other.example.org/landing"}, "https://other.example.org/landing": {"text": "다른 출처"}}, "이동"),
    ({PAGE: {"redirect": "https://blocked.example.net/x"}, "https://blocked.example.net/x": {"text": "차단 도메인"}}, "이동"),
    ({PAGE: {"redirect": "http://169.254.169.254/latest/"}, "http://169.254.169.254/latest/": {"text": "내부"}}, "이동"),
    ({PAGE: {"download": True}}, "다운로드"),
    ({}, "열 수 없다"),
    ({PAGE: {**PAGES[PAGE], "final_url": "https://blocked.example.net/moved"}}, "옮겨 갔다"),
    ({PAGE: {**PAGES[PAGE], "final_url": "http://localhost/admin"}}, "옮겨 갔다"),
])
def test_a_page_that_moves_away_downloads_or_does_not_exist_is_not_read(fake_cdp, pages, message):
    fake = fake_cdp(pages)
    with pytest.raises(core.PageError, match=message):
        cdp.CdpBrowser(fake.endpoint, gate).open(PAGE)
    assert fake.methods()[-1] == "Target.closeTarget", "실패해도 탭은 닫는다"
    assert all(url == PAGE or decision == "fail" for url, decision in fake.decisions)


def test_a_redirect_within_the_same_origin_is_followed(fake_cdp):
    moved = "https://shop.example.com/report-2025"
    fake = fake_cdp({PAGE: {"redirect": moved}, moved: {**PAGES[PAGE], "final_url": moved}})
    assert cdp.CdpBrowser(fake.endpoint, gate).open(PAGE).url == moved


@pytest.mark.parametrize("url", ["http://127.0.0.1:9222/json", "https://blocked.example.net/", "file:///etc/hosts", "https://a@example.com/"])
def test_a_blocked_url_never_reaches_the_browser(fake_cdp, url):
    fake = fake_cdp(PAGES)
    with pytest.raises(urls.UrlBlocked):
        cdp.CdpBrowser(fake.endpoint, gate).open(url)
    assert fake.calls == []


def test_a_browser_that_is_not_there_is_a_connector_error_not_a_page_error(fake_cdp):
    fake = fake_cdp(PAGES)
    endpoint = fake.endpoint
    fake.__exit__()
    with pytest.raises(core.BrowserError):
        cdp.CdpBrowser(endpoint, gate).open(PAGE)


@pytest.mark.parametrize("endpoint", ["ws://example.com:9222/devtools", "wss://127.0.0.1:9222/x", "http://127.0.0.1:9222", "ws://127.0.0.1/x",
                                      "ws://user@127.0.0.1:9222/x", "ws://127.0.0.1:9222/x?token=1", None, ""])
def test_the_cdp_endpoint_must_be_a_local_websocket(endpoint):
    with pytest.raises(ValueError):
        cdp.CdpBrowser(endpoint, gate)


def test_the_builtin_browser_is_launched_once_per_use_and_closed(fake_cdp, hermes):
    fake = fake_cdp(PAGES)
    hermes.chromium_endpoint = fake.endpoint
    browser = cdp.BuiltinBrowser("haven-research:acme", gate)
    assert browser.open(PAGE).text == TEXT and browser.open(PAGE).text == TEXT
    browser.close()
    browser.close()
    assert hermes.chromium_launches == [("haven-research:acme", ())] and hermes.chromium_stops == ["haven-research:acme"]


# ---- Aside·ego: CLI 의 REPL ----

SHIM = """#!{python}
import json, sys
record = {{"argv": sys.argv[1:], "stdin": sys.stdin.read()}}
open({record!r}, "w", encoding="utf-8").write(json.dumps(record))
{body}
"""


def shim(tmp_path, name: str, body: str):
    """tmp 안의 가짜 CLI. 받은 인자와 표준 입력을 적어 둔다."""
    record = tmp_path / f"{name}.json"
    path = tmp_path / name
    path.write_text(SHIM.format(python=sys.executable, record=str(record), body=body), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return [str(path)], lambda: json.loads(record.read_text(encoding="utf-8")) if record.exists() else None


def reply(data: dict) -> str:
    return f"print('noise before')\nprint({('HAVEN_RESEARCH_CAPTURE ' + json.dumps(data))!r})"


CAPTURED = {"url": PAGE, "title": "Acme 연간 보고", "text": TEXT, "links": ["https://shop.example.com/next"], "html": None}


def test_aside_is_read_through_its_repl_with_the_fixed_script(tmp_path, hermes):
    command, received = shim(tmp_path, "aside", reply(CAPTURED))
    page = repl.AsideBrowser(command, gate).open(PAGE)
    assert (page.url, page.text, page.html) == (PAGE, TEXT, None)
    argv = received()["argv"]
    assert argv[0] == "repl" and len(argv) == 2
    source = argv[1]
    assert json.dumps(PAGE) in source and 'openTab("about:blank")' in source and "await close()" in source
    assert "Emulation.setScriptExecutionDisabled" in source and '"behavior": "deny"' in source
    assert 'redirect: "error"' in source  # 이동을 따라가지 않는다


def test_ego_is_read_through_its_repl_with_the_fixed_script(tmp_path, hermes):
    command, received = shim(tmp_path, "ego-browser", reply(CAPTURED))
    page = repl.EgoBrowser(command, gate).open(PAGE)
    assert page.links == ("https://shop.example.com/next",)
    call = received()
    assert call["argv"] == ["nodejs"]
    assert json.dumps(PAGE) in call["stdin"] and json.dumps(core.PAGE_DATA) in call["stdin"]
    assert "Fetch.failRequest" in call["stdin"] and "task.close()" in call["stdin"]


@pytest.mark.parametrize(("body", "error"), [
    ("sys.exit(3)", core.BrowserError),
    ("print('끝났지만 결과 줄이 없다')", core.BrowserError),
    ("print('HAVEN_RESEARCH_CAPTURE {깨진 json')", core.BrowserError),
    ("sys.stderr.write('Error: Research navigation refused'); sys.exit(1)", core.PageError),
    (reply({"url": "https://blocked.example.net/moved", "title": "", "text": "", "links": []}), core.PageError),
    (reply({"url": PAGE}), core.BrowserError),
])
def test_a_cli_that_fails_or_answers_badly_is_an_error(tmp_path, hermes, body, error):
    command, _ = shim(tmp_path, "ego-browser", body)
    with pytest.raises(error):
        repl.EgoBrowser(command, gate).open(PAGE)


def test_a_blocked_url_never_reaches_the_cli(tmp_path, hermes):
    command, received = shim(tmp_path, "aside", reply(CAPTURED))
    with pytest.raises(urls.UrlBlocked):
        repl.AsideBrowser(command, gate).open("http://localhost:3000/")
    assert received() is None


def test_the_cli_is_the_configured_one_or_the_one_on_the_path(tmp_path, monkeypatch):
    command, _ = shim(tmp_path, "aside", "")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert repl.locate("aside_browser", None) is None and repl.locate("ego_browser", None) is None
    assert repl.locate("aside_browser", command) == command
    assert repl.locate("aside_browser", [str(tmp_path / "gone")]) is None
    monkeypatch.setenv("PATH", str(tmp_path))
    assert repl.locate("aside_browser", None) == command
    assert os.environ["PATH"] == str(tmp_path)
