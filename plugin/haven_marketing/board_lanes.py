"""작업 보드의 열(부록 C.1): 단계 → 열 표와, 실행·칸반 카드 상태로 열·표시·내 차례를 정하는 규칙.

열은 사람이 옮기지 않는다. 화면은 여기서 정한 값만 그린다. 플레이북 카탈로그(버전·프롬프트)는 건드리지 않는다.
표에 없는 단계가 카탈로그에 생기면 plugin/tests/test_board_lanes.py 가 실패한다.
"""
from __future__ import annotations

# 판단 기준: 기획(planning)은 무엇을 어떻게 할지 정하는 첫 단계이고, 산출물 본문을 쓰는 단계는 진행중(working), 검사·대조·저장·게이트는 검수(review)다.
# 계획 단계가 없는 일(judge 없는 일, 브리프, 증분 분석)은 planning 을 건너뛴다.
LANES: dict[str, dict[str, str]] = {
    "custom.run": {"draft": "working", "save": "review", "approve": "review"},
    "brief.create": {"draft": "working", "save": "review", "approve": "review"},
    "research.run": {"load": "planning", "scope": "planning", "fetch": "working", "extract": "working",
                     "verify": "review", "save": "review"},
    "strategy.build": {"load": "planning", "draft": "working", "save": "review", "approve": "review"},
    "mix.plan": {"load": "planning", "assume": "working", "compute": "working", "save": "review", "approve": "review"},
    "lift.design": {"load": "working", "compute": "working", "save": "review"},
    "perf.summarize": {"load": "working", "compute": "working", "interpret": "working", "save": "review"},
    "lift.analyze": {"load": "working", "compute": "working", "interpret": "working", "save": "review"},
    "content.plan": {"load": "planning", "angles": "planning", "score": "working", "select": "working",
                     "outline": "working", "save": "review"},
    "copy.write": {"load": "planning", "format": "planning", "frame": "planning", "write": "working", "save": "review"},
    "creative.brief": {"load": "planning", "direction": "planning", "templates": "working", "save": "review"},
    "asset.compose": {"load": "working", "save": "review", "approve": "review"},
    "asset.import": {"load": "working", "save": "review", "approve": "review"},
    "tracking.build": {"load": "working", "compose": "working", "lint": "review", "save": "review", "approve": "review"},
}


def place(run: dict, *, card: dict | None, tag: str | None, started: bool) -> dict:
    """실행 하나의 `{lane, flag, turn, block_kind, step_known}`.

    run: 실행(status, playbook_id, current_step, reason). card: 진행 중인 실행의 Hermes 카드 상태(없으면 None).
    tag: 인박스 태그. started: 단계를 하나라도 실행했는가(아니면 멈춘 열은 준비다).
    상태를 먼저 보고 태그는 그 다음에 본다: 중단된 실행도 `input_needed` 태그를 갖지만 멈춘 열에 남는다.
    """
    status = run["status"]
    # 표에 없는 단계(이전 플레이북 판)에 있는 실행은 이미 시작한 일이라 진행중 열에 두고 "단계 확인 불가"를 붙인다.
    known = (run["current_step"] or "") in LANES.get(run["playbook_id"], {})
    here = LANES[run["playbook_id"]][run["current_step"]] if known else "working"
    stopped = here if started else "ready"
    kind = (card or {}).get("block_kind")
    blocked = (card or {}).get("status") == "blocked"

    def put(lane: str, flag: str | None = None, turn: bool = False, *, by_step: bool = False) -> dict:
        # step_known=False: 열을 표에 없는 단계로 정했다(화면은 "단계 확인 불가").
        return {"lane": lane, "flag": flag, "turn": turn, "block_kind": kind if flag == "blocked" else None,
                "step_known": known or not by_step}

    if status == "succeeded":
        return put("done")
    if status == "cancelled":
        return put("done", "cancelled")
    if status == "failed":
        return put(stopped, "failed", by_step=started)
    if status == "interrupted":
        return put(stopped, "interrupted", turn=True, by_step=started)
    if status == "reviewing":  # CMO 검수 중(6단계): 사람의 차례가 아니다
        return put("review")
    if status == "waiting_human":
        approval = (run["reason"] or {}).get("kind") == "approval"
        return put("review" if approval else "planning", turn=True)
    if blocked and kind == "dependency":
        return put("ready", "dependency")
    if status == "queued":
        return put("ready")
    # running
    if tag == "stalled":
        return put(here, "stalled", turn=True, by_step=True)
    if blocked and kind in ("capability", "transient"):
        return put(here, "blocked", by_step=True)
    if blocked and kind == "needs_input":
        return put("planning", turn=True)
    if (card or {}).get("status") == "review":
        return put("review", turn=True)
    if redoing(run):  # 검수의 다시 요청으로 다시 만드는 중: 단계와 무관하게 진행중이다
        return put("working")
    return put(here, by_step=True)


def redoing(run: dict) -> bool:
    """마지막 검수가 다시 요청으로 돌려보냈고 실행이 아직 다음 검수에 닿지 않았다(run["review"] 는 records.get 의 요약)."""
    summary = run.get("review") or {}
    current = summary.get("current") or {}
    return run["status"] == "running" and current.get("outcome") == "returned"
