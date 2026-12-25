"""Hermes 프로필과 칸반, 플러그인 등록을 위한 테스트 대역."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

from haven_marketing import hermes_host

# 고정 Hermes(v1.0.2)가 새 프로필의 SOUL.md 에 쓰는 글. 실제 Hermes 와 같은지는 scripts/e2e-agent-instructions.sh 가 본다.
DEFAULT_SOUL = (Path(__file__).parent / "fixtures" / "hermes-default-soul.md").read_bytes()
_LEGACY_SECTION = re.compile(r"\n*## Messaging other agents[ \t]*\n.*?(?=\n## |\Z)", re.DOTALL)


def hermes_reads(soul: Path) -> str:
    """고정 Hermes 가 SOUL.md 를 시스템 글에 싣는 규칙(agent.prompt_builder.load_soul_md, bots.roster_probe)."""
    text = soul.read_text(encoding="utf-8-sig").strip()
    return _LEGACY_SECTION.sub("\n", text).strip() if "## Messaging other agents" in text else text


class HermesStub:
    """테스트가 바꿀 수 있는 가짜 Hermes 상태."""

    def __init__(self) -> None:
        self.version = hermes_host.HermesVersion(version="1.0.2", commit="750c82d8")
        self.profile = "default"
        self.worker_task: str | None = None
        self.chromium_endpoint: str | None = None  # 내장 Chromium 의 CDP 끝점. None 이면 띄우지 못한다
        self.chromium_launches: list[tuple[str, tuple]] = []
        self.chromium_stops: list[str] = []


class FakeProfiles:
    """Hermes 프로필 저장소 흉내: 폴더와 config.yaml 을 만든다."""

    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)
        self.created: list[str] = []
        self.deleted: list[str] = []
        self.unguarded: dict[str, str] = {}  # 프로필 → 차단 훅이 실렸는지 확인하지 못한 사유
        self.settled = True  # Hermes 의 기본 플러그인 설치가 끝났는가
        self.reloaded: list[str] = []  # 훅 확인(게이트웨이의 플러그인 재적재)을 받은 프로필

    def plugins_settled(self) -> bool:
        return self.settled

    def guard_reason(self, name: str) -> str | None:
        self.reloaded.append(name)
        return self.unguarded.get(name)

    def root(self) -> Path:
        return self._root

    def profile_dir(self, name: str) -> Path:
        return self._root / "profiles" / name

    def profile_exists(self, name: str) -> bool:
        return self.profile_dir(name).is_dir()

    def create_profile(self, name: str, description: str) -> None:
        self.profile_dir(name).mkdir(parents=True)
        config = "model:\n  default: some-model\nplugins:\n  enabled:\n    - google\n"
        (self.profile_dir(name) / "config.yaml").write_text(config, encoding="utf-8")
        (self.profile_dir(name) / "SOUL.md").write_bytes(DEFAULT_SOUL)
        self.created.append(name)

    def delete_profile(self, name: str) -> None:
        import shutil

        shutil.rmtree(self.profile_dir(name))
        # Hermes의 프로필 삭제는 같은 이름의 ~/.local/bin 래퍼도 지운다.
        wrapper = Path.home() / ".local" / "bin" / name
        wrapper.unlink(missing_ok=True)
        self.deleted.append(name)


class FakeBoard:
    """Hermes 칸반 흉내(부록 C.1). 카드의 상태와, 누가 무엇을 불렀는지를 적어 둔다."""

    def __init__(self) -> None:
        self.cards: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.worker_task: str | None = None  # 지금 도구를 부르는 작업자가 맡은 카드

    def create_card(self, *, title: str, body: str, assignee: str, idempotency_key: str) -> str:
        task_id = f"t_{len(self.cards) + 1:04d}"
        self.cards[task_id] = {"status": "ready", "block_kind": None, "title": title, "body": body, "assignee": assignee,
                               "key": idempotency_key, "blocks": 0}
        self.calls.append(("create", task_id, assignee))
        return task_id

    def card_status(self, task_id: str) -> dict | None:
        card = self.cards.get(task_id)
        return None if card is None else {"status": card["status"], "block_kind": card["block_kind"], "by_haven": card["key"].startswith("run_"),
                                          "assignee": card.get("assignee"),
                                          "heartbeat_at": card.get("heartbeat_at"), "claimed_at": card.get("claimed_at")}

    def reclaim_card(self, task_id: str, reason: str) -> bool:
        """정체 재시도: 작업자를 끝내고 카드를 다시 ready 로 돌린다."""
        card = self.cards[task_id]
        self.calls.append(("reclaim", task_id))
        if card["status"] != "running":
            return False
        card["status"] = "ready"
        self.worker_task = None
        return True

    def release_card(self, task_id: str) -> bool:
        card = self.cards[task_id]
        self.calls.append(("release", task_id))
        if card["status"] not in ("blocked", "triage"):
            return False
        card.update(status="ready", block_kind=None)
        return True

    def close_card(self, task_id: str, summary: str) -> bool:
        self.calls.append(("close", task_id, summary))
        self.cards[task_id].update(status="done", block_kind=None)
        return True

    def block_own_card(self, reason: str) -> None:
        card = self.cards[self.worker_task]
        card["blocks"] += 1
        # 같은 카드가 같은 사유로 두 번째 막히면 Hermes는 triage 로 보낸다.
        card.update(status="blocked" if card["blocks"] == 1 else "triage", block_kind="needs_input")
        self.calls.append(("block", self.worker_task, reason))

    def complete_own_card(self, summary: str) -> None:
        self.cards[self.worker_task].update(status="done", block_kind=None)
        self.calls.append(("complete", self.worker_task, summary))

    def claim(self, task_id: str) -> None:
        """디스패처가 ready 카드에 작업자를 띄운 것."""
        assert self.cards[task_id]["status"] == "ready", self.cards[task_id]
        self.cards[task_id]["status"] = "running"
        self.worker_task = task_id


class FakeToolContext:
    def __init__(self) -> None:
        self.tools: dict[str, dict] = {}

    def register_tool(self, **kwargs) -> None:
        self.tools[kwargs["name"]] = kwargs

    def dispatch_tool(self, name, args, **_):
        raise AssertionError("이 테스트는 가짜 보드를 쓴다")


class FakeContext:
    def __init__(self) -> None:
        self.hooks: dict[str, list] = {}
        self.sections: dict = {}

    def register_hook(self, name, hook) -> None:
        self.hooks.setdefault(name, []).append(hook)

    def register_tool(self, **_) -> None: ...
    def register_cli_command(self, **_) -> None: ...
    def register_system_prompt_section(self, section_id, content, **_) -> None:
        self.sections[section_id] = content

    def dispatch_tool(self, name, args, **_):
        raise AssertionError


def registered_guard(board, monkeypatch):
    spec = importlib.util.spec_from_file_location("haven_plugin_entry", Path(hermes_host.__file__).parent.parent / "__init__.py")
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    ctx = FakeContext()
    entry.register(ctx)
    (guard,) = ctx.hooks["pre_tool_call"]
    return guard
