"""팀원별 선택은 설치된 계정과 프로필을 벗어나지 않는다."""
import argparse
import json
import os

import pytest

from haven_marketing import cli, hermes_host, read_yaml
from haven_marketing.cli import model, provision
from haven_marketing.roster import load_roster


@pytest.fixture
def team(profiles, monkeypatch):
    provision.setup(profiles, load_roster(), provision.SetupOptions())
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    monkeypatch.setattr(hermes_host, "hermes_root", profiles.root)
    (profiles.root() / ".managed").write_text("haven\n")
    model.connect(profiles, load_roster(), base_url="https://example.org/v1", api_key="dummy-key",
                  model="first", check=False)
    monkeypatch.setattr(model, "key_models", lambda url, key: ["first", "second", "third"])
    calls = []
    monkeypatch.setattr(model, "probe", lambda *args: calls.append(args))
    return profiles, calls


def snapshot(profiles):
    root = profiles.root()
    return {p: p.read_bytes() for p in [root / "config.yaml", *root.glob("profiles/*/config.yaml")]}


def test_assign_cli_and_rest_only_edit_selected_defaults(team, api):
    profiles, calls = team
    before = snapshot(profiles)
    parser = argparse.ArgumentParser()
    cli.setup_parser(parser)
    cli.dispatch(parser.parse_args(["model", "--assign", '{"cmo":"second"}']))
    path = profiles.profile_dir("haven-cmo") / "config.yaml"
    assert {p for p in before if before[p] != p.read_bytes()} == {path}
    assert read_yaml(path)["model"] == {"provider": "custom", "base_url": "https://example.org/v1",
                                        "api_key": "dummy-key", "default": "second"}
    assert calls == [("https://example.org/v1", "second", "dummy-key")]
    saved = api.put("/team-models", {"assignments": {"content": "third", "performance": "third"}})
    assert saved["assignments"] == {"cmo": "second", "researcher": "first", "content": "third", "performance": "third"}
    assert saved["has_overrides"] and saved["selected"] is None
    assert saved == api.get("/team-models")
    assert "dummy-key" not in json.dumps(saved) and "example.org" not in json.dumps(saved)
    assert len(calls) == 2
    assert {a["id"]: a["model"] for a in api.get("/agents")["agents"]} == saved["assignments"]


@pytest.mark.parametrize("failure", ["probe", "write"])
def test_batch_failure_is_atomic_and_does_not_echo_provider_errors(team, api, monkeypatch, failure):
    profiles, calls = team
    original = snapshot(profiles)
    write = model.apply_writes
    writes = []

    def probe(url, name, key):
        calls.append(name)
        if failure == "probe" and len(calls) == 2:
            raise model.StateError("시험 호출 실패 HTTP 403")

    def save(path, changes):
        writes.append(path)
        write(path, changes)
        if len(writes) == 2:
            raise OSError("dummy-key")

    monkeypatch.setattr(model, "probe", probe)
    monkeypatch.setattr(model, "apply_writes", save)
    response = api.put("/team-models", {"assignments": {"cmo": "second", "content": "third"}}, status=409)
    assert "dummy-key" not in str(response)
    assert "403" in response["error"] if failure == "probe" else "저장" in response["error"]
    assert len(writes) == (0 if failure == "probe" else 2)
    assert original == snapshot(profiles)


def test_read_only_second_profile_does_not_report_failed_recovery(team, api, monkeypatch):
    profiles, _ = team
    original = snapshot(profiles)
    folder = profiles.profile_dir("haven-content")
    mode = folder.stat().st_mode
    folder.chmod(0o555)
    try:
        if os.access(folder, os.W_OK):  # root 등 권한 비트를 우회할 수 있는 테스트 환경
            from haven_marketing.state import atomic

            write = atomic.write_durable

            def deny(path, data):
                if path.parent == folder:
                    raise PermissionError
                write(path, data)

            monkeypatch.setattr(atomic, "write_durable", deny)
        response = api.put("/team-models", {"assignments": {"cmo": "second", "content": "third"}}, status=409)
    finally:
        folder.chmod(mode)
    assert snapshot(profiles) == original
    assert "저장" in response["error"] and "복구" not in response["error"]


def test_refuse_unlisted_offline_and_foreign_accounts(team, api):
    profiles, calls = team
    for body in ({}, {"assignments": {}}, {"assignments": {"cmo": 1}},
                 {"assignments": {"cmo": "second"}, "provider": "nous"}):
        api.put("/team-models", body, status=400)
    for assignment in ({"cmo": "absent"}, {"foreign": "first"}):
        api.put("/team-models", {"assignments": assignment}, status=409)
    path = profiles.profile_dir("haven-cmo") / "config.yaml"
    path.write_text(path.read_text().replace("dummy-key", "other"))
    api.put("/team-models", {"assignments": {"cmo": "second"}}, status=409)
    assert not calls


def test_bundles_use_exact_ids_and_only_the_grades_each_role_needs():
    from haven_marketing.team_models import recommend

    team = ["cmo", "researcher", "performance", "content"]
    high, light = "gpt-5.6-sol", "gpt-5.6-luna"
    both = [light, "future-sol", high]
    bundles = recommend("openai-codex", both, team)
    assert bundles["quality"]["assignments"] == dict.fromkeys(team, high)
    assert bundles["balanced"]["assignments"] == {
        "cmo": high, "researcher": high, "performance": light, "content": light}
    assert bundles["economy"]["assignments"] == dict.fromkeys(team, light)
    for provider, names in [("other", both), ("custom", both), ("openai", []),
                            ("openai-codex", [high, high]), ("openai-codex", ["new-sol", "new-luna"])]:
        assert all(x["reason"] and x["assignments"] is None for x in recommend(provider, names, team).values())
    assert recommend("openai", [high, "unknown"], team)["balanced"]["reason"]
    assert recommend("openai", [high, "unknown"], team)["quality"]["assignments"]
    assert recommend("openai", both, team + ["analyst"])["balanced"]["reason"]


def test_subscription_options_and_atomic_choice(team, api, monkeypatch):
    import sys
    from types import SimpleNamespace

    profiles, _ = team
    high, light = "gpt-6-sol", "gpt-6-luna"
    provider = "openai-codex"
    row = {"slug": provider, "models": [high, high, light, "anthropic/claude-test", "blocked", "sk-secret"],
           "unavailable_models": ["blocked"], "authenticated": True}
    inventory = SimpleNamespace(load_picker_context=lambda: None, build_model_options_payload=lambda _: {
        "providers": [{"slug": "nous", "models": ["another"]}, row]})
    monkeypatch.setitem(sys.modules, "hermes_cli.inventory", inventory)
    monkeypatch.setattr(hermes_host, "check_subscription", lambda *a, **kw: "call")
    model.subscribe(profiles, load_roster(), provider, high)
    assert api.get("/model-options", provider=provider) == {"models": [high, light]}
    api.get("/model-options", provider="anthropic", status=409)
    view = api.get("/team-models")
    assert view["models"] == [high, light] and view["selected"] == "quality" and not view["has_overrides"]
    payload = {"assignments": view["bundles"]["balanced"]["assignments"]}
    before = snapshot(profiles)
    monkeypatch.setattr(hermes_host, "check_subscription", lambda *a, **kw: "status")
    api.put("/team-models", payload, status=409)
    assert before == snapshot(profiles)
    monkeypatch.setattr(hermes_host, "check_subscription", lambda *a, **kw: "call")
    assert api.put("/team-models", payload)["selected"] == "balanced"
    assert api.put("/team-models", {"assignments": {"cmo": light}})["selected"] is None
    row["free_tier_pending"] = True
    assert not api.get("/team-models")["editable"]
    api.put("/team-models", payload, status=409)


def test_key_catalog_filters_secrets_and_rejects_redirects(monkeypatch):
    from io import BytesIO
    from urllib import request

    def open_request(self, req, timeout):
        assert req.full_url == "https://example.org/v1/models"
        assert req.get_header("Authorization") == "Bearer test-key"
        assert timeout == 10
        assert any(isinstance(handler, request.HTTPRedirectHandler)
                   and handler.redirect_request(None, None, None, None, None, None) is None
                   for handler in self.handlers)
        return BytesIO(json.dumps({"data": [{"id": name} for name in
                        ["first", "first", "test-key", "sk-forbidden", "abc test", "org/second", None]]}).encode())

    monkeypatch.setattr(request.OpenerDirector, "open", open_request)
    assert model.key_models("https://example.org/v1", "test-key") == ["first", "org/second"]


def test_legacy_default_solo_disabled_clone_and_account_change(team, api, monkeypatch):
    profiles, calls = team
    original = snapshot(profiles)
    before = api.get("/team-models")
    assert original == snapshot(profiles) and not calls
    assert before["provider"] == "custom" and not before["has_overrides"]
    assert all(row["reason"] for row in before["bundles"].values())
    api.put("/team-models", {"assignments": {"content": "second"}})
    clone = api.post("/agents/content/clone", {"id": "writer", "name": "작가"})
    assert clone["model"] == "second"
    api.post("/agents/content/disable")
    assert "content" not in api.get("/team-models")["assignments"]
    api.put("/team-models", {"assignments": {"content": "first"}}, status=409)
    api.put("/settings", {"team_mode": "solo"})
    solo = api.get("/team-models")
    assert solo["assignments"] == {"cmo": "first"} and solo["has_overrides"]
    api.put("/team-models", {"assignments": {"researcher": "third"}}, status=409)
    assert api.put("/team-models", {"assignments": {"cmo": "third"}})["assignments"] == {"cmo": "third"}
    model.connect(profiles, load_roster(), base_url="https://example.org/v1", api_key="other-key", model="second")
    assert {a["model"] for a in api.get("/agents")["agents"]} == {"second"}
    assert not api.get("/team-models")["has_overrides"]
    monkeypatch.setattr(hermes_host, "check_subscription", lambda *args: "call")
    model.subscribe(profiles, load_roster(), "nous", "new")
    assert {a["model"] for a in api.get("/agents")["agents"]} == {"new"}


def test_path_b_read_only_and_no_account(profiles, monkeypatch, api):
    provision.setup(profiles, load_roster(), provision.SetupOptions())
    monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)
    for managed in (False, True):
        if managed:
            (profiles.root() / ".managed").write_text("haven\n")
        before = snapshot(profiles)
        view = api.get("/team-models")
        assert not view["editable"] and ("계정" if managed else "이 설치") in view["reason"]
        assert len(view["assignments"]) == 4
        assert all(row == {"assignments": None, "reason": view["reason"]} for row in view["bundles"].values())
        api.put("/team-models", {"assignments": {"cmo": "next"}}, status=409)
        assert before == snapshot(profiles)


def test_minimax_team_choice_needs_a_live_reply(monkeypatch):
    import sys
    from types import SimpleNamespace

    calls = []

    def build(key, url, timeout, provider):
        assert (key, url, timeout, provider) == ("local", "https://example.org", 30, "minimax-oauth")

        def create(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(content=["ok"])

        return SimpleNamespace(messages=SimpleNamespace(create=create))

    monkeypatch.setitem(sys.modules, "agent.anthropic_adapter", SimpleNamespace(build_anthropic_client=build))
    monkeypatch.setitem(sys.modules, "hermes_cli.auth_minimax", SimpleNamespace(
        resolve_minimax_oauth_runtime_credentials=lambda: {"api_key": "local", "base_url": "https://example.org"}))
    assert hermes_host.check_subscription("minimax-oauth", "selected", require_call=True) == "call"
    assert calls == [{"model": "selected", "max_tokens": 64, "messages": [{"role": "user", "content": "ping"}]}]


def test_claude_only_with_a_key(team, api, monkeypatch):
    profiles, _ = team
    with pytest.raises(model.StateError):
        model.subscribe(profiles, load_roster(), "nous", "anthropic/claude-test")
    monkeypatch.setattr(model, "key_models", lambda *_: ["claude-test"])
    view = api.put("/team-models", {"assignments": {"cmo": "claude-test"}})
    assert view["assignments"]["cmo"] == "claude-test"
    assert all(row["reason"] for row in view["bundles"].values())


def test_no_check_cannot_be_combined_with_assignment(team, capsys):
    profiles, calls = team
    before = snapshot(profiles)
    parser = argparse.ArgumentParser()
    cli.setup_parser(parser)
    with pytest.raises(SystemExit):
        cli.dispatch(parser.parse_args(["model", "--assign", '{"cmo":"second"}', "--no-check"]))
    assert "--assign" in capsys.readouterr().err
    assert not calls and before == snapshot(profiles)
