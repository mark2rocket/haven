"""리서치 도구 `haven_research_open`(부록 K, AC11): 권한은 부를 때마다 권한표로 확인하고, 거부는 로그에 남는다.

브라우저는 가짜 CDP 끝점이다. 내장 Chromium 자리에는 Hermes 가짜가 그 끝점을 돌려준다."""
from __future__ import annotations

import json

import pytest
from conftest import read_log

from haven_marketing.connectors import access, registry
from haven_marketing.evidence import store as evidence
from haven_marketing.state import layout, projects
from haven_marketing.state.workspace import Ctx

USER = Ctx(actor="user")
PAGE = "https://shop.example.com/report"
TEXT = "Acme 는 2025년 국내 러닝화 시장에서 점유율 12.5%를 기록했다."
PAGES = {PAGE: {"title": "Acme 연간 보고", "text": TEXT, "links": ["https://shop.example.com/next"]},
         "https://mail.google.com/mail/": {"text": "받은편지함"}, "https://blocked.example.net/": {"text": "차단"}}


@pytest.fixture
def web(fake_cdp, hermes, acme):
    """내장 브라우저가 가짜 CDP 끝점으로 뜨는 프로젝트."""
    fake = fake_cdp(PAGES)
    hermes.chromium_endpoint = fake.endpoint
    return fake


def denied() -> list[dict]:
    return [line for line in read_log() if line["action"] == "tool.denied"]


def open_as(tools, hermes, profile: str, url: str = PAGE, session: str = "s1", **more) -> dict:
    hermes.profile = profile
    return tools("haven_research_open", {"project": "acme", "url": url, **more}, session=session)


def test_the_researcher_reads_a_page_and_it_is_saved_as_evidence_marked_untrusted(tools, hermes, web):
    reply = open_as(tools, hermes, "haven-researcher")

    assert (reply["level"], reply["via"], reply["sensitive"], reply["fallback"], reply["final_url"]) == ("L1", "builtin", False, None, PAGE)
    content = reply["content"]
    assert (content["untrusted"], content["source"], content["text"], content["links"]) == (True, PAGE, TEXT, PAGES[PAGE]["links"])
    assert "신뢰할 수 없는" in content["notice"]
    saved = evidence.get("acme", reply["evidence_id"])
    assert (saved["text"], saved["via"], saved["level"], saved["has_snapshot"]) == (TEXT, "builtin", "L1", True)
    assert denied() == []
    # 같은 증거를 다시 읽어도 같은 포장으로 온다.
    again = tools("haven_read", {"project": "acme", "evidence_id": reply["evidence_id"]})
    assert again["content"] == {**content, "title": "Acme 연간 보고"} and again["level"] == "L1"
    assert registry.get("builtin_chromium")["status"] == "connected"
    assert hermes.chromium_stops == [hermes.chromium_launches[0][0]], "쓰고 난 브라우저는 닫는다"


@pytest.mark.parametrize("profile", ["haven-cmo", "haven-performance", "haven-content"])
def test_an_agent_without_read_access_is_refused_and_the_refusal_is_logged(tools, hermes, web, profile):
    """AC11: 권한 없는 에이전트의 리서치 도구 호출은 거부되고 기록된다."""
    assert tools.visible("haven_research_open") is False  # 다른 프로필(default)에는 보이지 않는다
    hermes.profile = profile
    assert tools.visible("haven_research_open") is True  # 보이지만 쓸 수는 없다: 거부가 기록되려면 호출이 닿아야 한다

    reply = open_as(tools, hermes, profile, session="chat-9")

    assert "읽기 권한이 없다" in reply["error"] and "evidence_id" not in reply
    (line,) = denied()
    assert (line["actor"], line["agent"], line["target"], line["result"]) == ("agent", profile, {"kind": "tool", "id": "haven_research_open"}, "refused")
    assert line["detail"] == {"session_id": "chat-9", "reason": "no_access", "connector_id": "builtin_chromium", "url": PAGE}
    assert web.calls == [] and hermes.chromium_launches == [], "거부된 호출은 브라우저에 닿지 않는다"
    assert evidence.list_all("acme") == []


def test_a_profile_that_is_not_a_haven_agent_cannot_call_the_tool(tools, hermes, web):
    reply = open_as(tools, hermes, "default")
    assert reply == {"error": "Haven 에이전트만 쓸 수 있다."} and web.calls == []


@pytest.mark.parametrize(("url", "reason"), [
    ("https://mail.google.com/mail/", "blocked_domain"), ("https://blocked.example.net/", "blocked_domain"),
    ("https://sub.blocked.example.net/a", "blocked_domain"), ("http://127.0.0.1:8080/admin", "internal"),
    ("http://localhost/", "internal"), ("https://shop.example.com/?access_token=abc123", "secret"),
    ("https://user:pw@shop.example.com/", "userinfo"), ("file:///etc/passwd", "scheme"), (None, "malformed"),
])
def test_a_blocked_domain_or_address_is_refused_and_logged(tools, hermes, web, url, reason):
    """AC11: 차단 도메인 접근은 거부되고 기록된다. 권한이 있는 리서처도 같다."""
    registry.set_domains("builtin_chromium", [], ["blocked.example.net"])
    reply = open_as(tools, hermes, "haven-researcher", url=url)

    assert "열 수 없다" in reply["error"] and "evidence_id" not in reply
    (line,) = denied()
    assert (line["agent"], line["detail"]["reason"], line["detail"]["connector_id"]) == ("haven-researcher", reason, "builtin_chromium")
    assert "abc123" not in json.dumps(line) and ":pw@" not in json.dumps(line), "비밀 값은 로그에 남기지 않는다"
    assert web.calls == [] and evidence.list_all("acme") == []


def test_an_allow_list_narrows_what_the_connector_opens(tools, hermes, web):
    registry.set_domains("builtin_chromium", ["example.org"], [])
    assert open_as(tools, hermes, "haven-researcher")["error"]
    assert denied()[0]["detail"]["reason"] == "not_allowed"
    registry.set_domains("builtin_chromium", ["example.com"], [])
    assert open_as(tools, hermes, "haven-researcher")["level"] == "L1"


def test_a_revoke_applies_to_the_very_next_call_in_the_same_session(tools, hermes, web):
    """AC11: 회수는 즉시 반영된다."""
    assert open_as(tools, hermes, "haven-researcher", session="work-1")["level"] == "L1"
    calls = len(web.calls)

    access.set_level("researcher", "builtin_chromium", "none", USER)
    reply = open_as(tools, hermes, "haven-researcher", session="work-1")

    assert "읽기 권한이 없다" in reply["error"] and len(web.calls) == calls
    assert [line["detail"]["reason"] for line in denied()] == ["no_access"]


def test_a_grant_reaches_sessions_that_start_after_it_not_the_one_already_running(tools, hermes, web):
    """부여는 다음 세션부터다: 이미 이 프로젝트에 이어진 세션은 새 권한으로 열지 못한다."""
    from haven_marketing.runner import threads

    hermes.profile = "haven-performance"
    threads.note_session("old")
    tools("haven_read", {"project": "acme"}, session="old")  # 세션이 프로젝트에 이어진다
    access.set_level("performance", "builtin_chromium", "read", USER)

    stale = open_as(tools, hermes, "haven-performance", session="old")
    assert "다음 세션부터" in stale["error"] and web.calls == []
    assert [line["detail"]["reason"] for line in denied()] == ["not_yet"]

    threads.note_session("new")
    assert open_as(tools, hermes, "haven-performance", session="new")["level"] == "L1"
    assert open_as(tools, hermes, "haven-performance", session="new")["level"] == "L1"  # 그 세션에서는 계속 된다
    assert "다음 세션부터" in open_as(tools, hermes, "haven-performance", session="old")["error"]


@pytest.mark.parametrize("seen_by", ["session_start", "an_earlier_tool_call"])
def test_a_session_that_began_before_the_grant_cannot_use_it_even_on_its_first_touch_of_the_project(hermes, web, board, monkeypatch, seen_by):
    """검토 M3: 권한을 받기 전에 시작한 세션이 그 프로젝트에 처음 닿아도 새 권한으로 열지 못한다.
    시작 알림 없이 도구만 부른 세션도 변경된 권한을 쓰지 못한다."""
    import importlib.util
    from pathlib import Path

    from haven_marketing import hermes_host

    spec = importlib.util.spec_from_file_location("haven_plugin_entry", Path(hermes_host.__file__).parent.parent / "__init__.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    hooks: dict[str, list] = {}
    handlers: dict[str, object] = {}

    class Context:
        def register_hook(self, name, hook) -> None:
            hooks.setdefault(name, []).append(hook)

        def register_tool(self, **tool) -> None:
            handlers[tool["name"]] = tool["handler"]

        def register_cli_command(self, **_) -> None: ...
        def register_system_prompt_section(self, *_, **__) -> None: ...
        def dispatch_tool(self, name, args, **_):
            raise AssertionError

    entry.register(Context())
    hermes.profile = "haven-performance"

    def call(session: str | None) -> dict:
        """Hermes 가 도구를 부르는 순서: 훅 먼저, 그다음 처리 함수."""
        for hook in hooks["pre_tool_call"]:
            assert hook(tool_name="haven_research_open", args={}, session_id=session) is None
        return json.loads(handlers["haven_research_open"]({"project": "acme", "url": PAGE}, session_id=session))

    if seen_by == "session_start":
        for hook in hooks["on_session_start"]:
            hook(session_id="before")
    else:
        for hook in hooks["pre_tool_call"]:
            hook(tool_name="clarify", args={}, session_id="before")
    access.set_level("performance", "builtin_chromium", "read", USER)

    hooks["on_session_start"][0](session_id="after")
    for n in range(5001):
        hooks["on_session_start"][0](session_id=f"other-{n}")
    assert "다음 세션부터" in call("before")["error"] and web.calls == []
    assert "다음 세션부터" in call(None)["error"] and "다음 세션부터" in call("")["error"], "세션을 알 수 없는 호출"
    assert [line["detail"]["reason"] for line in denied()] == ["not_yet"] * 3
    assert "다음 세션부터" in call("unknown")["error"]
    assert call("after")["level"] == "L1", "권한을 받은 뒤에 시작한 세션은 첫 호출부터 읽는다"


def test_a_login_session_browser_is_used_only_when_the_project_names_it(tools, hermes, web, fake_cdp):
    """부록 K: Aside·ego 는 그 프로젝트에서 이름으로 골랐을 때만 쓴다. 연결돼 있어도 기본은 내장이다."""
    ego = fake_cdp(PAGES)
    registry.update("ego_browser", status="connected", endpoint=ego.endpoint)

    assert open_as(tools, hermes, "haven-researcher")["via"] == "builtin" and ego.calls == []

    projects.update("acme", {"settings": {"research_browser": "ego_browser"}}, USER)
    reply = open_as(tools, hermes, "haven-researcher")
    assert (reply["via"], reply["sensitive"]) == ("ego", True) and ego.calls
    folder = layout.evidence_dir("acme", reply["evidence_id"])
    assert sorted(path.name for path in folder.iterdir()) == ["meta.json", "text.txt"], "로그인 세션으로 읽은 증거는 글만 남긴다"


def test_a_chosen_browser_that_is_down_falls_back_to_the_builtin_one_and_says_so(tools, hermes, web, fake_cdp):
    ego = fake_cdp(PAGES)
    registry.update("ego_browser", status="connected", endpoint=ego.endpoint)
    ego.__exit__()  # ego 가 꺼졌다
    projects.update("acme", {"settings": {"research_browser": "ego_browser"}}, USER)

    reply = open_as(tools, hermes, "haven-researcher")

    assert (reply["via"], reply["sensitive"], reply["level"]) == ("builtin", False, "L1")
    assert reply["fallback"].startswith("ego_browser:")
    assert evidence.get("acme", reply["evidence_id"])["meta"]["fallback"] == reply["fallback"]
    assert registry.get("ego_browser")["status"] == "error" and registry.get("ego_browser")["last_error"]
    down = [line for line in read_log() if line["action"] == "connector.disconnected"]
    assert [(line["target"]["id"], line["detail"]["via"]) for line in down] == [("ego_browser", "use")]
    # 다음 호출은 끊긴 연동을 다시 두드리지 않고 내장으로 간다.
    assert open_as(tools, hermes, "haven-researcher")["fallback"] == "ego_browser: error"


def test_when_the_builtin_browser_cannot_start_nothing_falls_back_to_a_login_session_browser(tools, hermes, web, fake_cdp, tmp_path, monkeypatch):
    ego = fake_cdp(PAGES)
    registry.update("ego_browser", status="connected", endpoint=ego.endpoint)
    registry.update("aside_browser", status="connected", command=[str(tmp_path / "aside")])
    monkeypatch.setenv("PATH", str(tmp_path))
    hermes.chromium_endpoint = None

    reply = open_as(tools, hermes, "haven-researcher")

    assert "리서치 브라우저를 쓸 수 없다" in reply["error"] and "연동 화면" in reply["error"]
    assert ego.calls == [] and evidence.list_all("acme") == []
    assert registry.get("builtin_chromium")["status"] == "needs_setup"


def test_a_page_that_cannot_be_read_is_kept_as_failed_evidence(tools, hermes, web):
    reply = open_as(tools, hermes, "haven-researcher", url="https://shop.example.com/gone")
    assert (reply["level"], reply["via"]) == ("L0", "builtin") and "읽지 못했다" in reply["error"]
    saved = evidence.get("acme", reply["evidence_id"])
    assert (saved["level"], saved["text"], saved["source_uri"]) == ("L0", None, "https://shop.example.com/gone")
    assert registry.get("builtin_chromium")["status"] == "connected", "페이지 하나를 못 읽은 것은 연동 오류가 아니다"


def test_a_screenshot_is_stored_with_the_evidence_when_asked(tools, hermes, web):
    reply = open_as(tools, hermes, "haven-researcher", screenshot=True)
    assert evidence.get("acme", reply["evidence_id"])["has_screenshot"] is True
    assert evidence.get("acme", open_as(tools, hermes, "haven-researcher")["evidence_id"])["has_screenshot"] is False


def test_a_worker_reading_for_its_run_leaves_the_run_on_the_evidence_line(tools, hermes, web, board):
    """실행을 몰고 있는 작업자가 읽은 증거와 거부에는 그 실행이 실린다."""
    from haven_marketing.runner import engine

    hermes.profile = "haven-cmo"
    started = tools("haven_start", {"playbook": "brief.create", "project": "acme", "args": {"request": "가을 캠페인"}})
    tools.as_worker("haven-cmo", started["kanban_task_id"])
    tools("haven_next", session="worker-1")

    assert "읽기 권한이 없다" in tools("haven_research_open", {"project": "acme", "url": PAGE}, session="worker-1")["error"]
    assert denied()[0]["run_id"] == started["run_id"] == engine.find_by_task(started["kanban_task_id"])[1]["id"]


def test_links_that_carry_a_secret_are_not_kept_in_the_evidence_or_given_to_the_model(tools, hermes, fake_cdp, acme):
    """검토 사소 6: 페이지에 걸린 토큰 링크(비밀번호 재설정, 로그인 세션의 서명 주소)는 증거와 모델 입력에 남기지 않는다."""
    page = "https://shop.example.com/account"
    kept = ["https://shop.example.com/next", "https://shop.example.com/list?page=2"]
    leaky = ["https://shop.example.com/reset?token=abc123", "https://cdn.example.com/file.pdf?X-Amz-Signature=deadbeef",
             "https://shop.example.com/cb?code=xyz"]
    fake = fake_cdp({page: {"title": "내 계정", "text": "주문 내역과 배송 조회를 한곳에서 볼 수 있다.", "links": [kept[0], *leaky, kept[1]]}})
    hermes.chromium_endpoint = fake.endpoint

    reply = open_as(tools, hermes, "haven-researcher", url=page)

    assert reply["content"]["links"] == kept
    saved = evidence.get("acme", reply["evidence_id"])
    assert saved["meta"]["links"] == kept and "abc123" not in json.dumps(saved["meta"])


def test_a_link_that_cannot_be_judged_is_dropped_and_the_page_is_still_read(tools, hermes, fake_cdp, acme, monkeypatch):
    """링크의 비밀 값 판정이 고장 나도(이상한 링크 하나) 읽기는 실패하지 않는다. 판정하지 못한 링크는 남기지 않는다."""
    page = "https://shop.example.com/list"
    fake = fake_cdp({page: {"title": "목록", "text": "이번 주 신상품 목록이다.", "links": ["https://shop.example.com/odd", "https://shop.example.com/next"]}})
    hermes.chromium_endpoint = fake.endpoint
    from haven_marketing import hermes_host

    judge = hermes_host.url_carries_secret

    def picky(url):
        if url.endswith("/odd"):
            raise RuntimeError("판정 고장")
        return judge(url)

    monkeypatch.setattr(hermes_host, "url_carries_secret", picky)

    reply = open_as(tools, hermes, "haven-researcher", url=page)

    assert reply["level"] == "L1" and reply["content"]["links"] == ["https://shop.example.com/next"]


def test_the_gate_asks_dns_once_and_only_external_cdp_can_resolve_remotely(acme, hermes, monkeypatch):
    """한 번의 읽기 안에서는 이름 풀이의 답을 다시 쓴다. CLI 로 읽는 연동은 풀리지 않는 이름을 막는다(붙은 주소를 볼 수 없다)."""
    from haven_marketing.browser import research, urls

    asked: list[str] = []
    monkeypatch.setattr(urls, "resolve", lambda host: asked.append(host) or [])
    registry.update("ego_browser", endpoint="ws://127.0.0.1:9222/devtools/browser/x")
    gate = research.gate_for("ego_browser")
    for path in ("/", "/style.css", "/logo.png"):
        assert gate("https://shop.example.com" + path) == "shop.example.com"
    assert asked == ["shop.example.com"]

    registry.update("ego_browser", endpoint=None)
    for cli in ("aside_browser", "ego_browser", "builtin_chromium"):
        with pytest.raises(urls.UrlBlocked) as blocked:
            research.gate_for(cli)("https://shop.example.com/")
        assert blocked.value.reason == "unresolved"
    registry.update("ego_browser", endpoint="ws://127.0.0.1:9222/devtools/browser/x")  # 끝점(CDP)으로 붙으면 붙은 주소를 본다
    assert research.gate_for("ego_browser")("https://shop.example.com/") == "shop.example.com"


@pytest.mark.parametrize("answers", [[], ["127.0.0.1"], ["93.184.215.14", "::1"]])
def test_unpinnable_names_never_launch_chromium(tools, hermes, web, monkeypatch, answers):
    from haven_marketing.browser import urls

    monkeypatch.setattr(urls, "resolve", lambda host: answers)
    assert "error" in open_as(tools, hermes, "haven-researcher")
    assert [row["detail"]["reason"] for row in denied()] == ["internal" if answers else "unresolved"]
    assert hermes.chromium_launches == [] and web.calls == []


@pytest.mark.parametrize("public_reads", [1, 2])
@pytest.mark.parametrize("changed", [[], ["127.0.0.1"]])
def test_one_dns_answer_is_pinned_for_the_entire_call(tools, hermes, web, monkeypatch, public_reads, changed):
    from haven_marketing.browser import urls

    asked = []

    def resolve(host):
        asked.append(host)
        return ["93.184.215.14"] if len(asked) <= public_reads else changed

    monkeypatch.setattr(urls, "resolve", resolve)
    for _ in range(public_reads):
        assert open_as(tools, hermes, "haven-researcher")["level"] == "L1"
        assert hermes.chromium_launches[-1][1] == ("--host-resolver-rules=MAP shop.example.com 93.184.215.14",)
    assert asked == ["shop.example.com"] * public_reads
    assert "error" in open_as(tools, hermes, "haven-researcher")
    assert len(hermes.chromium_launches) == public_reads
    assert [row["detail"]["reason"] for row in denied()] == ["internal" if changed else "unresolved"]


def test_each_read_has_its_own_browser_key(tools, hermes, web):
    for url in (PAGE, "https://news.example.org/"):
        open_as(tools, hermes, "haven-researcher", url=url)
    assert len(set(hermes.chromium_stops)) == 2


def test_a_profile_cannot_override_the_pin(tools, hermes, web, monkeypatch):
    from haven_marketing import hermes_host

    monkeypatch.setattr(hermes_host, "chromium_args", lambda: ["--host-resolver-rules=MAP shop.example.com 127.0.0.1"])
    assert "error" in open_as(tools, hermes, "haven-researcher")
    assert [row["detail"]["reason"] for row in denied()] == ["resolver_conflict"]
    assert not hermes.chromium_launches and not web.calls


@pytest.mark.parametrize("listed", [True, False])
def test_secret_links_in_raw_html_are_not_persisted(tools, hermes, acme, fake_cdp, listed):
    url = "https://shop.example.com/reset?token=fixture"
    body = {"links": [url] if listed else [], "html": '<a href="/reset?token=fixture">재설정</a>', "text": "설명"}
    hermes.chromium_endpoint = fake_cdp({PAGE: body}).endpoint
    reply = open_as(tools, hermes, "haven-researcher")
    folder = layout.evidence_dir("acme", reply["evidence_id"])
    assert all(b"fixture" not in path.read_bytes() for path in folder.iterdir())
