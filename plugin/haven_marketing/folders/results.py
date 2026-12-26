"""한 번의 읽기에서 각 판이 실제로 어디까지 갔는지 정한다."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .. import enums, exports
from ..calc.evidence import literal_text
from ..evidence import store as evidence
from ..roster import load_roster
from ..state import artifacts, layout, log, reviews
from ..state.workspace import StateError, Workspace


def _label(item, last):
    review = item["review"]
    if item["approved_by"] == "user":
        return "승인됨", item["resolved_at"]
    if review:
        if review["status"] == "open":
            return "검수 중", None
        if review["outcome"] == "returned":
            return "다시 요청", None
        if review["status"] == "cancelled":
            return "검수 취소", None
    if item["decision"] == "rejected":
        return "수정 요청", None
    if item["status"] == "in_review":
        return "승인 대기", None
    if (not enums.is_gate_type(item["type"]) and item["status"] in {"checked", "superseded"}
            and item["run_status"] == "succeeded" and item["version"] == last):
        return "완료", item["ended_at"]
    return enums.LABELS[item["status"]], None


def list_results(meta):
    project = meta["slug"]
    with Workspace(project).read() as db:
        db.execute("BEGIN")
        items = [dict(row) for row in db.execute("""
            SELECT v.*, a.type, a.title, r.agent, r.status run_status, r.playbook_id, r.ended_at,
                   CASE WHEN r.playbook_id='custom.run' THEN r.args_json END task_json,
                   c.status decision, c.resolved_at
            FROM artifact_version v
            JOIN artifact a ON a.project_id=v.project_id AND a.id=v.artifact_id
            LEFT JOIN run r ON r.project_id=v.project_id AND r.id=v.run_id
            LEFT JOIN approval c ON c.rowid=(
                SELECT MAX(rowid) FROM approval WHERE project_id=v.project_id
                    AND artifact_id=v.artifact_id AND version=v.version)
            WHERE v.project_id=? ORDER BY v.rowid
        """, (project,))]
        history = {rid: reviews.of_run(db, project, rid) for rid in {item["run_id"] for item in items} if rid}
    makers = {}
    if any(not item["run_id"] for item in items):
        # 실행 없이 직접 저장된 옛 판에는 생성 줄에만 프로필이 있다.
        lines, _ = log.read_from(layout.state_log_file(project), 0, 0)
        makers = {(line["target"]["id"], line["target"]["version"]): line["agent"]
                  for line in lines if line["action"] == "artifact.version_created"}
    names = {key: agent.display_name for agent in load_roster().agents for key in (agent.id, agent.profile)}
    zone = project_zone(meta)
    last = {(v["run_id"], v["artifact_id"]): v["version"] for v in items}
    items = [item for item in items if item["type"] in enums.values("artifact_type")]
    for item in items:
        if item["task_json"]:
            item["title"] = json.loads(item["task_json"])["task"]
        rid, aid, version = item["run_id"], item["artifact_id"], item["version"]
        item["review"] = reviews.summary(history.get(rid, []), aid, version, redo_open=False)["current"]
        item["maker"] = names.get(item["agent"] or makers.get((aid, version)), "기록 없음")
        item["label"], when = _label(item, last[rid, aid])
        item["confirmed"] = when is not None
        item["date"] = datetime.fromisoformat(when or item["created_at"]).astimezone(zone).date().isoformat()
        if item["review"]:
            closed = item["review"]["closed_at"]
            item["review_time"] = local_time(meta, closed) if closed else None
    _protect_sources(project, items, zone)
    return items


def project_zone(meta):
    try:
        return ZoneInfo(meta["timezone"])
    except (ValueError, ZoneInfoNotFoundError):
        return ZoneInfo("UTC")


def local_time(meta, stamp):
    return datetime.fromisoformat(stamp).astimezone(project_zone(meta)).strftime("%Y-%m-%d %H:%M %Z")


def _protect_sources(project, items, zone):
    # 미확정 조사도 질문이 제목으로 옮겨져 목차에 실릴 수 있다.
    research = [item for item in items if item["type"] == "research"]
    custom = [item for item in items if item["type"] == "custom_result" and item["confirmed"]]
    if not research and not custom:
        return
    quotes = set()
    by_version = {}
    sources = {}
    for source in evidence.list_all(project):
        date = datetime.fromisoformat(source["captured_at"]).astimezone(zone).date()
        sources[source["id"]] = f"{source['title'] or '제목 없음'} · {source['source_uri']} · 읽은 날 {date}"
    for item in research:
        data = artifacts.read_data(project, "research", item)
        raw = set()
        item["data"] = exports.without_sensitive(project, data, withheld=raw)
        by_version[item["content_hash"]] = raw
        quotes.update(literal_text(quote) for quote in raw)

    for item in custom:
        try:
            data = artifacts.read_data(project, "custom_result", item)
            basis = json.loads(item["deps_hash_map"])
            materials = {quote for digest in basis.values() for quote in by_version.get(digest, ())}
            private = set()
            item["data"] = exports.without_sensitive(project, data, custom_result=True, withheld=private,
                                                     material_quotes=materials)
            review = item["review"]
            if review and review["comment"] and (private or exports.login_fragments([review["comment"]], materials)):
                review["comment"] = "로그인 출처가 있어 검수 의견은 앱에서 확인해 주세요."
        except exports.UnreadableLoginSource as error:
            item["confirmed"] = False
            item["copy_error"] = error
        except (KeyError, TypeError, ValueError, OSError, StateError):
            item["confirmed"] = False
            item["copy_error"] = StateError("내 작업 결과를 읽지 못했습니다. 해당 판을 확인해 주세요.")

    for item in items:
        if item["type"] != "custom_result":
            item["title"] = exports.redact_quotes(item["title"], quotes)
        if "data" in item:
            item["data"] = exports.redact_quotes(item["data"], quotes, sources)
        review = item["review"]
        if review and review["comment"] and exports.redact_quotes(review["comment"], quotes) != review["comment"]:
            review["comment"] = "로그인 세션으로 읽은 인용구가 들어 있어 사본에 적지 않는다. 앱에서 본다"
