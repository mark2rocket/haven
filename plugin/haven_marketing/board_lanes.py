"""작업 보드의 열(부록 C.1): 단계 → 열 표와, 실행·칸반 카드 상태로 열·표시·내 차례를 정하는 규칙.

열은 사람이 옮기지 않는다. 화면은 여기서 정한 값만 그린다. 플레이북 카탈로그(버전·프롬프트)는 건드리지 않는다.
표에 없는 단계가 카탈로그에 생기면 plugin/tests/test_board_lanes.py 가 실패한다.
"""
from __future__ import annotations

# 플레이북 → 단계 키 → 열. 기본: 계획을 정하는 앞 단계 = planning, 만드는 단계 = working, 검사·대조·저장·게이트 = review.
# judge 단계가 없는 일과 계획 단계가 없는 일(증분 분석)은 planning 을 건너뛴다.
LANES: dict[str, dict[str, str]] = {
    "brief.create": {"draft": "planning", "save": "review", "approve": "review"},
    "research.run": {"load": "planning", "scope": "planning", "fetch": "working", "extract": "working",
                     "verify": "review", "save": "review"},
    "strategy.build": {"load": "planning", "draft": "planning", "save": "review", "approve": "review"},
    "mix.plan": {"load": "planning", "assume": "planning", "compute": "working", "save": "review", "approve": "review"},
    "lift.design": {"load": "working", "compute": "working", "save": "review"},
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
    """실행 하나의 `{lane, flag, turn, block_kind}`.

    run: 실행(status, playbook_id, current_step, reason). card: 진행 중인 실행의 Hermes 카드 상태(없으면 None).
    tag: 인박스 태그. started: 단계를 하나라도 실행했는가(아니면 멈춘 열은 준비다).
    상태를 먼저 보고 태그는 그 다음에 본다: 중단된 실행도 `input_needed` 태그를 갖지만 멈춘 열에 남는다.
    """
    status = run["status"]
    # 표에 없는 단계(이전 플레이북 판)는 지어내지 않고 준비 열에 둔다.
    here = LANES.get(run["playbook_id"], {}).get(run["current_step"] or "", "ready")
    stopped = here if started else "ready"
    kind = (card or {}).get("block_kind")
    blocked = (card or {}).get("status") == "blocked"

    def put(lane: str, flag: str | None = None, turn: bool = False) -> dict:
        return {"lane": lane, "flag": flag, "turn": turn, "block_kind": kind if flag == "blocked" else None}

    if status == "succeeded":
        return put("done")
    if status == "cancelled":
        return put("done", "cancelled")
    if status == "failed":
        return put(stopped, "failed")
    if status == "interrupted":
        return put(stopped, "interrupted", turn=True)
    if status == "waiting_human":
        approval = (run["reason"] or {}).get("kind") == "approval"
        return put("review" if approval else "planning", turn=True)
    if blocked and kind == "dependency":
        return put("ready", "dependency")
    if status == "queued":
        return put("ready")
    # running
    if tag == "stalled":
        return put(here, "stalled", turn=True)
    if blocked and kind in ("capability", "transient"):
        return put(here, "blocked")
    if blocked and kind == "needs_input":
        return put("planning", turn=True)
    if (card or {}).get("status") == "review":
        return put("review", turn=True)
    return put(here)
