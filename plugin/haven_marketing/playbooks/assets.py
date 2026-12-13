"""원본 선택 → 템플릿 합성 또는 완성본 가져오기 → 품질 검사와 저장 → 묶음 승인."""
from __future__ import annotations

from ..calc import CalcError
from ..contracts import artifact_types, asset
from ..evidence import store as evidence
from ..runner.playbook import StepFailed
from ..state import hashing, images, machine, versions
from . import find, upstream


def _load(context):
    contract_versions = context.contracts.versions()
    if "source_ids" in context.args:
        return {"contract_versions": contract_versions,
                "items": [{"source_id": digest, "template_id": None} for digest in context.args["source_ids"]]}
    if not contract_versions["brand_kit"]["project"]:
        raise StepFailed("프로젝트 브랜드 키트를 먼저 저장한다")
    item = upstream.pick(context, "creative_brief", "creative_brief_id", approved=False)
    if item["stale"]:
        raise StepFailed("근거가 낡은 소재 브리프다")
    brief = versions.read_data(context.workspace, item["artifact_id"], item["version"])
    copy = versions.get(context.workspace, brief["copy_id"])
    plan = versions.get(context.workspace, brief["plan_id"])
    if any(v["archived"] or v["stale"] for v in (copy, plan)):
        raise StepFailed("소재의 카피와 기획을 다시 확인한다")
    parents = (item, copy, plan)
    basis = {v["artifact_id"] + "#": v["content_hash"] for v in parents}
    data = versions.read_data(context.workspace, brief["copy_id"], copy["version"])
    return {"creative_brief_id": item["artifact_id"], "brief": brief, "copy": data, "basis": basis,
            "contract_versions": contract_versions, "versions": {v["artifact_id"]: v["version"] for v in parents},
            "items": [{"source_id": context.args["source_id"], "template_id": t} for t in brief["template_ids"]]}


def _sources(context):
    loaded = _load(context)
    for item in loaded["items"]:
        images.read_source(context.project, item["source_id"])
    return loaded


def _save_inputs(context):
    loaded = _sources(context)
    # 수정 요청으로 같은 인자를 다시 제출해도 이전 checked 버전의 카드를 재사용하지 않는다.
    status = [versions.get(context.workspace, item["artifact_id"], item["version"])["status"]
              for item in (context.previous or {}).get("items", [])]
    return loaded, status


def _save(context):
    loaded = context.outputs["load"]
    brief = loaded.get("brief", {})
    links = {k: brief.get(k) for k in ("plan_id", "brief_id", "copy_id", "hypothesis_id")}
    links["creative_brief_id"] = loaded.get("creative_brief_id")
    basis = loaded.get("basis", {})
    name = "asset.compose" if brief else "asset.import"
    previous = (context.previous or {}).get("items", [])
    if previous and len(previous) != len(loaded["items"]):
        raise StepFailed("수정할 때는 기존 묶음의 순서와 수량을 유지한다")
    saved = []
    with context.workspace.write(context.ctx) as tx:
        context = context.in_tx(tx)
        current = _sources(context)
        if current["contract_versions"] != loaded.get("contract_versions"):
            raise StepFailed("소재 선택 후 계약이 바뀌었다. 처음부터 다시 실행한다")
        if loaded != current:
            raise StepFailed("소재 브리프가 바뀌었다")
        if brief:
            # 글꼴·배치 검사에 앞서 작성 후 바뀐 금지어와 증거부터 확인한다.
            artifact_types.check("copy", loaded["copy"], context.contracts,
                                 evidence=lambda eid: evidence.for_check(tx.db, tx.project, eid))
        for i, item in enumerate(loaded["items"]):
            try:
                raw, report = asset.pixels(context.contracts, item["source_id"], item["template_id"], loaded.get("copy"))
            except CalcError as error:
                raise StepFailed(str(error)) from error
            if not report["ok"]:
                raise artifact_types.ContractViolation(report["violations"])
            data = {"schema_version": 1, "playbook_version": name + "@" + find(name).version,
                    **links, **item, "qa": report, "attachments": {"image.png": hashing.sha256_hex(raw)}}
            old = previous[i] if i < len(previous) else None
            if old and versions.get(context.workspace, old["artifact_id"], old["version"])["status"] == "approved":
                prior = versions.read_data(context.workspace, old["artifact_id"], old["version"])
                if any(prior[key] != data[key] for key in ("source_id", "template_id")):
                    raise StepFailed("이미 승인한 소재의 원본과 템플릿은 유지한다")
                saved.append(old)
                continue
            result = versions.save_draft(context.workspace, context.ctx, artifact_type="asset", data=data, title=find(name).title,
                                         deps=list(basis), basis=basis, fixed=("creative_code",),
                                         expected_version=old["version"] + 1 if old else 1,
                                         origin_kind="generated" if brief else "imported", attachments={"image.png": raw},
                                         artifact_id=old["artifact_id"] if old else None, _tx=tx)
            machine.move_version(tx, result["artifact_id"], result["version"], "checks_passed")
            saved.append({"artifact_id": result["artifact_id"], "version": result["version"]})
        # 전역 계약은 프로젝트 잠금과 별도로 바뀔 수 있다. 합성 중 달라졌으면 묶음 전체를 되돌린다.
        if context.contracts.versions() != loaded["contract_versions"]:
            raise StepFailed("소재 합성 중 계약이 바뀌었다. 처음부터 다시 실행한다")
    return {"items": saved}


STEPS = {
    "load": {"run": _load, "reads": _sources},
    "save": {"run": _save, "reads": _save_inputs},
    "approve": {"cards": lambda c: [(item["artifact_id"], item["version"]) for item in c.outputs["save"]["items"]]},
}
