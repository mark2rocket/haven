"""대시보드 API: GET /health 와 WS /events 골격."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from haven_marketing import hermes_host
from haven_marketing.runner import poc
from test_runner_poc import FakeBoard

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard"


@pytest.fixture
def api(hermes, monkeypatch):
    spec = importlib.util.spec_from_file_location("haven_dashboard_api_under_test", DASHBOARD / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "EVENT_POLL_SECONDS", 0.05)
    app = FastAPI()
    app.include_router(module.router, prefix="/api/plugins/haven-marketing")  # Hermes가 올리는 자리
    return TestClient(app)


def test_health_reports_plugin_and_hermes_versions(api, home):
    body = api.get("/api/plugins/haven-marketing/health").json()
    assert body == {
        "ok": True,
        "plugin": "haven-marketing",
        "version": "0.1.0",
        "hermes": {"version": "1.0.2", "commit": "750c82d8", "minimum": "1.0.2"},
        "haven_home": str(home / ".haven"),
        "problems": [],
    }


def test_health_says_why_an_old_hermes_is_not_ok(api, hermes):
    hermes.version = hermes_host.HermesVersion(version="1.0.1", commit=None)
    body = api.get("/api/plugins/haven-marketing/health").json()
    assert body["ok"] is False
    assert body["problems"] == ["Hermes 1.0.1 은 지원하지 않는다. 1.0.2 이상이 필요하다."]


def test_events_are_refused_without_hermes_authorising_the_socket(api):
    """Hermes의 인증 함수를 가져올 수 없으면(=확인할 수 없으면) 닫는다."""
    with pytest.raises(WebSocketDisconnect) as closed:
        with api.websocket_connect("/api/plugins/haven-marketing/events"):
            pass
    assert closed.value.code == 1008


def test_events_stream_run_changes_in_the_contract_envelope(api, monkeypatch):
    monkeypatch.setattr(hermes_host, "ws_authorized", lambda _ws: True)
    with api.websocket_connect("/api/plugins/haven-marketing/events") as socket:
        run = poc.start_run("poc.two_step", {}, "demo", "haven-producer", FakeBoard())
        event = json.loads(socket.receive_text())
    assert set(event) == {"type", "project_id", "ts", "payload"}
    assert event["type"] == "run.updated"
    assert event["project_id"] == "demo"
    assert event["payload"] == {"run_id": run["id"], "status": "queued", "current_step": "draft"}


def test_the_dashboard_manifest_points_at_files_that_exist():
    manifest = json.loads((DASHBOARD / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "haven-marketing"
    assert (DASHBOARD / manifest["entry"]).is_file()
    assert (DASHBOARD / manifest["api"]).is_file()
    for page_file in ("haven.html", "haven.js", "haven.css", "haven-app.js"):
        assert (DASHBOARD / "dist" / page_file).is_file()
