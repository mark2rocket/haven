"""Hermes 최소 버전과 표면 검사."""
from __future__ import annotations

import pytest

from haven_marketing import compat, hermes_host, manifest


class FullContext:
    def register_tool(self, **_): ...
    def register_hook(self, *_a, **_k): ...
    def register_cli_command(self, **_): ...
    def register_system_prompt_section(self, *_a, **_k): ...
    def dispatch_tool(self, *_a, **_k): ...


def test_the_minimum_version_comes_from_the_manifest():
    assert manifest()["requires_hermes"] == f">={compat.minimum_version()}"


@pytest.mark.parametrize("version", ["1.0.2", "1.0.10", "1.1.0", "2.0.0"])
def test_supported_versions_have_no_problems(hermes, version):
    hermes.version = hermes_host.HermesVersion(version=version, commit=None)
    assert compat.problems(FullContext()) == []


@pytest.mark.parametrize("version", ["1.0.1", "0.23.6"])
def test_older_versions_are_refused(hermes, version):
    hermes.version = hermes_host.HermesVersion(version=version, commit=None)
    assert compat.problems(FullContext()) == [f"Hermes {version} 은 지원하지 않는다. 1.0.2 이상이 필요하다."]


def test_an_unreadable_version_falls_back_to_checking_the_surface(hermes):
    """태그 없는 체크아웃은 버전을 모른다. 그때는 쓰는 함수가 있는지로 판정한다."""
    hermes.version = hermes_host.HermesVersion(version=None, commit="abc")
    assert compat.problems(FullContext()) == []

    class OldContext:
        def register_tool(self, **_): ...
        def register_hook(self, *_a, **_k): ...

    assert compat.problems(OldContext()) == ["Hermes 플러그인 API에 없는 함수: register_cli_command, dispatch_tool, register_system_prompt_section"]


def test_a_renamed_toolset_is_a_problem(hermes, monkeypatch):
    def missing(_toolsets):
        raise LookupError("Hermes에 없는 도구셋: file")

    monkeypatch.setattr(hermes_host, "tool_names", missing)
    assert compat.problems(FullContext()) == ["금지 도구셋을 Hermes에서 찾지 못했다: Hermes에 없는 도구셋: file"]


def test_a_hermes_without_the_functions_the_guard_check_needs_is_a_problem(hermes, monkeypatch):
    def missing():
        raise ImportError("cannot import name 'wait_out_other_pass'")

    monkeypatch.setattr(hermes_host, "guard_surface", missing)

    assert compat.problems(FullContext()) == ["차단 훅 확인에 쓰는 Hermes 함수를 찾지 못했다: cannot import name 'wait_out_other_pass'"]
