"""기본 스킬 팩(PRD §6.5): 11개가 들어 있고, 각각 플레이북 하나를 가리키는 얇은 안내다."""
from __future__ import annotations

import re
from pathlib import Path

from ruamel.yaml import YAML

from haven_marketing import playbooks
from haven_marketing.cli import provision

REPO = Path(__file__).resolve().parents[2]


def _pack() -> dict[str, tuple[dict, str]]:
    found = {}
    for file in sorted((REPO / "skills").glob("*/SKILL.md")):
        _, front, body = file.read_text(encoding="utf-8").split("---\n", 2)
        found[file.parent.name] = (YAML(typ="safe").load(front), body)
    return found


def test_the_pack_is_the_eleven_skills_the_prd_lists():
    line = next(line for line in (REPO / "docs" / "haven-mvp-prd.md").read_text(encoding="utf-8").splitlines()
                if line.startswith("- **기본 스킬 팩** 11개"))
    listed = [title.strip() for title in line.split(":", 1)[1].rstrip(".").split(",")]
    pack = _pack()
    assert len(listed) == 11 and sorted(meta["metadata"]["haven"]["title"] for meta, _ in pack.values()) == sorted(listed)
    assert provision.packaged_skills_dir() == REPO / "skills", "setup 이 등록하는 기본 스킬 폴더다"


def test_each_skill_points_at_a_playbook_and_restates_no_numbers():
    """스킬은 플레이북을 부르는 진입점이다. 수와 계약 규칙의 원본은 플레이북과 부록이라 스킬 글에 숫자가 없다."""
    for folder, (meta, body) in _pack().items():
        assert meta["name"] == folder and meta["description"], folder
        playbook = meta["metadata"]["haven"]["playbook"]
        assert playbooks.find(playbook) is not None, f"{folder}: 없는 플레이북 {playbook}"
        assert f"`{playbook}`" in body, f"{folder}: 본문이 그 플레이북을 부르지 않는다"
        assert not re.search(r"\d", body), f"{folder}: 스킬 글에 숫자가 있다"
