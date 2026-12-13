"""전략·미디어 플랜 테스트가 함께 쓰는 도우미: 플래너의 고정 결과와, 승인된 전략·승인 대기 미디어 플랜을 만드는 길."""
from __future__ import annotations

from conftest import approved_brief


def strategy_draft(**changes) -> dict:
    """플래너가 내는 전략 초안(계약을 통과한다). KPI 하나는 기준선이 없다."""
    draft = {
        "positioning": {"target": "25~34세 러너", "category": "데일리 러닝화", "benefit": "가벼운 착화감",
                        "reason_to_believe": "2025년 구매자 조사의 재구매 의향"},
        "kpis": [{"id": "k1", "name": "구매 전환", "baseline": "월 1,200건", "target": "월 1,500건"},
                 {"id": "k2", "name": "신규 방문", "baseline": None, "target": None}],
        "segments": [{"id": "s1", "name": "입문 러너", "description": "러닝을 막 시작한 직장인",
                      "targeting": [{"key": "age", "value": "25-34"}, {"key": "interest", "value": "러닝"}]}],
        "messages": [
            {"id": "m1", "segment_id": "s1", "message": "처음 달리는 날에도 가볍게", "proof": "구매자 후기", "channel": "meta",
             "placement": "feed", "bid_strategy": "lowest_cost", "cta": "shop_now"},
            {"id": "m2", "segment_id": "s1", "message": "러닝화 고민은 검색에서 끝낸다", "proof": "제품 비교표", "channel": "google",
             "placement": "search", "bid_strategy": "target_cpa", "cta": "learn_more"}],
        "hypotheses": [{"id": "h1", "if": "입문 러너에게 착화감 메시지를 보여 주면", "then": "구매 전환이 늘어난다",
                        "measured_by": "구매 전환 수", "kpi_id": "k1"}],
        "not_doing": [{"item": "할인 소구", "reason": "브리프의 제약"}],
    }
    return {**draft, **changes}


def approved_strategy(workspace, brief_id: str | None = None, **changes) -> str:
    """승인된 전략 하나를 플레이북으로 만들고 그 산출물 ID 를 돌려준다. 승인된 브리프가 없으면 먼저 만든다."""
    from haven_marketing.approvals import cards
    from haven_marketing.runner import controls, engine
    from haven_marketing.state.workspace import Ctx

    planner = engine.Caller(actor="agent", agent="haven-planner")
    brief_id = brief_id or approved_brief(workspace)
    opened = engine.start("strategy.build", workspace.project, {"brief_id": brief_id}, planner)
    waiting = engine.submit(workspace.project, opened["run_id"], strategy_draft(**changes), planner)
    (approval_id,) = waiting["reason"]["approval_ids"]
    cards.approve(workspace, Ctx(actor="user"), approval_id)
    controls.after_decision(workspace.project, approval_id)
    return waiting["reason"]["artifact_ids"][0]


def plan_answer(**changes) -> dict:
    """플래너가 `mix.plan` 의 assume 단계에 내는 결과: 비중, 추정값, 까닭(숫자 글자 없음)."""
    answer = {
        "summary": "구매 의도가 높은 검색보다 도달이 넓은 피드에 더 둔다",
        "channels": [
            {"channel": "meta", "share": 0.6, "cpm": 8000, "ctr": 0.0125, "cvr": 0.02, "aov": 50000, "incrementality": 0.5,
             "reason": "입문 러너에게 닿는 범위가 가장 넓다"},
            {"channel": "google", "share": 0.4, "cpm": 12000, "ctr": 0.03, "cvr": 0.04, "aov": 40000, "incrementality": 0.25,
             "reason": "비교 검색을 하는 사람을 받는다"}],
    }
    return {**answer, **changes}


def waiting_plan(workspace, answer: dict | None = None, **args) -> dict:
    """`mix.plan` 을 사용자가 시작해 승인 대기까지 돌린다. 승인된 전략이 없으면 먼저 만든다. 돌려주는 것은 실행의 응답이다."""
    from haven_marketing.runner import engine

    planner = engine.Caller(actor="agent", agent="haven-planner")
    if "strategy_id" not in args:
        args["strategy_id"] = approved_strategy(workspace)
    # 인자의 수(비중, 가정치)는 사용자만 넣는다: 시작은 사용자가 하고, 결과는 플래너가 낸다.
    opened = engine.start("mix.plan", workspace.project, args, engine.USER)
    return engine.submit(workspace.project, opened["run_id"], answer or plan_answer(), planner)
