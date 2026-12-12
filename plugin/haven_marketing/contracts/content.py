"""고정 단계와 저장 검사가 공유하는 콘텐츠 섹션과 연결 규칙."""
from __future__ import annotations

from ..playbooks import FIXED
from ..state import hashing
from ..state.workspace import StateError, Workspace


def record(**fields) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(fields), "properties": fields}


TEXT = {"type": "string", "pattern": r"\S", "maxLength": 1000}
ID = {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,63}$"}
META = dict(schema_version={"const": 1}, playbook_version=TEXT, contract_versions={"type": "object"})
ANGLE = {"enum": FIXED["angle_type"]}
SCORE = {"enum": [1, 2, 3, 4, 5]}
ANGLES = record(candidates={"type": "array", "minItems": 5, "maxItems": 5, "items": record(angle_type=ANGLE, idea=TEXT)})
SCORES = record(scores={"type": "array", "minItems": 5, "maxItems": 5,
                        "items": record(fit=SCORE, feasibility=SCORE, reason=TEXT)})
OUTLINE = record(purpose=TEXT, target=TEXT, message_id=TEXT, hypothesis_id=TEXT, format={"enum": FIXED["copy_format"]},
                 stages={"type": "array", "minItems": 1, "maxItems": 12, "items": TEXT, "uniqueItems": True}, metric=TEXT)
PLAN = record(**META, brief_id=ID, strategy_id=ID, **ANGLES["properties"], **SCORES["properties"],
              angle_type=ANGLE, **OUTLINE["properties"], channel=TEXT, placement=TEXT, cta=TEXT)


def parent(check, data, key, kind):
    """저장 시점의 유효 버전을 다시 읽는다. 보관·낡음·파일 변조도 참조 실패다."""
    from ..state import versions
    workspace = Workspace(check.contracts.project)
    try:
        item = versions.get(workspace, data[key])
        if item["type"] == kind and not item["archived"] and not item["stale"]:
            found = versions.read_data(workspace, data[key], item["version"])
            if hashing.json_hash(found) == item["content_hash"]:
                return found
    except (StateError, OSError, ValueError):
        pass
    check.fail("/" + key, data[key], "upstream", f"유효한 {kind} 원본을 확인할 수 없다", [])


def check_plan(data, check):
    kinds = [item["angle_type"] for item in data["candidates"]]
    if len(set(kinds)) != len(kinds) or data["angle_type"] not in kinds:
        check.fail("/candidates", kinds, "angles", "서로 다른 다섯 후보 중 하나를 고른다", FIXED["angle_type"])
    strategy = parent(check, data, "strategy_id", "strategy")
    if not strategy:
        return
    parent(check, data, "brief_id", "brief")
    if strategy["brief_id"] != data["brief_id"]:
        check.fail("/brief_id", data["brief_id"], "link_mismatch", "전략과 브리프가 다르다", [strategy["brief_id"]])
    messages = {item["id"]: item for item in strategy["messages"]}
    hypotheses = [item["id"] for item in strategy["hypotheses"]]
    if data["hypothesis_id"] not in hypotheses:
        check.fail("/hypothesis_id", data["hypothesis_id"], "missing", "전략에 없는 가설이다", hypotheses)
    message = messages.get(data["message_id"])
    if not message or any(message[key] != data[key] for key in ("channel", "placement", "cta")):
        check.fail("/message_id", data["message_id"], "link_mismatch", "전략의 메시지와 일치하지 않는다", list(messages))
    check.vocab("/channel", data["channel"], "channel_vocab", "channels")
    check.vocab("/placement", data["placement"], "channel_vocab", "placements", data["channel"])
    check.vocab("/cta", data["cta"], "channel_vocab", "cta")


def copy_schema(contracts):
    from ..calc import copy
    return record(**META, plan_id=ID, brief_id=ID, hypothesis_id=TEXT, frame={"enum": FIXED["copy_frame"]},
                  excluded={"type": "array", "maxItems": 9, "items": record(
                      index={"type": "integer", "minimum": 0, "maximum": 9},
                      fields={"type": "array", "minItems": 1, "items": TEXT}, reason={"const": "evidence"})},
                  **copy.INPUT["properties"], selected={"type": "integer", "minimum": 0}, qa=copy.OUTPUT)


def check_copy(data, check):
    from ..calc import copy
    plan = parent(check, data, "plan_id", "content_plan")
    if not plan:
        return
    for key in ("brief_id", "hypothesis_id", "channel", "placement", "format"):
        if data[key] != plan[key]:
            check.fail("/" + key, data[key], "link_mismatch", "기획과 다른 값이다", [plan[key]])
    check.vocab("/channel", data["channel"], "channel_vocab", "channels")
    check.vocab("/placement", data["placement"], "channel_vocab", "placements", data["channel"])
    qa = copy.qa(data, check.contracts)
    check.violations.extend(qa["violations"])
    if qa != data["qa"]:
        check.fail("/qa", None, "qa_mismatch", "카피 검사 결과가 다르다", [])
    if data["selected"] >= len(data["variants"]) or type(data["selected"]) is not int:
        check.fail("/selected", data["selected"], "selection", "선택한 변형이 없다", [])
    for i, item in enumerate(data["variants"]):
        if "sections" in item:
            if [s["heading"]["text"] for s in item["sections"]] != plan["stages"]:
                check.fail(f"/variants/{i}/sections", None, "outline", "기획의 구성 순서와 다르다", plan["stages"])
        else:
            check.vocab(f"/variants/{i}/cta", item["cta"]["code"], "channel_vocab", "cta")
            if item["cta"]["code"] != plan["cta"]:
                check.fail(f"/variants/{i}/cta", item["cta"]["code"], "link_mismatch", "기획의 CTA와 다르다", [plan["cta"]])
        for key in copy.missing_sources(item, check.contracts.get("channel_vocab"), check.evidence):
            check.fail(f"/variants/{i}/{key}/evidence_ids", None, "evidence", "온전한 L2 이상 증거가 필요하다", [])


DIRECTION = record(visual_direction=TEXT, source_requirements=TEXT,
                   forbidden={"type": "array", "minItems": 1, "items": TEXT})
TEMPLATES = record(template_ids={"type": "array", "minItems": 1, "uniqueItems": True,
                                 "items": {"enum": FIXED["template_id"]}})
BRIEF = record(**META, plan_id=ID, copy_id=ID, brief_id=ID, hypothesis_id=TEXT, selected={"type": "integer"},
               **DIRECTION["properties"], **TEMPLATES["properties"])


def check_brief(data, check):
    plan = parent(check, data, "plan_id", "content_plan")
    copy = parent(check, data, "copy_id", "copy")
    if not plan or not copy:
        return
    if any(copy[k] != data[k] for k in ("plan_id", "brief_id", "hypothesis_id", "selected")):
        check.fail("/copy_id", data["copy_id"], "link_mismatch", "같은 기획의 선택 카피가 아니다", [])
