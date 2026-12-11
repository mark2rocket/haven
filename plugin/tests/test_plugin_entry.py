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

    def register_cli_command(self, **kwargs) -> None:
        self.cli.append(kwargs)

    def register_hook(self, name, callback, **_) -> None:
        self.hooks.append(name)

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
    assert ctx.tools == ["haven_start", "haven_next", "haven_submit", "haven_read", "haven_research_open"]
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
