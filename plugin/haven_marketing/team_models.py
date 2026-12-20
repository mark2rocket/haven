"""프로필 모델 읽기와 일괄 변경. 연결 자체는 cli.model이 관리한다."""
from __future__ import annotations

import json

from . import agents, hermes_host, plugin_dir, settings
from .cli import model
from .cli.install_record import ConfigWrites
from .cli.provision import Profiles
from .roster import Roster, load_roster
from .state import layout, lock
from .state.workspace import StateError


def _targets(roster: Roster) -> dict[str, str]:
    solo = settings.load_global()["team_mode"] == "solo"
    return {a.id: a.profile for a in roster.agents
            if (not solo or a.id == "cmo") and not agents.held(a)}


def _connection(profiles: Profiles) -> dict:
    path = profiles.root() / "config.yaml"
    if path.is_symlink() or not path.is_file():
        raise StateError("계정 설정 파일을 확인할 수 없습니다.")
    account = model.read_model(path)
    if not account.get("default") or not (account.get("provider") in model.SUBSCRIPTIONS or (
            account.get("provider") == "custom" and account.get("base_url") and account.get("api_key"))):
        raise StateError("먼저 AI 계정을 연결하세요.")
    return account


def _probe(account: dict, name: str) -> None:
    provider = account["provider"]
    if provider == "custom":
        model.probe(account["base_url"], name, account["api_key"])
        return
    try:
        if hermes_host.check_subscription(provider, name, require_call=True) == "call":
            return
    except Exception:
        pass
    raise StateError("구독 시험 호출에 실패했습니다. 로그인 상태와 모델을 확인하세요.")


def assign(profiles: Profiles, assignments: object) -> dict:
    if not isinstance(assignments, dict) or not assignments or not all(map(model.valid_name, assignments.values())):
        raise ValueError("에이전트와 모델 이름을 확인하세요.")
    with lock.locked(layout.config_dir()):
        state = model.installation(profiles)
        account = _connection(profiles)
        targets = _targets(load_roster())
        changes = {}
        for agent, name in assignments.items():
            if agent not in targets:
                raise StateError("현재 모드에서 켜진 에이전트만 바꿀 수 있습니다.")
            home = model.owned_home(profiles, state, targets[agent])
            path = home / "config.yaml"
            if path.is_symlink() or not path.is_file():
                raise StateError("에이전트 설정 파일을 확인할 수 없습니다.")
            current = model.read_model(path)
            if any(current.get(field) != account.get(field) for field in ("provider", "base_url", "api_key")):
                raise StateError("에이전트의 연결 계정이 다릅니다. 기본 모델을 다시 적용하세요.")
            changes[home] = ConfigWrites(sets={"model.default": name})
        available = _models(account)
        if not set(assignments.values()).issubset(available):
            raise StateError("연결한 계정의 모델 목록을 다시 확인하세요.")
        for name in dict.fromkeys(assignments.values()):
            _probe(account, name)
        try:
            model.write_configs(changes)
        except StateError:
            raise
        except Exception:
            raise StateError("에이전트 모델을 저장하지 못했습니다.") from None
        return _view(profiles, account, available, None)


def subscription_models(profiles: Profiles, provider: str) -> list[str]:
    state = model.installation(profiles)
    if provider not in model.SUBSCRIPTIONS or provider not in state.get("model_logins", []):
        raise StateError("연결한 구독을 확인하세요.")
    return _models({"provider": provider})


def _models(account: dict) -> list[str]:
    if account["provider"] == "custom":
        return model.key_models(account["base_url"], account["api_key"])
    try:
        names = hermes_host.subscription_models(account["provider"])
        return list(dict.fromkeys(n for n in names if model.valid_name(n, subscription=True)))
    except Exception:
        return []


def read(profiles: Profiles) -> dict:
    try:
        model.installation(profiles)
    except StateError:
        return _view(profiles, {}, [], "이 설치에서는 바꿀 수 없습니다.")
    try:
        account = _connection(profiles)
    except StateError as error:
        return _view(profiles, {}, [], str(error))
    available = _models(account)
    return _view(profiles, account, available, None if available else "연결한 계정의 모델 목록을 확인할 수 없습니다.")


def _view(profiles: Profiles, account: dict, available: list[str], reason: str | None) -> dict:
    roster = load_roster()
    current = {a.id: hermes_host.profile_model(profiles.profile_dir(a.profile)) for a in roster.agents}
    assignments = {agent: current[agent] for agent in _targets(roster)}
    default = account.get("default")
    provider = account.get("provider")
    method = "none" if not provider else "subscription"
    if provider == "custom":
        method = "key"
        file = plugin_dir() / "key-presets.json"
        if not file.is_file():
            file = plugin_dir().parent / "desktop/src/key-presets.json"
        presets = json.loads(file.read_text(encoding="utf-8"))
        provider = next((row["id"] for row in presets if row["baseUrl"] == account["base_url"]), "custom")
    if not assignments and not reason:
        reason = "선택할 수 있는 에이전트가 없습니다."
    bundles = recommend(provider, available, list(assignments), unavailable_reason=reason)
    selected = next((key for key, row in bundles.items() if row["assignments"] == assignments), None)
    return {"method": method, "provider": provider, "default_model": default, "editable": reason is None,
            "reason": reason, "models": available, "assignments": assignments, "bundles": bundles,
            "selected": selected, "has_overrides": bool(default and any(v and v != default for v in current.values()))}


# 고정 Hermes 1.0.2 hermes_cli/model_switch.py:682~686의 등급 설명과
# agent/usage_pricing.py:309의 Sol·Luna 후속 관계, hermes_cli/codex_models.py
# DEFAULT_CODEX_MODELS 및 agent/model_metadata.py의 모델 ID.
# 정확히 일치하는 이름만 쓴다. 가격·계정 등급·목록 순서로 모델을 분류하지 않는다.
_OPENAI = (("gpt-6.2-astra", "gpt-6-astra", "gpt-6-sol", "gpt-5.6-sol"), ("gpt-6-luna", "gpt-5.6-luna"))
_TIERS = {"openai-codex": _OPENAI, "openai": _OPENAI}


def recommend(provider: str | None, models: list[str], members: list[str], *,
              unavailable_reason: str | None = None) -> dict:
    """실제 후보와 켜진 팀원만으로 세 묶음을 계산한다."""
    available = set(models)
    high, light = (next((m for m in tier if m in available), None)
                   for tier in _TIERS.get(provider, ((), ())))
    reason = None
    if provider not in _TIERS:
        reason = "이 연결에서는 에이전트별로 모델을 직접 골라 주세요."
    elif len(available) < 2:
        reason = "묶음을 만들려면 선택할 수 있는 모델이 두 개 이상 필요합니다."
    elif not members:
        reason = "선택할 수 있는 에이전트가 없습니다."

    def bundle(values: dict, problem: str | None = None) -> dict:
        why = unavailable_reason or reason or problem
        if not why and None in values.values():
            why = "목록에서 필요한 등급의 모델을 확인할 수 없습니다."
        return {"assignments": None if why else values, "reason": why}

    roles = {"cmo": high, "researcher": high, "performance": light, "content": light}
    unknown = set(members) - roles.keys()
    return {
        "quality": bundle(dict.fromkeys(members, high)),
        "balanced": bundle({a: roles.get(a) for a in members},
                           "역할을 확인할 수 없는 에이전트가 있습니다." if unknown else None),
        "economy": bundle(dict.fromkeys(members, light)),
    }
