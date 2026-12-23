"""Hermes가 부르는 register(ctx)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from haven_marketing import hermes_host

PLUGIN_INIT = Path(__file__).resolve().parent.parent / "__init__.py"


class RecordingContext:
    def __init__(self) -> None:
        self.cli: list[dict] = []
        self.hooks: list[str] = []
        self.tools: list[str] = []
        self.sections: list[str] = []
        self.callbacks: dict = {}

    def register_cli_command(self, **kwargs) -> None:
        self.cli.append(kwargs)

    def register_hook(self, name, callback, **_) -> None:
        self.hooks.append(name)
        self.callbacks[name] = callback

    def register_tool(self, **kwargs) -> None:
        self.tools.append(kwargs["name"])

    def register_system_prompt_section(self, section_id, content, **_) -> None:
        assert callable(content)
        self.sections.append(section_id)

    def dispatch_tool(self, *_a, **_k) -> str:
        return "{}"


def _register(ctx) -> None:
    spec = importlib.util.spec_from_file_location("hermes_plugins_haven_marketing_under_test", PLUGIN_INIT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.register(ctx)


def test_a_compatible_hermes_gets_the_command_the_hook_and_the_tools(hermes):
    ctx = RecordingContext()
    _register(ctx)
    assert [entry["name"] for entry in ctx.cli] == ["haven"]
    assert ctx.hooks == ["pre_tool_call", "on_session_start", "post_llm_call"]
    assert ctx.tools == ["haven_start", "haven_next", "haven_submit", "haven_read", "haven_research_open", "haven_review_read",
                         "haven_review_submit"]
    assert ctx.sections == ["haven_response_format"]


def test_an_old_hermes_only_gets_the_command_so_doctor_can_explain(hermes):
    hermes.version = hermes_host.HermesVersion(version="1.0.1", commit=None)
    ctx = RecordingContext()
    _register(ctx)
    assert [entry["name"] for entry in ctx.cli] == ["haven"]
    assert ctx.hooks == [] and ctx.tools == [] and ctx.sections == []


def test_the_manifest_lists_what_the_plugin_registers(hermes):
    from haven_marketing import manifest

    ctx = RecordingContext()
    _register(ctx)
    assert manifest()["provides_tools"] == ctx.tools
    assert manifest()["provides_hooks"] == ctx.hooks


def test_a_card_haven_made_cannot_be_closed_by_its_worker_even_before_the_run_is_linked(hermes, home, monkeypatch):
    """m1-runner 검토 사소 10: 카드를 만든 직후(실행과 잇는 줄이 붙기 전)에 뜬 작업자도 종료 도구로 그 카드를 닫지 못한다.
    Haven이 만들지 않은 카드의 작업자는 평소대로 쓴다."""
    cards = {"t_haven": {"status": "running", "assignee": "haven-cmo", "block_kind": None, "by_haven": True},
             "t_user": {"status": "running", "assignee": "haven-cmo", "block_kind": None, "by_haven": False}}
    monkeypatch.setattr(hermes_host.KanbanBoard, "card_status", lambda self, task_id: cards.get(task_id))
    ctx = RecordingContext()
    _register(ctx)
    guard = ctx.callbacks["pre_tool_call"]
    hermes.profile = "haven-cmo"

    hermes.worker_task = "t_haven"
    assert guard(tool_name="kanban_complete", session_id="s1", args={})["action"] == "block"
    hermes.worker_task = "t_user"
    assert guard(tool_name="kanban_complete", session_id="s1", args={}) is None


def test_only_managed_gateway_masks_oauth_failures_before_logging(home, hermes, monkeypatch):
    import logging

    root = home / ".haven/runtime"
    root.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(root))
    logger = logging.getLogger("hermes_cli.web_server")
    monkeypatch.setattr(logger, "filters", [])
    _register(RecordingContext())
    assert not logger.filters
    (root / ".managed").write_text("haven\n")
    _register(RecordingContext())
    _register(RecordingContext())
    assert len(logger.filters) == 1
    for source in ["web_server_oauth.py", "web_routers/oauth.py"]:
        try:
            raise ValueError("ABCD-1234 login@example.org dummy-oauth-value")
        except ValueError:
            import sys

            record = logger.makeRecord(logger.name, logging.WARNING, source, 1, "error %s", ("dummy-oauth-value",), sys.exc_info())
            assert logger.filter(record)
            line = logging.Formatter().format(record)
            assert not any(value in line for value in ["ABCD-1234", "login@example.org", "dummy-oauth-value"])
    ordinary = logger.makeRecord(logger.name, logging.WARNING, "other.py", 1, "still visible", (), None)
    assert logger.filter(ordinary) and ordinary.getMessage() == "still visible"
