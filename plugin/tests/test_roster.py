"""에이전트 로스터."""
from __future__ import annotations

import pytest

from haven_marketing.roster import load_roster
from haven_marketing.state import layout


def test_the_packaged_roster_has_the_four_haven_agents():
    roster = load_roster()
    assert [(agent.id, agent.profile, agent.name) for agent in roster.agents] == [
        ("cmo", "haven-cmo", "CMO"),
        ("researcher", "haven-researcher", "리서처"),
        ("performance", "haven-performance", "퍼포먼스"),
        ("content", "haven-content", "콘텐츠"),
    ]
    assert roster.by_id("content").profile == "haven-content"


def test_a_user_roster_in_the_haven_home_wins(home):
    layout.roster_file().parent.mkdir(parents=True)
    layout.roster_file().write_text(
        "agents:\n  - {id: cmo, profile: haven-cmo, name: CMO}\n  - {id: writer, profile: haven-writer, name: 작가}\n",
        encoding="utf-8",
    )
    assert load_roster().profile_names() == {"haven-cmo", "haven-writer"}


def test_duplicate_profile_names_are_rejected(tmp_path):
    path = tmp_path / "roster.yaml"
    path.write_text(
        "agents:\n  - {id: a, profile: haven-x, name: A}\n  - {id: b, profile: haven-x, name: B}\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="같은 프로필 이름"):
        load_roster(path)
