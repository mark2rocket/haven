"""단위 테스트 공통 준비. Hermes 없이 돈다: Hermes에 닿는 함수는 가짜로 바꾼다."""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
runpy.run_path(str(PLUGIN_DIR.parent / "scripts/check-folder-root.py"))
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from haven_marketing import hermes_host  # noqa: E402
from haven_marketing.browser import urls as _urls  # noqa: E402
from hermes_doubles import DEFAULT_SOUL, FakeBoard, FakeProfiles, FakeToolContext, HermesStub  # noqa: E402

REAL_RESOLVE = _urls.resolve  # 아래 no_dns 가 바꾸기 전의 실제 이름 풀이
PUBLIC_IP = "93.184.215.14"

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
    home_dir = tmp_path.resolve() / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    from haven_marketing import folders
    yield home_dir
    folders.follow.stop()
    folders.wait()  # 다음 테스트의 HOME으로 바뀌기 전에 예약한 쓰기를 끝낸다.


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    """테스트는 인터넷에 기대지 않는다: 관문의 이름 풀이는 어느 이름이든 공개 주소 하나로 답한다. 풀이를 보는 테스트가 따로 바꾼다."""
    from haven_marketing.browser import urls

    monkeypatch.setattr(urls, "resolve", lambda host: [PUBLIC_IP])


@pytest.fixture(autouse=True)
def default_soul(monkeypatch):
    """고정 Hermes 의 기본 소개 글. 테스트 환경에는 Hermes 가 없다."""
    monkeypatch.setattr(hermes_host, "default_soul", lambda: DEFAULT_SOUL)


@pytest.fixture(autouse=True)
def fresh_process_memory(monkeypatch):
    """프로세스 안에만 두는 기억(본 세션, 마지막으로 읽은 에이전트 목록)은 테스트마다 비운다."""
    from haven_marketing import agents
    from haven_marketing.runner import threads

    monkeypatch.setattr(threads, "_noted", {})
    monkeypatch.setattr(agents, "_last_read", {})


BROWSER_CLIS = ("aside", "ego-browser")


@pytest.fixture(autouse=True)
def no_real_browser_cli(tmp_path, monkeypatch):
    """운영자의 실제 Aside·ego CLI 를 찾거나 실행하면 그 테스트는 실패한다. 시험은 tmp 안의 가짜 CLI 로만 한다."""
    import shutil
    import subprocess

    real_which, real_run = shutil.which, subprocess.run

    def outside(path: object) -> bool:
        return Path(str(path)).name in BROWSER_CLIS and not Path(str(path)).resolve().is_relative_to(tmp_path.resolve())

    def which(name, *args, **kwargs):
        found = real_which(name, *args, **kwargs)
        if found and outside(found):
            pytest.fail(f"테스트가 실제 브라우저 CLI 를 찾았다: {found}. PATH 를 tmp 로 돌린 뒤 찾아야 한다")
        return found

    def run(args, *rest, **kwargs):
        if isinstance(args, (list, tuple)) and args and outside(args[0]):
            pytest.fail(f"테스트가 실제 브라우저 CLI 를 실행하려 했다: {args[0]}")
        return real_run(args, *rest, **kwargs)

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(subprocess, "run", run)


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
    monkeypatch.setattr(hermes_host, "guard_surface", lambda: (lambda wait: True, lambda *args, **kwargs: (None, False)))
    monkeypatch.setattr(hermes_host, "active_profile", lambda: stub.profile)
    monkeypatch.setattr(hermes_host, "kanban_worker_task", lambda: stub.worker_task)
    monkeypatch.setattr(hermes_host, "uncached_check", lambda check: check)

    def launch_chromium(key, *, extra_args=()):
        stub.chromium_launches.append((key, tuple(extra_args)))
        if stub.chromium_endpoint is None:
            raise hermes_host.ChromiumUnavailable("Chromium 이 없다. `hermes pm install chromium` 으로 받는다")
        return stub.chromium_endpoint

    monkeypatch.setattr(hermes_host, "chromium_args", lambda: [])
    monkeypatch.setattr(hermes_host, "launch_chromium", launch_chromium)
    monkeypatch.setattr(hermes_host, "stop_chromium", stub.chromium_stops.append)
    monkeypatch.setattr(hermes_host, "chromium_installed", lambda: stub.chromium_endpoint is not None)
    monkeypatch.setattr(hermes_host, "url_carries_secret", lambda url: False)
    monkeypatch.setattr(hermes_host, "browser_child_env", lambda: dict(os.environ))
    return stub


@pytest.fixture
def fake_cdp():
    """가짜 CDP 끝점을 띄우는 함수: `fake_cdp(pages)` → FakeCdp(scripts/fake-cdp.py). 테스트가 끝나면 닫는다."""
    import importlib.util
    from contextlib import ExitStack

    spec = importlib.util.spec_from_file_location("fake_cdp", PLUGIN_DIR.parent / "scripts" / "fake-cdp.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with ExitStack() as stack:
        yield lambda pages: stack.enter_context(module.FakeCdp(pages))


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
    from haven_marketing import folders
    from haven_marketing.state import layout

    # DB를 지우는 동안 마지막 사본 읽기가 SQLite의 공유 메모리 파일을 없애거나 DB를 다시 열지 않게 한다.
    folders.wait()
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
    """상태 전이를 시험하는 테스트용: 브리프·추적 표·리서치 밖의 유형에 느슨한 스키마를 건다.
    그 유형들의 내용 검사는 유형마다 자기 테스트가 본다(전략은 test_strategy_build.py). 여기서는 버전·카드의 전이만 본다."""
    from haven_marketing import enums
    from haven_marketing.contracts import artifact_types

    loose = artifact_types.TypeSpec(lambda contracts: {"type": "object", "required": ["schema_version", "playbook_version"]})
    for name in enums.values("artifact_type"):
        if name not in ("brief", "naming_table", "utm_table", "research"):
            monkeypatch.setitem(artifact_types.TYPES, name, loose)


@pytest.fixture
def acme():
    """빈 프로젝트 하나."""
    from haven_marketing.state import projects
    from haven_marketing.state.workspace import Ctx, Workspace

    projects.create("acme", "Acme 가을 캠페인", Ctx(actor="user"))
    return Workspace("acme")


@pytest.fixture
def board() -> FakeBoard:
    return FakeBoard()


@pytest.fixture
def tools(hermes, board, monkeypatch):
    """등록된 Haven 에이전트 도구를 부르는 함수: `tools(이름, 인자, session=…)` → 도구가 돌려준 JSON."""
    import json

    from haven_marketing.roster import load_roster
    from haven_marketing.runner import agent_tools

    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    monkeypatch.setattr(agent_tools, "LINK_WAIT", (0, 0, 0))  # 연결을 기다리는 횟수는 그대로, 쉬는 시간만 없앤다
    ctx = FakeToolContext()
    agent_tools.register(ctx, load_roster())

    def call(name: str, args: dict | None = None, session: str = "s1") -> dict:
        return json.loads(ctx.tools[name]["handler"](args or {}, session_id=session, task_id="x"))

    def as_worker(profile: str, task_id: str) -> None:
        board.claim(task_id)
        hermes.profile, hermes.worker_task = profile, task_id

    def review(run_id: str, verdict: str = "pass", comment: str = "원문과 대조했고 맞습니다.") -> dict:
        """그 실행의 열린 CMO 검수 카드를 검수 세션이 잡아 도구로 판정한다(6단계)."""
        from haven_marketing.runner import engine

        (item,) = [item for item in engine.get(engine.locate(run_id), run_id)["reviews"] if item["status"] == "open"]
        as_worker("haven-cmo", item["task_id"])
        token = call("haven_review_read", {})["read_token"]
        return call("haven_review_submit", {"verdict": verdict, "comment": comment, "read_token": token})

    call.visible = lambda name: ctx.tools[name]["check_fn"]()
    call.as_worker = as_worker
    call.review = review
    call.board = board
    call.ctx = ctx
    return call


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


# ---- REST ----

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard"
BASE = "/api/plugins/haven-marketing"


@pytest.fixture
def module(hermes, board, monkeypatch):
    """Hermes가 읽는 REST 진입 파일을 그대로 올린다."""
    import importlib.util

    from haven_marketing import rest

    spec = importlib.util.spec_from_file_location("haven_dashboard_api_under_test", DASHBOARD / "plugin_api.py")
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    loaded.folder_startup.join()
    monkeypatch.setattr(loaded, "EVENT_POLL_SECONDS", 0.05)
    monkeypatch.setattr(rest, "board", lambda: board)
    return loaded


@pytest.fixture
def api(module):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(module.router, prefix=BASE)  # Hermes가 올리는 자리

    class Client:
        raw = TestClient(app)

        def __getattr__(self, method):
            def call(path, body=None, *, status=200, **params):
                response = getattr(self.raw, method)(BASE + path, **({"json": body} if body is not None else {}), params=params or None)
                assert response.status_code == status, (response.status_code, response.text)
                return response.json() if response.headers["content-type"].startswith("application/json") else response
            return call

    return Client()


def before_save_write(monkeypatch, change, *, number=1):
    """실행의 save 단계가 쓰기 잠금을 얻기 직전에 다른 정상 요청을 완료시킨다."""
    from haven_marketing.runner import engine
    from haven_marketing.state.workspace import Workspace

    write = Workspace.write

    def interleave(workspace, ctx, **options):
        nonlocal number
        for run in engine.list_runs(workspace.project, active_only=True):
            if run["id"] != ctx.run_id or run["current_step"] != "save":
                continue
            steps = engine.get(workspace.project, ctx.run_id)["steps"]
            if any(s["step_key"] == "save" and s["status"] == "running" for s in steps):
                number -= 1
                if not number:
                    monkeypatch.setattr(Workspace, "write", write)
                    change()
        return write(workspace, ctx, **options)

    monkeypatch.setattr(Workspace, "write", interleave)


def pass_review(project: str, run_id: str, board, comment: str = "원문과 대조했고 맞습니다.") -> dict:
    """CMO 검수(6단계)에 걸린 실행을 검수 카드의 작업자가 '그대로 올림'으로 판정한다. 판정 뒤 실행의 응답을 돌려준다."""
    from haven_marketing.runner import controls, engine

    run = engine.get(project, run_id)
    assert run["status"] == "reviewing", run["status"]
    review = next(item for item in run["reviews"] if item["status"] == "open")
    board.claim(review["task_id"])
    reviewer = engine.Caller(actor="agent", agent="haven-cmo", worker_task=review["task_id"])
    return controls.decide_review(project, review["id"], "pass", comment, reviewer, board)
