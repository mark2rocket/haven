"""전용 설치의 구독·키 수명. 실제 로그인 대신 Hermes 경계에서 확인한다."""
import json
import os
import shutil

import pytest

from haven_marketing import hermes_host, read_yaml
from haven_marketing.cli import install_record, model, provision
from haven_marketing.roster import load_roster
from haven_marketing.state.workspace import StateError


@pytest.fixture
def installation(profiles, monkeypatch):
    roster = load_roster()
    provision.setup(profiles, roster, provision.SetupOptions())
    root = profiles.root()
    (root / ".managed").write_text("haven\n")
    cleared = []
    monkeypatch.setattr(hermes_host, "disconnect_provider", lambda home, provider: cleared.append((home, provider)))
    monkeypatch.setattr(hermes_host, "check_subscription", lambda provider, name: "call")
    return profiles, roster, cleared


def _key(profiles, roster):
    model.connect(profiles, roster, base_url="https://example.org/v1", api_key="dummy-key", model="local", check=False)


@pytest.mark.parametrize("provider", ["openai-codex", "nous", "xai-oauth", "minimax-oauth"])
def test_switch_both_ways_and_disconnect(installation, provider):
    profiles, roster, cleared = installation
    assert model.status(profiles)["method"] == "none"
    _key(profiles, roster)
    assert model.status(profiles)["method"] == "key"
    root = profiles.root()
    homes = [root, *(profiles.profile_dir(name) for name in roster.profile_names())]
    assert len(homes) == 5
    for home in homes:
        backup = home / "backups/config/config.yaml.good.test"
        backup.parent.mkdir(parents=True)
        backup.write_bytes((home / "config.yaml").read_bytes())
    model.begin(profiles, provider)
    written, verified = model.subscribe(profiles, roster, provider, "org/new")
    assert len(written) == 5 and verified == "call"
    assert model.status(profiles)["method"] == "subscription" and not model.status(profiles)["has_key"]
    for home in homes:
        assert read_yaml(home / "config.yaml")["model"] == {"default": "org/new", "provider": provider}
        assert "dummy-key" not in (home / "backups/config/config.yaml.good.test").read_text()
    _key(profiles, roster)
    assert cleared == [(root, provider)]
    for home in homes:
        assert read_yaml(home / "config.yaml")["model"]["provider"] == "custom"
    model.disconnect(profiles)
    for home in homes:
        assert not read_yaml(home / "config.yaml").get("model")
    assert model.status(profiles)["method"] == "none"


@pytest.mark.parametrize("action", ["subscribe", "replace_key", "disconnect", "uninstall"])
def test_backup_taken_just_before_config_replacement(installation, monkeypatch, action):
    profiles, roster, _ = installation
    _key(profiles, roster)
    root = profiles.root()
    homes = {root, *(profiles.profile_dir(name) for name in roster.profile_names())}
    copied = set()
    replace = os.replace

    def replace_during_read(src, dst):
        # Hermes는 설정을 읽기만 해도 교체 직전 원본을 good 사본으로 복사할 수 있다.
        if dst.name == "config.yaml" and dst.parent in homes and b"dummy-key" in dst.read_bytes():
            folder = dst.parent / "backups/config"
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, folder / "config.yaml.good.20261218-120000")
            copied.add(dst.parent)
        replace(src, dst)

    monkeypatch.setattr(os, "replace", replace_during_read)
    if action == "subscribe":
        model.begin(profiles, "minimax-oauth")
        model.subscribe(profiles, roster, "minimax-oauth", "local-test")
    elif action == "replace_key":
        model.connect(profiles, roster, base_url="https://example.org/v1", api_key="replacement", model="local", check=False)
    elif action == "disconnect":
        model.disconnect(profiles)
    else:
        provision.uninstall(profiles)
    assert copied == homes
    assert all(b"dummy-key" not in path.read_bytes() for path in root.rglob("config.yaml*") if path.is_file())


def test_uninstall_handles_approval_before_choice_and_preserves_unrelated_data(installation):
    profiles, roster, cleared = installation
    root = profiles.root()
    _key(profiles, roster)
    model.begin(profiles, "nous")
    backup = root / "backups/config/config.yaml.good.test"
    backup.parent.mkdir(parents=True)
    backup.write_bytes((root / "config.yaml").read_bytes())
    assert "dummy-key" not in json.dumps(install_record.load_state())
    provision.uninstall(profiles)
    assert cleared == [(root, "nous")]
    assert read_yaml(backup)["kanban"]["failure_limit"] == 2
    assert all(b"dummy-key" not in path.read_bytes() for path in root.rglob("config.yaml*") if path.is_file())


def test_managed_guard_and_failed_calls_leave_existing_connection(installation, monkeypatch):
    profiles, roster, cleared = installation
    _key(profiles, roster)
    root = profiles.root()
    original = (root / "config.yaml").read_bytes()
    for bad in ["anthropic", "claude-code", "other"]:
        with pytest.raises(StateError):
            model.subscribe(profiles, roster, bad, "model")

    with pytest.raises(StateError, match="모델 이름") as bad_model:
        model.subscribe(profiles, roster, "nous", "sk-misplaced")
    assert "sk-misplaced" not in str(bad_model.value)

    def failed(*_):
        raise ValueError("private@example.org")

    monkeypatch.setattr(hermes_host, "check_subscription", failed)
    with pytest.raises(StateError) as failure:
        model.subscribe(profiles, roster, "nous", "model")
    assert "private" not in str(failure.value)
    (root / ".managed").write_text("someone")
    for action in [lambda: model.subscribe(profiles, roster, "nous", "model"),
                   lambda: model.begin(profiles, "nous"), lambda: model.cancel_login(profiles, "nous"),
                   lambda: model.disconnect(profiles)]:
        with pytest.raises(StateError, match="전용 설치"):
            action()
    assert not cleared and original == (root / "config.yaml").read_bytes()


def test_one_call_on_selected_subscription_without_other_context(monkeypatch):
    import sys
    from types import SimpleNamespace

    sent = []

    def create(**kwargs):
        sent.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="pong"))])

    def resolve(provider, name):
        assert (provider, name) == ("openai-codex", "selected")
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), name

    monkeypatch.setitem(sys.modules, "agent.auxiliary_client", SimpleNamespace(resolve_provider_client=resolve))
    assert hermes_host.check_subscription("openai-codex", "selected") == "call"
    assert sent == [{"model": "selected", "messages": [{"role": "user", "content": "ping"}], "timeout": 30}]


def test_foreign_profile_blocks_the_whole_change(installation):
    profiles, roster, cleared = installation
    _key(profiles, roster)
    path = profiles.profile_dir("haven-cmo")
    path.rename(path.with_name("previous"))
    path.mkdir()
    with pytest.raises(StateError, match="프로필"):
        model.subscribe(profiles, roster, "nous", "new")
    assert not (path / "config.yaml").exists()
    assert not cleared and model.status(profiles)["method"] == "key"


def test_nous_logout_clears_shared_login_even_after_dashboard_delete(home, monkeypatch):
    import sys
    from types import SimpleNamespace

    root = home / ".haven/runtime"
    shared = root / "shared/nous_auth.json"
    shared.parent.mkdir(parents=True)
    shared.write_text("dummy")
    cleared = []
    monkeypatch.setitem(sys.modules, "hermes_constants", SimpleNamespace(get_hermes_home=lambda: root))
    monkeypatch.setitem(sys.modules, "hermes_cli.auth", SimpleNamespace(clear_provider_auth=lambda p: cleared.append(p)))
    monkeypatch.setitem(sys.modules, "hermes_cli.auth_nous", SimpleNamespace(
        _nous_shared_store_path=lambda: shared, _clear_shared_nous_state=lambda reason: shared.unlink()))
    hermes_host.disconnect_provider(root, "openai-codex")
    assert shared.exists()
    hermes_host.disconnect_provider(root, "nous")
    assert not shared.exists() and cleared == ["openai-codex", "nous"]


def test_nous_logout_refuses_external_shared_directory_or_failed_removal(home, monkeypatch):
    import sys
    from types import SimpleNamespace

    root = home / ".haven/runtime"
    external = home / "elsewhere/nous_auth.json"
    external.parent.mkdir()
    external.write_text("untouched")
    monkeypatch.setitem(sys.modules, "hermes_constants", SimpleNamespace(get_hermes_home=lambda: root))
    monkeypatch.setitem(sys.modules, "hermes_cli.auth", SimpleNamespace(clear_provider_auth=lambda _: False))
    store = SimpleNamespace(_nous_shared_store_path=lambda: external, _clear_shared_nous_state=lambda reason: external.unlink())
    monkeypatch.setitem(sys.modules, "hermes_cli.auth_nous", store)
    with pytest.raises(RuntimeError):
        hermes_host.disconnect_provider(root, "nous")
    assert external.read_text() == "untouched"
    shared = root / "shared/nous_auth.json"
    shared.parent.mkdir(parents=True)
    shared.write_text("dummy")
    store._nous_shared_store_path = lambda: shared
    store._clear_shared_nous_state = lambda reason: None
    with pytest.raises(RuntimeError):
        hermes_host.disconnect_provider(root, "nous")


def test_cancel_only_removes_the_pending_provider(installation):
    profiles, roster, cleared = installation
    _key(profiles, roster)
    model.begin(profiles, "nous")
    model.begin(profiles, "xai-oauth")
    model.cancel_login(profiles, "nous")
    model.cancel_login(profiles, "nous")
    model.cancel_login(profiles, "openai-codex")
    assert cleared == [(profiles.root(), "nous")]
    assert install_record.load_state()["model_logins"] == ["xai-oauth"]
    assert model.status(profiles)["method"] == "key"


def test_invalid_address_never_echoes_input(installation):
    profiles, roster, _ = installation
    with pytest.raises(StateError) as error:
        model.connect(profiles, roster, base_url="https://[sensitive-value]", model="local", api_key="dummy", check=False)
    assert "sensitive-value" not in str(error.value)
