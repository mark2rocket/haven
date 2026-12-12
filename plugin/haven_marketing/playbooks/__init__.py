"""플레이북 등록부(부록 C.5). 목록의 원본은 catalog.json 이고, 단계의 구현은 플레이북마다 모듈 하나가 붙인다."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from ..runner.playbook import Playbook, Requirement, Step

_PACKAGE = Path(__file__).resolve().parent
PROMPTS = _PACKAGE / "prompts"


def catalog() -> list[dict]:
    return json.loads((_PACKAGE / "catalog.json").read_text(encoding="utf-8"))["playbooks"]


@cache
def _registry() -> dict[str, Playbook]:
    from . import brief_create, lift, mix_plan, research_run, strategy_build, tracking_build

    implementations = {"brief.create": brief_create.STEPS, "lift.analyze": lift.ANALYZE_STEPS, "lift.design": lift.DESIGN_STEPS,
                       "mix.plan": mix_plan.STEPS, "research.run": research_run.STEPS, "strategy.build": strategy_build.STEPS,
                       "tracking.build": tracking_build.STEPS}
    prechecks = {"lift.analyze": lift.precheck, "lift.design": lift.pinned, "mix.plan": mix_plan.precheck}
    registry = {}
    for entry in catalog():
        bound = implementations[entry["id"]]
        if set(bound) != {step["key"] for step in entry["steps"]}:
            raise ValueError(f"{entry['id']}: catalog.json 의 단계와 구현의 단계가 다르다")
        registry[entry["id"]] = Playbook(
            id=entry["id"], version=entry["version"], title=entry["title"], agent=entry["agent"],
            produces=tuple(entry["produces"]), requires=tuple(Requirement(**item) for item in entry["requires"]),
            args_schema=entry["args_schema"], precheck=prechecks.get(entry["id"]),
            steps=tuple(
                Step(key=step["key"], type=step["type"], title=step.get("title", ""), skippable=step.get("skippable", False),
                     prompt=step.get("prompt"), **bound[step["key"]])
                for step in entry["steps"]
            ),
        )
    return registry


def find(playbook_id: str) -> Playbook | None:
    return _registry().get(playbook_id)


def ids() -> list[str]:
    return sorted(_registry())
