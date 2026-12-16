"""연동 목록과 권한표(PRD §4.4, AC11): 기본값, 부여·회수, 거부 기록."""
from __future__ import annotations

import json

import pytest
from conftest import read_log

from haven_marketing import enums
from haven_marketing.connectors import access, registry
from haven_marketing.roster import load_roster
from haven_marketing.state import layout, projects
from haven_marketing.state.workspace import Ctx, StateError

USER = Ctx(actor="user")


def test_the_list_is_three_browsers_and_two_media_connectors_that_are_only_listed():
    listed = {item["id"]: item for item in registry.list_all()}
    assert list(listed) == ["aside_browser", "ego_browser", "builtin_chromium", "meta_ads", "google_ads"]
    assert set(listed) == set(enums.values("connector_provider"))
    assert {item["kind"] for item in listed.values()} == set(enums.values("connector_kind"))
    assert [key for key, item in listed.items() if item["planned"]] == ["meta_ads", "google_ads"]
    # 로그인 세션을 쓰는 것은 Aside·ego 다. 연결하기 전에는 아무것도 연결돼 있지 않다.
    assert [key for key, item in listed.items() if item["login_session"]] == ["aside_browser", "ego_browser"]
    assert {item["status"] for item in listed.values()} == {"disconnected", "needs_setup"}
    assert not layout.connectors_file().exists(), "목록을 읽는 것만으로 파일이 생기면 안 된다"


def test_a_media_connector_cannot_be_connected_or_granted_yet(acme):
    with pytest.raises(StateError, match="준비 중"):
        registry.update("meta_ads", status="connected")
    with pytest.raises(StateError, match="준비 중"):
        access.set_level("researcher", "google_ads", "read", USER)


def test_by_default_only_the_researcher_reads_the_browsers():
    rows = {(row["agent"], row["connector_id"]): row["level"] for row in access.table()}
    assert len(rows) == len(load_roster().agents) * len(registry.CATALOG)
    readers = {key for key, level in rows.items() if level != "none"}
    assert readers == {("researcher", browser) for browser in registry.BROWSERS}
    assert access.level("someone-the-user-added", "builtin_chromium") == "none"


def test_a_grant_and_a_revoke_are_stored_and_logged_and_write_is_refused(acme):
    granted = access.set_level("performance", "builtin_chromium", "read", USER)
    assert (granted["level"], [line["action"] for line in granted["events"]]) == ("read", ["access.changed"])
    assert access.set_level("performance", "builtin_chromium", "read", USER)["events"] == []  # 같은 값은 다시 남기지 않는다
    access.set_level("performance", "builtin_chromium", "none", USER)
    changed = [line for line in read_log() if line["action"] == "access.changed"]
    assert [(line["actor"], line["target"]["id"], line["detail"]["from"], line["detail"]["to"]) for line in changed] == [
        ("user", "performance:builtin_chromium", "none", "read"), ("user", "performance:builtin_chromium", "read", "none")]
    assert json.loads(layout.access_file().read_text())["grants"]["researcher"]["aside_browser"]["level"] == "read"

    with pytest.raises(StateError, match="쓰기 권한"):
        access.set_level("researcher", "builtin_chromium", "write", USER)
    with pytest.raises(StateError, match="사람만"):
        access.set_level("performance", "builtin_chromium", "read", Ctx(actor="agent", agent="haven-performance"))
    with pytest.raises(StateError, match="없는 에이전트"):
        access.set_level("ghost", "builtin_chromium", "read", USER)
    with pytest.raises(StateError, match="없는 연동"):
        access.set_level("performance", "netscape", "read", USER)


def test_a_revoke_applies_to_the_next_call_and_a_grant_only_to_sessions_started_after_it(acme):
    """AC11: 회수는 즉시, 부여는 다음 세션부터."""
    access.require_read("researcher", "builtin_chromium", session_started="2000-01-01T00:00:00.000+00:00", in_session=True)
    with pytest.raises(access.AccessDenied) as refused:
        access.require_read("performance", "builtin_chromium")
    assert refused.value.reason == "no_access"

    started_before = "2000-01-01T00:00:00.000+00:00"
    granted = access.set_level("performance", "builtin_chromium", "read", USER)
    with pytest.raises(access.AccessDenied) as refused:
        access.require_read("performance", "builtin_chromium", session_started=started_before, in_session=True)
    assert refused.value.reason == "not_yet"
    access.require_read("performance", "builtin_chromium", session_started="9999-01-01T00:00:00.000+00:00", in_session=True)
    assert granted["updated_at"] > started_before
    # 세션의 시작을 모르면 받은 권한이 그 뒤의 세션에서 쓰이는지 알 수 없다: 통하지 않는다.
    with pytest.raises(access.AccessDenied) as refused:
        access.require_read("performance", "builtin_chromium", in_session=True)
    assert refused.value.reason == "not_yet"
    access.require_read("researcher", "builtin_chromium", in_session=True)  # 한 번도 바뀌지 않은 기본 권한은 세션과 무관하다
    access.require_read("performance", "builtin_chromium")  # 세션이 아닌 호출(call 단계)은 지금의 권한표만 본다

    access.set_level("researcher", "builtin_chromium", "none", USER)
    with pytest.raises(access.AccessDenied):  # 같은 세션이어도 바로 막힌다
        access.require_read("researcher", "builtin_chromium", session_started=started_before, in_session=True)


def test_domain_lists_are_kept_per_connector_and_the_default_block_list_cannot_be_removed():
    saved = registry.set_domains("aside_browser", ["Example.com.", "한글.kr"], ["tracker.example.net"])
    assert saved["allow"] == ["example.com", "xn--bj0bj06e.kr"] and saved["block"] == ["tracker.example.net"]
    assert {"mail.google.com", "ads.google.com", "paypal.com"} <= set(saved["default_block"])
    assert registry.domains("builtin_chromium")["allow"] == []
    for bad in (["https://example.com/x"], ["*.example.com"], ["localhost"], [7], "example.com"):
        with pytest.raises(ValueError):
            registry.set_domains("aside_browser", bad, [])
    with pytest.raises(StateError):
        registry.set_domains("meta_ads", [], [])


def test_the_research_browser_is_chosen_per_project_and_only_browsers_can_be_chosen(acme):
    """부록 K: 로그인 세션을 쓰는 브라우저는 프로젝트에서 이름으로 골랐을 때만 쓴다. 전역 기본값은 없다."""
    assert "research_browser" not in projects.load("acme")["settings"]
    assert projects.update("acme", {"settings": {"research_browser": "aside_browser"}}, USER)["settings"] == {
        "research_browser": "aside_browser"}
    for bad in ("meta_ads", "chrome", 3):
        with pytest.raises(ValueError):
            projects.update("acme", {"settings": {"research_browser": bad}}, USER)
    assert projects.load("acme")["settings"]["research_browser"] == "aside_browser"
