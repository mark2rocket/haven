"""연결 도우미(PRD §4.4): 연결·시험·끊기. 목록을 읽는 것은 아무것도 실행하지 않고, 사용자가 누를 때만 붙어 본다."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
import sys

import pytest
from conftest import read_log

from haven_marketing import hermes_host
from haven_marketing.connectors import probe, registry
from haven_marketing.state.workspace import Ctx, StateError

USER = Ctx(actor="user")
OK = "print('HAVEN_RESEARCH_CAPTURE {\"ok\": true}')"


def cli(tmp_path, name: str, body: str) -> list[str]:
    path = tmp_path / name
    path.write_text(f"#!{sys.executable}\nimport sys\nopen({str(tmp_path / (name + '.ran'))!r}, 'w').write(' '.join(sys.argv[1:2]))\n{body}\n",
                    encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return [str(path)]


def audit() -> list[tuple]:
    return [(line["action"], line["target"]["id"], line["detail"]["status"], line["detail"]["via"], line["actor"])
            for line in read_log() if line["action"].startswith("connector.")]


def test_listing_connectors_never_looks_for_or_runs_a_browser(tmp_path, monkeypatch, hermes):
    """목록은 저장된 상태만 읽는다. (실제 CLI 를 찾거나 실행하면 conftest 의 가드가 이 테스트를 실패시킨다.)"""
    monkeypatch.setenv("PATH", "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin:" + str(tmp_path))
    assert [item["status"] for item in registry.list_all()] == ["disconnected", "disconnected", "needs_setup", "disconnected", "disconnected"]
    assert hermes.chromium_launches == []


def test_connecting_aside_with_its_cli_tests_it_and_logs_the_connection(tmp_path, hermes, acme):
    command = cli(tmp_path, "aside", OK)
    connected = probe.connect("aside_browser", USER, command=command)
    assert (connected["status"], connected["command"], connected["hint"], connected["last_error"]) == ("connected", command, None, None)
    assert connected["last_checked_at"] and (tmp_path / "aside.ran").read_text() == "repl"
    assert audit() == [("connector.connected", "aside_browser", "connected", "connect", "user")]
    assert probe.test("aside_browser", USER)["events"] == []  # 그대로 연결돼 있으면 줄을 더 남기지 않는다


def test_a_cli_that_is_missing_needs_setup_and_one_that_does_not_answer_is_an_error(tmp_path, monkeypatch, hermes, acme):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    missing = probe.connect("aside_browser", USER)
    assert (missing["status"], "찾을 수 없다" in missing["last_error"], "설치" in missing["hint"]) == ("needs_setup", True, True)

    silent = probe.connect("ego_browser", USER, command=cli(tmp_path, "ego-browser", "sys.exit(2)"))
    assert silent["status"] == "error" and silent["hint"] and (tmp_path / "ego-browser.ran").read_text() == "nodejs"
    assert audit() == []  # 연결된 적이 없으니 끊겼다는 줄도 없다


def test_ui_status_responses(api, hermes, home, acme, tmp_path):
    from test_board_lanes import _fixed

    healthy = api.get("/health")
    hermes.version = hermes_host.HermesVersion(version="1.0.1", commit=None)
    command = cli(tmp_path, "ego-browser", "sys.exit(2)")
    probe.connect("ego_browser", USER, command=command)
    states = _fixed({"healthy": healthy, "problem": api.get("/health"), "connectors": api.get("/connectors")},
                    {str(tmp_path): "~", str(home): "~"})
    fixture = Path(__file__).resolve().parents[2] / "ui/test/status-states.json"
    if os.getenv("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(states, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == states


def test_ego_can_be_connected_through_a_local_cdp_endpoint(fake_cdp, hermes, acme):
    fake = fake_cdp({})
    connected = probe.connect("ego_browser", USER, endpoint=fake.endpoint)
    assert (connected["status"], connected["endpoint"]) == ("connected", fake.endpoint)
    assert fake.methods() == ["Target.createTarget", "Target.closeTarget"]  # 빈 탭을 열었다 닫는다

    fake.__exit__()
    lost = probe.test("ego_browser", USER)
    assert lost["status"] == "error" and [row[:4] for row in audit()] == [
        ("connector.connected", "ego_browser", "connected", "connect"), ("connector.disconnected", "ego_browser", "error", "test")]

    for bad in ("ws://example.com:9222/x", "http://127.0.0.1:9222", 7):
        with pytest.raises(ValueError):
            probe.connect("ego_browser", USER, endpoint=bad)
    with pytest.raises(ValueError):
        probe.connect("aside_browser", USER, endpoint=fake.endpoint)


def test_the_builtin_browser_needs_setup_until_chromium_is_there(fake_cdp, hermes, acme):
    absent = probe.test("builtin_chromium", USER)
    assert (absent["status"], "내려받" in absent["hint"]) == ("needs_setup", True)

    fake = fake_cdp({})
    hermes.chromium_endpoint = fake.endpoint
    assert probe.connect("builtin_chromium", USER)["status"] == "connected"
    assert hermes.chromium_stops == ["haven-connector-test", "haven-connector-test"], "시험한 브라우저는 닫는다"
    with pytest.raises(ValueError):
        probe.connect("builtin_chromium", USER, command=["/bin/echo"])


def test_disconnecting_is_logged_and_the_builtin_and_planned_connectors_cannot_be_touched(tmp_path, hermes, acme):
    probe.connect("aside_browser", USER, command=cli(tmp_path, "aside", OK))
    gone = probe.disconnect("aside_browser", USER)
    assert gone["status"] == "disconnected" and [row[:4] for row in audit()][-1] == (
        "connector.disconnected", "aside_browser", "disconnected", "disconnect")
    assert probe.disconnect("aside_browser", USER)["events"] == []
    for connector_id, action in (("builtin_chromium", probe.disconnect), ("meta_ads", probe.disconnect), ("google_ads", probe.connect),
                                 ("meta_ads", probe.test)):
        with pytest.raises(StateError):
            action(connector_id, USER)
    with pytest.raises(StateError, match="사람만"):
        probe.connect("aside_browser", Ctx(actor="agent", agent="haven-researcher"))
    with pytest.raises(StateError, match="없는 연동"):
        probe.test("netscape", USER)


def test_switching_transport_probes_the_new_one_and_drops_the_old_one(hermes, fake_cdp, tmp_path, acme):
    fake = fake_cdp({})
    probe.connect("ego_browser", USER, endpoint=fake.endpoint)
    probe.disconnect("ego_browser", USER)
    command = cli(tmp_path, "ego-browser", OK)
    saved = probe.connect("ego_browser", USER, command=command)
    assert saved["endpoint"] is None and (tmp_path / "ego-browser.ran").read_text() == "nodejs"
    switched = probe.connect("ego_browser", USER, endpoint=fake.endpoint)
    assert switched["command"] is None and switched["endpoint"] == fake.endpoint


def test_a_failed_replacement_preserves_the_working_connection(api, tmp_path, acme):
    path = "/connectors/aside_browser/connect"
    first = cli(tmp_path, "first", OK)
    api.post(path, {"command": first})
    before = registry.get("aside_browser")
    broken = cli(tmp_path, "broken", "sys.exit(2)")
    api.post(path, {"command": broken, "endpoint": "ws://localhost:4321/"}, status=400)
    assert registry.get("aside_browser") == before
    assert api.post(path, {"command": broken})["status"] == "error"
    assert registry.get("aside_browser") == before
