"""프로젝트 잠금 안의 소재 코드 배정과 원본·카피·이미지 재대조."""
from __future__ import annotations

from ..calc import CalcError, image
from ..playbooks import FIXED
from ..state import artifacts, hashing, images
from ..state.workspace import StateError
from . import rules
from .content import ID, META, TEXT, check_copy, parent, record

DIGEST = {"type": "string", "pattern": "^[a-f0-9]{64}$", "maxLength": 64}
OPTIONAL_ID = {"anyOf": [ID, {"type": "null"}]}
SCHEMA = record(**META, creative_code=ID, source_id=DIGEST, brief_id=OPTIONAL_ID, plan_id=OPTIONAL_ID,
                hypothesis_id={"anyOf": [TEXT, {"type": "null"}]}, copy_id=OPTIONAL_ID, creative_brief_id=OPTIONAL_ID,
                template_id={"enum": [None, *FIXED["template_id"]]}, qa=image.REPORT,
                attachments=record(**{"image.png": DIGEST}))


def assign(tx, contracts, data, artifact_id, origin):
    naming = contracts.get("naming_rules")
    rule = naming["creative_code"]
    if artifact_id is not None:
        existing = artifacts.artifact_row(tx.db, tx.project, artifact_id)
        if not existing or existing["type"] != "asset" or existing["origin_kind"] != origin or existing["archived"]:
            raise StateError("기존 소재와 버전의 종류가 다르거나 보관된 소재다")
    else:
        used = {row["id"] for row in tx.db.execute("SELECT id FROM artifact WHERE project_id=?", (tx.project,))}
        for n in range(1, 10 ** rule["digits"]):
            artifact_id = rule["prefix"] + str(n).zfill(rule["digits"])
            if artifact_id not in used:
                break
        else:
            raise StateError("소재 코드를 모두 썼다. 네이밍 계약을 확인한다")
    if not rules.is_creative_code(artifact_id, naming) or rules.naming_token_problem(artifact_id, naming):
        raise StateError("소재 코드가 네이밍 계약과 맞지 않는다")
    if data.get("creative_code", artifact_id) != artifact_id or (origin == "imported") != (data.get("template_id") is None):
        raise StateError("소재 코드나 출처가 일치하지 않는다")
    return artifact_id


def pixels(contracts, source_id, template, copy):
    raw = images.read_source(contracts.project, source_id)
    layers = None
    if template:
        if not contracts.versions()["brand_kit"]["project"]:
            raise StateError("프로젝트 브랜드 키트를 먼저 저장한다")
        selected = copy["variants"][copy["selected"]]
        if "sections" in selected:
            raise StateError("한 줄 후킹과 본문이 있는 광고 카피 또는 게시글을 선택한다")
        layers = {"template_id": template, "hook": selected["hook"]["text"], "body": selected["body"]["text"]}
        raw = image.render(raw, contracts, layers)
    return raw, image.inspect(raw, contracts, layers)


def check_asset(data, check):
    template = data["template_id"]
    keys = ("brief_id", "plan_id", "hypothesis_id", "copy_id")
    copy = None
    if template:
        if not data["copy_id"] or not data["creative_brief_id"]:
            check.fail("/copy_id", None, "missing", "카피와 소재 브리프가 필요하다", [])
            return
        brief = parent(check, data, "creative_brief_id", "creative_brief")
        copy = parent(check, data, "copy_id", "copy")
        if not brief or not copy:
            return
        if template not in brief["template_ids"] or any(data[k] != brief[k] for k in keys) or brief["selected"] != copy["selected"]:
            check.fail("/template_id", template, "link_mismatch", "소재 브리프와 일치하지 않는다", brief["template_ids"])
        if any(copy[k] != data[k] for k in ("plan_id", "brief_id", "hypothesis_id")):
            check.fail("/copy_id", data["copy_id"], "link_mismatch", "카피와 기획의 연결이 다르다", [])
        check_copy(copy, check)
    elif any(data[k] is not None for k in (*keys, "creative_brief_id")):
        check.fail("/brief_id", data["brief_id"], "link_mismatch", "가져온 소재에 임의의 연결을 넣을 수 없다", [])
    try:
        raw, report = pixels(check.contracts, data["source_id"], template, copy)
    except CalcError as error:
        raise StateError(str(error)) from error
    check.violations.extend(report["violations"])
    if report != data["qa"] or hashing.sha256_hex(raw) != data["attachments"]["image.png"]:
        check.fail("/qa", None, "qa_mismatch", "원본에서 다시 만든 이미지나 검사 결과와 다르다", [])


def warnings(data):
    from .artifact_types import warning
    if data["template_id"]:
        return [warning("/qa", "manual_review", "합성한 문구와 별도로 배경 사진 속 문구·로고와 세이프존을 직접 확인한다")]
    return [warning("/qa", "manual_review", "가져온 이미지의 문구, 글자 넘침, 로고 위치와 세이프존은 직접 확인한다")]
