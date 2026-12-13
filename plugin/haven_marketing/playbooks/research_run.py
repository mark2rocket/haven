"""`research.run` (부록 C.5): 브리프를 읽어 두고, 리서처가 조사 질문을 정하고, 출처를 읽어 증거로 남기고, 사실마다 인용구를 붙인다.
코드가 인용구를 스냅샷과 대조해 통과한 것만 "확인된 사실"로 저장한다. 통과하지 못한 것은 "미확인"으로 내려간다(PRD §7.1).

게이트가 없다. 검사를 통과한 버전이 곧 유효 버전이고 "완료·안 읽음"에 나타난다.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..browser import research, urls
from ..evidence import store as evidence
from ..runner.playbook import StepContext, Transient
from ..state import projects, versions
from . import catalog
from .tracking_build import approved_brief

SCHEMA_VERSION = 1
MAX_QUESTIONS = 7
MAX_URLS = 8
MAX_SOURCE_CHARS = 8000  # judge 입력에 싣는 출처 하나의 글. 전체는 haven_read 로 읽는다
_RESEARCH_SCHEMA = Path(__file__).resolve().parent.parent / "contracts" / "artifact_schemas" / "research.schema.json"


def _entry() -> dict:
    return next(entry for entry in catalog() if entry["id"] == "research.run")


# ---- load: 따를 브리프 ----

BRIEF_FIELDS = ("/goal",)  # 리서치가 근거로 기록하는 브리프 필드(부록 C.5)


def _load(context: StepContext) -> dict:
    """브리프를 읽고 그때의 해시를 남긴다. 저장할 때 이 해시가 근거다: 조사하는 동안 목표가 바뀌면 저장하지 않는다(부록 D)."""
    brief = approved_brief(context)
    data, basis = versions.read_fields(context.workspace, brief["id"], brief["effective_version"], BRIEF_FIELDS)
    return {"brief_id": brief["id"], "brief_version": brief["effective_version"], "basis": basis,
            "brief": {"title": brief["title"], "goal": data.get("goal"), "period": data.get("period"),
                      "constraints": data.get("constraints")}}


# ---- scope: 조사 질문과 먼저 읽을 출처 ----


def _scope_inputs(context: StepContext) -> dict:
    meta = projects.load(context.project)
    current = None
    if context.args.get("artifact_id"):
        current = {"questions": versions.read_data(context.workspace, context.args["artifact_id"]).get("questions")}
    return {"request": context.args["request"], "urls": context.args.get("urls", []),
            "project": {key: meta[key] for key in ("name", "market")}, "brief": context.outputs["load"]["brief"],
            "current": current}


def _scope_schema(context: StepContext) -> dict:
    return {"type": "object", "required": ["questions", "urls"], "additionalProperties": False, "properties": {
        "questions": {"type": "array", "minItems": 1, "maxItems": MAX_QUESTIONS, "items": {"type": "string", "minLength": 1},
                      "description": "확정한 조사 질문"},
        "urls": {"type": "array", "maxItems": MAX_URLS, "uniqueItems": True, "items": {"type": "string"},
                 "description": "먼저 읽을 출처의 http(s) 주소. 모르면 빈 목록"}}}


def _scope_check(context: StepContext, result: dict) -> list[dict]:
    """주소 모양만 본다. 차단 도메인은 읽는 단계가 건너뛰고 로그에 남긴다."""
    found = []
    for index, url in enumerate(result["urls"]):
        try:
            urls.host_of(url)
        except urls.UrlBlocked as blocked:
            found.append({"field": f"/urls/{index}", "kind": "url", "message": str(blocked)})
    return found


# ---- fetch: 출처 읽기(call) ----


def _fetch(context: StepContext) -> dict:
    """정해 둔 출처를 리서치 도구와 같은 길로 읽는다. 권한은 이 플레이북의 담당(리서처)의 것으로, 부를 때마다 확인한다."""
    wanted = list(dict.fromkeys([*context.args.get("urls", []), *context.outputs["scope"]["urls"]]))[:MAX_URLS]
    sources, skipped = [], []
    for url in wanted:
        try:
            page = research.open_page(context.project, url, context.ctx, agent=_entry()["agent"])
        except research.Refused as refused:
            if refused.reason in ("no_access", "not_yet"):  # 사용자가 권한을 주고 다시 시켜야 한다
                raise Transient(str(refused)) from refused
            skipped.append({"url": url, "reason": refused.reason, "message": str(refused)})  # 막힌 주소는 건너뛴다(로그에 남았다)
            continue
        except research.ConnectorDown as down:
            raise Transient(str(down)) from down
        sources.append({key: page.get(key) for key in ("evidence_id", "url", "level", "via", "sensitive", "fallback", "error")})
    return {"sources": sources, "skipped": skipped}


# ---- extract: 사실·추론·미확인 ----


def _extract_inputs(context: StepContext) -> dict:
    fetched = context.outputs.get("fetch") or {"sources": [], "skipped": []}  # 건너뛴 단계의 출력은 없다
    sources = []
    for source in fetched["sources"]:
        found = evidence.get(context.project, source["evidence_id"])
        text = found["text"] or ""
        sources.append({
            "evidence_id": found["id"], "url": found["source_uri"], "level": found["level"], "error": found["meta"].get("error"),
            "truncated": len(text) > MAX_SOURCE_CHARS,
            "content": evidence.untrusted(found["meta"].get("final_url") or found["source_uri"], title=found["title"],
                                          text=text[:MAX_SOURCE_CHARS], links=found["meta"].get("links", [])[:40]),
        })
    return {"request": context.args["request"], "project": context.project, "questions": context.outputs["scope"]["questions"],
            "sources": sources, "skipped": fetched["skipped"]}


def _extract_schema(context: StepContext) -> dict:
    """리서치 스키마에서 에이전트가 채울 부분. 미확인 항목의 `demoted` 는 코드가 붙인다."""
    packaged = json.loads(_RESEARCH_SCHEMA.read_text(encoding="utf-8"))["properties"]
    open_item = packaged["open_questions"]["items"]
    return {"type": "object", "required": ["facts", "inferences", "open_questions"], "additionalProperties": False, "properties": {
        "summary": packaged["summary"], "facts": packaged["facts"], "inferences": packaged["inferences"],
        "open_questions": {"type": "array", "items": {
            "type": "object", "required": ["id", "text"], "additionalProperties": False,
            "properties": {key: open_item["properties"][key] for key in ("id", "text")}}}}}


def _extract_check(context: StepContext, result: dict) -> list[dict]:
    """모양만 본다: ID 가 겹치지 않고, 추론이 가리킨 사실과 사실이 가리킨 증거가 있다. 인용구는 다음 단계가 대조한다."""
    found, seen = [], set()
    for group in ("facts", "inferences", "open_questions"):
        for index, item in enumerate(result[group]):
            if item["id"] in seen:
                found.append({"field": f"/{group}/{index}/id", "kind": "duplicate", "message": f"항목 ID가 겹친다: {item['id']}"})
            seen.add(item["id"])
    cited = {evidence_id for fact in result["facts"] for evidence_id in fact["evidence_ids"]}
    known = evidence.levels_of(context.project, cited)
    for index, fact in enumerate(result["facts"]):
        for position, evidence_id in enumerate(fact["evidence_ids"]):
            if evidence_id not in known:
                found.append({"field": f"/facts/{index}/evidence_ids/{position}", "kind": "evidence_missing",
                              "message": f"없는 증거다: {evidence_id}. haven_research_open 이 돌려준 evidence_id 를 쓴다"})
    facts = {fact["id"] for fact in result["facts"]}
    for index, inference in enumerate(result["inferences"]):
        for position, fact_id in enumerate(inference["fact_ids"]):
            if fact_id not in facts:
                found.append({"field": f"/inferences/{index}/fact_ids/{position}", "kind": "fact_missing",
                              "message": f"facts 에 없는 ID다: {fact_id}"})
    return found


# ---- verify: 인용구 대조와 강등 ----


def _verify(context: StepContext) -> dict:
    """사실마다 인용구와 수치를 가리킨 증거 각각의 스냅샷과 대조한다(`evidence.match`). 통과하면 그 증거가 L2 가 된다.
    통과하지 못한 사실과, 그 사실에 기댄 추론은 미확인으로 내린다."""
    draft = context.outputs["extract"]
    facts, demoted = [], []
    for fact in draft["facts"]:
        reasons = [f"{violation['message']} (증거 {evidence_id})" for evidence_id in fact["evidence_ids"]
                   for violation in evidence.match_claim(context.project, context.ctx, evidence_id, fact["quote"], fact["text"])["violations"]]
        if reasons:
            demoted.append({**fact, "demoted": {"from": "fact", "reasons": reasons}})
        else:
            facts.append(fact)
    kept = {fact["id"] for fact in facts}
    inferences = []
    for inference in draft["inferences"]:
        lost = [fact_id for fact_id in inference["fact_ids"] if fact_id not in kept]
        if lost:
            demoted.append({"id": inference["id"], "text": inference["text"], "demoted": {
                "from": "inference", "reasons": [f"근거 사실 {fact_id} 가 미확인으로 내려갔다" for fact_id in lost]}})
        else:
            inferences.append(inference)
    return {"facts": facts, "inferences": inferences, "open_questions": [*draft["open_questions"], *demoted],
            "demoted": [item["id"] for item in demoted]}


# ---- save ----


def _view(data: dict) -> str:
    lines = ["# 조사 질문", *[f"- {question}" for question in data["questions"]], "", "# 확인된 사실"]
    lines += [f"- {fact['text']} {' '.join(f'[E:{evidence_id}]' for evidence_id in fact['evidence_ids'])}\n  > {fact['quote']}"
              for fact in data["facts"]] or ["- (없음)"]
    lines += ["", "# 추론", *([f"- {item['text']} (근거: {', '.join(item['fact_ids'])})" for item in data["inferences"]] or ["- (없음)"])]
    lines += ["", "# 미확인", *([f"- {item['text']}" for item in data["open_questions"]] or ["- (없음)"])]
    return "\n".join(lines) + "\n"


def _save(context: StepContext) -> dict:
    scope, draft, verified = context.outputs["scope"], context.outputs["extract"], context.outputs["verify"]
    loaded = context.outputs["load"]
    data = {"schema_version": SCHEMA_VERSION, "playbook_version": f"research.run@{_entry()['version']}", "brief_id": loaded["brief_id"],
            "questions": scope["questions"], "summary": draft.get("summary"), "facts": verified["facts"],
            "inferences": verified["inferences"], "open_questions": verified["open_questions"]}
    # 수정 요청·재시도로 다시 도는 저장은 이 실행이 앞서 만든 산출물의 새 버전이다.
    artifact_id = context.args.get("artifact_id") or (context.previous or {}).get("artifact_id")
    saved = versions.save_draft(context.workspace, context.ctx, artifact_type="research",
                                title=context.args.get("title") or scope["questions"][0][:80], artifact_id=artifact_id, data=data,
                                deps=list(loaded["basis"]), basis=loaded["basis"], view_md=_view(data))
    versions.mark_checked(context.workspace, context.ctx, saved["artifact_id"], saved["version"])
    return {"artifact_id": saved["artifact_id"], "version": saved["version"], "facts": len(data["facts"]),
            "inferences": len(data["inferences"]), "open_questions": len(data["open_questions"]), "demoted": verified["demoted"]}


STEPS = {
    "load": {"run": _load, "reads": approved_brief},
    "scope": {"inputs": _scope_inputs, "schema": _scope_schema, "check": _scope_check},
    "fetch": {"run": _fetch},
    "extract": {"inputs": _extract_inputs, "schema": _extract_schema, "check": _extract_check},
    "verify": {"run": _verify},
    "save": {"run": _save, "reads": approved_brief},
}
