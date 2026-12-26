"""주장과 증거의 관계를 읽는다(부록 B의 Claim, L의 신뢰 지표). 원본은 리서치 버전의 data.json 이고 저장하지 않는다."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from fractions import Fraction

from .. import enums, media_plan
from ..calc import numbers
from ..state import layout, log, versions
from ..state.workspace import Workspace
from . import store

WINDOW_DAYS = 30  # 계약 통과율을 보는 기간(부록 L)
_ORDER = enums.values("evidence_level")
_VERIFIED = _ORDER.index("L2")


def _research(workspace: Workspace, *, effective_only: bool = True) -> list[tuple[dict, dict]]:
    """리서치 버전과 그 내용. 보관한 산출물은 뺀다."""
    found = []
    for item in versions.list_versions(workspace):
        if item["type"] == "research" and not item["archived"] and (item["effective"] or not effective_only):
            found.append((item, versions.read_data(workspace, item["artifact_id"], item["version"])))
    return found


def counts(project: str, artifact_id: str, version: int) -> dict[str, int] | None:
    """그 버전이 든 증거를 등급별로 센다(승인 카드의 `evidence_counts`). 증거를 드는 유형이 아니면(사실 목록이 없으면) None."""
    data = versions.read_data(Workspace(project), artifact_id, version)
    facts = data.get("facts")
    if not isinstance(facts, list):
        return None
    cited = {evidence_id for fact in facts if isinstance(fact, dict) for evidence_id in fact.get("evidence_ids", [])}
    levels = store.levels_of(project, cited)
    return {level: sum(1 for found in levels.values() if found == level) for level in _ORDER}


def cited_by(project: str, evidence_id: str) -> list[dict]:
    """그 증거를 든 사실들(유효 버전). 증거 패널이 인용구의 자리를 보여 주는 데 쓴다."""
    return [{"artifact_id": item["artifact_id"], "version": item["version"], "claim_id": fact["id"], "text": fact["text"],
             "quote": fact["quote"]}
            for item, data in _research(Workspace(project)) for fact in data["facts"] if evidence_id in fact["evidence_ids"]]


def checks(project: str, run_id: str | None) -> dict | None:
    """그 버전을 만든 실행의 검사 기록(승인 카드의 `checks`): 통과한 검사 단계 수, 반려된 횟수와 그 위반들.
    반려된 것은 고쳐서 다시 낸 뒤에 저장된 것이다(저장된 버전은 검사를 모두 통과했다). 실행이 만든 버전이 아니면 None."""
    if run_id is None:
        return None
    with Workspace(project).read() as db:
        passed = db.execute("SELECT COUNT(*) FROM step_result WHERE project_id=? AND run_id=? AND type IN ('judge', 'code')"
                            " AND status='succeeded'", (project, run_id)).fetchone()[0]
    failures, items = 0, []
    lines, _ = log.read_from(layout.state_log_file(project), 0, 0)
    for line in lines:
        if line["action"] != "check.failed" or line["run_id"] != run_id:
            continue
        failures += 1
        step = line["target"]["id"].partition("/")[2]
        violations = line["detail"].get("violations") or [{"kind": "error", "field": "", "message": line["detail"].get("message", "")}]
        items += [{"rule": f"{step}: {violation.get('kind', 'error')}", "field": violation.get("field") or "",
                   "message": violation.get("message", "")} for violation in violations]
    return {"passed": passed, "failed": failures, "items": items}


def ratio(part: int, whole: int) -> dict:
    """비율 한 칸. 계산기와 같은 수 규칙(부록 L): 분수로 나누고 `share` 자릿수로 반올림한다. 분모가 0 이면 null 이다."""
    return {"count": part, "total": whole, "rate": numbers.rounded(Fraction(part, whole), "share") if whole else None}


def trust(project: str, *, now: datetime | None = None) -> dict:
    """신뢰 지표(부록 L): 계약 통과율(최근 30일), 증거 비율(유효 버전). 분모가 0 이면 비율은 null 이다."""
    since = ((now or datetime.now(timezone.utc)) - timedelta(days=WINDOW_DAYS)).isoformat(timespec="milliseconds")
    with Workspace(project).read() as db:
        judged = db.execute(
            "SELECT s.status, s.attempt FROM step_result s JOIN run r ON r.project_id=s.project_id AND r.id=s.run_id"
            " WHERE s.project_id=? AND s.type='judge' AND r.playbook_id!='custom.run'"
            " AND s.status IN ('succeeded', 'failed') AND r.started_at >= ?",
            (project, since)).fetchall()  # 결과가 난 단계만 센다(돌고 있는 단계와 건너뛴 단계는 뺀다)
    first_try = sum(1 for row in judged if row["status"] == "succeeded" and row["attempt"] == 1)
    facts = [fact for _, data in _research(Workspace(project)) for fact in data["facts"]]
    levels = store.levels_of(project, {evidence_id for fact in facts for evidence_id in fact["evidence_ids"]})
    verified = sum(1 for fact in facts if fact["evidence_ids"] and all(
        _ORDER.index(levels.get(evidence_id, "L0")) >= _VERIFIED for evidence_id in fact["evidence_ids"]))

    return {"window_days": WINDOW_DAYS, "contract_pass_rate": ratio(first_try, len(judged)),
            "evidence_ratio": ratio(verified, len(facts)), "unmeasured": media_plan.unmeasured(project)}
