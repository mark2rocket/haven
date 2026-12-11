"""단위 테스트 공통 준비. Hermes 없이 돈다: Hermes에 닿는 함수는 가짜로 바꾼다."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from haven_marketing import hermes_host  # noqa: E402

# 고정 Hermes(v1.0.2)의 도구셋과 도구 이름(`tools.toolsets` 에서 뽑았다).
TOOLSET_TOOLS = {
    "terminal": ["terminal", "process_manage"],
    "code_execution": ["execute_code"],
    "file": ["read_file", "write_file", "patch", "search_files"],
    "delegation": ["delegate_task"],
    "cronjob": ["cronjob_manage"],
    "memory": ["memory"],
    "project": ["desktop_project"],
    "catalog": ["manage_catalog"],
    "browser": ["browser_cdp", "browser_dialog", "browser_exec", "browser_vault"],
    "connections": ["manage_connections"],
    "web": ["web_extract", "web_search"],
    "search": ["web_search"],
    "vision": ["vision_analyze"],
    "tts": ["text_to_speech"],
    "image_gen": ["image_generate"],
    "computer_use": ["computer_use"],
    "video": ["video_analyze"],
    "video_gen": ["video_generate", "xai_video_edit", "xai_video_extend"],
    "x_search": ["x_search"],
    "desktop_ui": ["read_terminal", "close_terminal", "desktop_preview", "read_window_below", "focus_pane", "set_theme"],
    "clarify": ["clarify"],
    "todo": ["todo_list"],
    "session_search": ["session_search"],
    "skills": ["skill_manage", "skill_view", "skills_list"],
    "kanban": ["kanban_attach", "kanban_attach_url", "kanban_attachments", "kanban_block", "kanban_comment", "kanban_complete",
               "kanban_create", "kanban_heartbeat", "kanban_link", "kanban_list", "kanban_request_changes",
               "kanban_request_review", "kanban_show", "kanban_unblock"],
}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    """테스트마다 새 HOME. Haven 데이터(~/.haven)가 실제 HOME에 닿지 않게 한다."""
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    return home_dir


class HermesStub:
    """테스트가 바꿀 수 있는 가짜 Hermes 상태."""

    def __init__(self) -> None:
        self.version = hermes_host.HermesVersion(version="1.0.2", commit="750c82d8")
        self.profile = "default"
        self.worker_task: str | None = None


@pytest.fixture
def hermes(monkeypatch) -> HermesStub:
    stub = HermesStub()

    def tool_names(toolsets):
        names: set[str] = set()
        for toolset in toolsets:
            if toolset not in TOOLSET_TOOLS:
                raise LookupError(f"Hermes에 없는 도구셋: {toolset}")
            names.update(TOOLSET_TOOLS[toolset])
        return frozenset(names)

    monkeypatch.setattr(hermes_host, "hermes_version", lambda: stub.version)
    monkeypatch.setattr(hermes_host, "tool_names", tool_names)
    monkeypatch.setattr(hermes_host, "active_profile", lambda: stub.profile)
    monkeypatch.setattr(hermes_host, "kanban_worker_task", lambda: stub.worker_task)
    monkeypatch.setattr(hermes_host, "uncached_check", lambda check: check)
    return stub


class FakeProfiles:
    """Hermes 프로필 저장소 흉내: 폴더와 config.yaml 을 만든다."""

    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)
        self.created: list[str] = []
        self.deleted: list[str] = []

    def root(self) -> Path:
        return self._root

    def profile_dir(self, name: str) -> Path:
        return self._root / "profiles" / name

    def profile_exists(self, name: str) -> bool:
        return self.profile_dir(name).is_dir()

    def create_profile(self, name: str, description: str) -> None:
        self.profile_dir(name).mkdir(parents=True)
        (self.profile_dir(name) / "config.yaml").write_text(
            "model:\n  default: some-model\nplugins:\n  enabled:\n    - google\n", encoding="utf-8"
        )
        self.created.append(name)

    def delete_profile(self, name: str) -> None:
        import shutil

        shutil.rmtree(self.profile_dir(name))
        # Hermes의 프로필 삭제는 같은 이름의 ~/.local/bin 래퍼도 지운다.
        wrapper = Path.home() / ".local" / "bin" / name
        wrapper.unlink(missing_ok=True)
        self.deleted.append(name)


ROOT_CONFIG = """\
# 사용자가 쓴 주석
model:
  default: "anthropic/claude"   # 따옴표와 주석을 지킨다
plugins:
  enabled:
    - google
kanban:
  failure_limit: 2
toggle: off
"""


@pytest.fixture
def profiles(home) -> FakeProfiles:
    fake = FakeProfiles(home / ".hermes")
    (fake.root() / "config.yaml").write_text(ROOT_CONFIG, encoding="utf-8")
    return fake


def dump_index() -> dict[str, list[tuple]]:
    """인덱스 DB 의 모든 표와 행. 재생 전후가 같은지 비교하는 데 쓴다."""
    from haven_marketing.state import index

    connection = index.connect()
    try:
        tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {table: sorted((tuple(row) for row in connection.execute(f'SELECT * FROM "{table}"')), key=repr) for table in tables}
    finally:
        connection.close()


def delete_index() -> None:
    from haven_marketing.state import layout

    for path in layout.db_file().parent.glob("haven.sqlite*"):
        path.unlink()


def run_workers(script: str, count: int, *args: str) -> None:
    """같은 스크립트를 프로세스 count 개로 동시에 돌린다. 하나라도 실패하면 그 출력을 보이며 실패한다."""
    import os
    import subprocess

    env = {**os.environ, "PYTHONPATH": str(PLUGIN_DIR)}
    workers = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(number), *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        for number in range(count)
    ]
    outputs = [(worker.communicate()[0].decode(), worker.returncode) for worker in workers]
    assert all(code == 0 for _, code in outputs), "\n".join(output for output, _ in outputs)


COMMON = {"schema_version": 1, "playbook_version": "test.1"}


def brief_data(**changes) -> dict:
    """계약을 통과하는 브리프 내용."""
    return {
        **COMMON,
        "goal": {"statement": "가을 신제품 구매 전환을 늘린다", "kpi": "구매 전환"},
        "period": {"start": "2026-12-15", "end": "2027-01-15"},
        "budget": {"amount": 30000000, "currency": "KRW"},
        "market": "KR",
        "constraints": ["할인 문구 금지"],
        **changes,
    }


def naming_row(**tokens) -> dict:
    values = {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215", **tokens}
    order = ("brand", "channel", "objective", "date")
    return {"level": "campaign", "tokens": values, "name": "_".join(values[token] for token in order)}


def naming_data(*rows: dict, brief_id: str | None = None) -> dict:
    return {**COMMON, "brief_id": brief_id, "rows": list(rows) or [naming_row()]}


def utm_row(**changes) -> dict:
    row = {
        "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social",
        "utm_campaign": "acme_meta_conv_261215", "utm_content": None, "utm_term": None,
        **changes,
    }
    params = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")
    query = "&".join(f"{param}={row[param]}" for param in params if row.get(param))
    row.setdefault("final_url", f"{row['landing_url']}?{query}")
    return row


def utm_data(*rows: dict, brief_id: str | None = None) -> dict:
    return {**COMMON, "brief_id": brief_id, "rows": list(rows) or [utm_row()]}


@pytest.fixture
def loose_types(monkeypatch):
    """스키마가 아직 없는 유형(다른 노드의 몫)에 느슨한 스키마를 걸어 상태 전이를 시험할 수 있게 한다."""
    from haven_marketing import enums
    from haven_marketing.contracts import artifact_types

    loose = artifact_types.TypeSpec(lambda contracts: {"type": "object", "required": ["schema_version", "playbook_version"]})
    for name in enums.values("artifact_type"):
        if name not in artifact_types.TYPES:
            monkeypatch.setitem(artifact_types.TYPES, name, loose)


@pytest.fixture
def acme():
    """빈 프로젝트 하나."""
    from haven_marketing.state import projects
    from haven_marketing.state.workspace import Ctx, Workspace

    projects.create("acme", "Acme 가을 캠페인", Ctx(actor="user"))
    return Workspace("acme")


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
        return None if card is None else {"status": card["status"], "block_kind": card["block_kind"]}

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


@pytest.fixture
def board() -> FakeBoard:
    return FakeBoard()


def approved_brief(workspace, **changes) -> str:
    """승인된 브리프 하나를 만들고 그 산출물 ID 를 돌려준다."""
    from haven_marketing.approvals import cards
    from haven_marketing.state import versions
    from haven_marketing.state.workspace import Ctx

    agent, user = Ctx(actor="agent", agent="haven-cmo"), Ctx(actor="user")
    saved = versions.save_draft(workspace, agent, artifact_type="brief", title="가을 캠페인 브리프", data=brief_data(**changes))
    versions.mark_checked(workspace, agent, saved["artifact_id"], saved["version"])
    cards.approve(workspace, user, cards.create(workspace, agent, saved["artifact_id"], saved["version"])["id"])
    return saved["artifact_id"]


def read_log(project: str = "acme") -> list[dict]:
    import json

    from haven_marketing.state import layout

    return [json.loads(line) for line in layout.state_log_file(project).read_text(encoding="utf-8").splitlines()]
