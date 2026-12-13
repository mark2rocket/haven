"""`tracking.build` (부록 C.5): 승인된 브리프 아래에 네이밍 표와 UTM 표를 만든다. 전부 코드 단계다(모델을 부르지 않는다).

인자의 줄마다 이름을 조합하고, 랜딩 주소가 있는 줄은 UTM 을 만든다. 규칙 검사를 통과한 것만 저장하고 사람이 승인한다.
"""
from __future__ import annotations

from .. import calc
from ..runner.playbook import StepContext, StepFailed
from ..state import hashing, images, versions
from ..state.workspace import Workspace
from . import catalog

SCHEMA_VERSION = 1
# 추적 표가 브리프에서 읽는 필드. 이 필드가 바뀌면 대기 카드가 drifted 가 된다(부록 C.3).
BRIEF_FIELDS = ("/goal", "/period")
_UTM_KEYS = ("landing_url", "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "creative_code")


def _playbook_version() -> str:
    return next(entry["version"] for entry in catalog() if entry["id"] == "tracking.build")


def _approved_briefs(workspace: Workspace) -> list[dict]:
    with workspace.read() as db:
        rows = db.execute(
            "SELECT a.id, a.title, a.effective_version, v.content_hash FROM artifact a JOIN artifact_version v"
            " ON v.project_id=a.project_id AND v.artifact_id=a.id AND v.version=a.effective_version"
            " WHERE a.project_id=? AND a.type='brief' AND a.archived=0 AND v.status='approved' ORDER BY a.created_at, a.id",
            (workspace.project,),
        ).fetchall()
    return [dict(row) for row in rows]


def approved_brief(context: StepContext) -> dict:
    """이 실행이 따르는 승인된 브리프: 인자 brief_id 가 가리킨 것, 없으면 하나뿐인 것."""
    briefs = _approved_briefs(context.workspace)
    wanted = context.args.get("brief_id")
    if wanted:
        found = next((brief for brief in briefs if brief["id"] == wanted), None)
        if found is None:
            raise StepFailed(f"승인된 브리프가 아니다: {wanted}")
        return found
    if len(briefs) != 1:
        raise StepFailed(f"승인된 브리프가 {len(briefs)}개다. 인자 brief_id 로 하나를 고른다: {', '.join(b['id'] for b in briefs)}")
    return briefs[0]


def _load(context: StepContext) -> dict:
    brief = approved_brief(context)
    if versions.get(context.workspace, brief["id"], brief["effective_version"])["stale"]:
        raise StepFailed("근거가 낡은 브리프다")
    data, basis = versions.read_fields(context.workspace, brief["id"], brief["effective_version"], BRIEF_FIELDS)
    return {"brief_id": brief["id"], "brief_version": brief["effective_version"], "brief_hash": brief["content_hash"],
            "title": brief["title"],
            "period": data.get("period"), "goal": data.get("goal"), "basis": basis}


def _linked(context, contracts=None):
    """M1의 독립 추적 표와, 승인된 소재를 연결하는 표를 구분한다."""
    assets = [v for v in versions.list_versions(context.workspace) if v["type"] == "asset"]
    active = {v["artifact_id"]: v for v in assets if v["effective"] and not v["archived"] and not v["stale"]}
    naming = (contracts or context.contracts).get("naming_rules")
    items, deps, sources = [], {}, {}
    for item in context.args["items"]:
        tokens = dict(item["tokens"])
        keys = [k for k in naming["levels"].get(item["level"], []) if naming["tokens"][k]["kind"] == "creative_code"]
        codes = {tokens[k] for k in keys if k in tokens}
        if item.get("creative_code"):
            codes.add(item["creative_code"])
        if not codes:
            items.append(item)
            continue
        if len(codes) != 1 or not keys:
            raise StepFailed("이름의 소재 코드와 연결 키가 일치해야 한다")
        code, = codes
        if assets:
            found = active.get(code)
            if not found or found["status"] != "approved":
                raise StepFailed(f"승인된 유효 소재가 아니다: {code}")
            data, _ = images.read_version(context.project, found)
            if data["brief_id"] and data["brief_id"] != context.outputs["load"]["brief_id"]:
                raise StepFailed(f"다른 브리프의 소재다: {code}")
            sources[code] = [found["version"], found["content_hash"]]
            deps[code + "#/attachments/image.png"] = hashing.field_hash(data, "/attachments/image.png")
        items.append({**item, "tokens": {**tokens, **dict.fromkeys(keys, code)}, "creative_code": code})
    return {"items": items, "assets": deps, "sources": sources}


def _compose(context: StepContext) -> dict:
    """줄마다 이름을 조합하고, 랜딩 주소가 있는 줄은 UTM 을 만든다.
    utm_campaign 은 캠페인 단계 줄의 이름, utm_content 는 소재 단계 줄의 이름이 기본값이다."""
    contracts = context.contracts
    contract_versions = contracts.versions()
    linked = _linked(context, contracts)
    items = linked["items"]
    composed = calc.run("naming.compose", {"items": [
        {"level": item["level"], "tokens": item["tokens"], **({"creative_code": item["creative_code"]} if item.get("creative_code") else {})}
        for item in items
    ]}, contracts)
    if composed["violations"]:
        raise StepFailed("이름을 조합할 수 없는 줄이 있다", composed["violations"])
    utm_items = []
    for item, row in zip(items, composed["rows"]):
        if not item.get("landing_url"):
            continue
        has_asset = linked["assets"] and item.get("creative_code")
        defaults = {"utm_campaign": row["name"] if item["level"] == "campaign" else None,
                    "utm_content": row["name"] if has_asset or item["level"] == "ad" else None}
        if has_asset and item.get("utm_content") not in (None, "", row["name"]):
            raise StepFailed("연결 소재의 utm_content는 소재 이름과 같아야 한다")
        utm_item = {key: item.get(key) or defaults.get(key) for key in _UTM_KEYS}
        if not utm_item["utm_source"] or not utm_item["utm_medium"]:
            raise StepFailed(f"랜딩 주소가 있는 줄에는 utm_source 와 utm_medium 이 있어야 한다: {row['name']}")
        utm_items.append({key: value for key, value in utm_item.items() if value is not None})
    built = calc.run("utm.build", {"items": utm_items}, contracts)
    return {"contract_versions": contract_versions, "assets": linked["assets"], "sources": linked["sources"],
            "naming_rows": composed["rows"], "utm_rows": built["rows"], "utm_violations": built["violations"]}


def _lint(context: StepContext) -> dict:
    composed = context.outputs["compose"]
    naming = calc.run("naming.lint", {"rows": composed["naming_rows"]}, context.contracts)
    utm = calc.run("utm.lint", {"rows": composed["utm_rows"]}, context.contracts)
    found = [{**violation, "table": "naming_table"} for violation in naming["violations"]]
    found += [{**violation, "table": "utm_table"} for violation in utm["violations"]]
    if found:
        raise StepFailed(f"규칙 위반 {len(found)}건", found)
    return {"naming_rows": len(composed["naming_rows"]), "utm_rows": len(composed["utm_rows"])}


def _existing(workspace: Workspace, artifact_type: str, brief_id: str) -> dict | None:
    """같은 브리프 아래에 이미 있는 표의 가장 최근 버전. 있으면 그 산출물의 새 버전으로 만든다(새 카드가 앞 카드를 대체한다)."""
    latest: dict[str, dict] = {}
    for item in versions.list_versions(workspace):
        if item["type"] == artifact_type and not item["archived"]:
            latest[item["artifact_id"]] = item
    for item in latest.values():
        data = versions.read_data(workspace, item["artifact_id"], item["version"])
        if data.get("brief_id") == brief_id:
            return {**item, "rows": data["rows"], "contract_versions": data["contract_versions"]}
    return None


def _save(context: StepContext) -> dict:
    loaded, composed = context.outputs["load"], context.outputs["compose"]
    used = composed.get("contract_versions")
    common = {"schema_version": SCHEMA_VERSION, "playbook_version": f"tracking.build@{_playbook_version()}",
              "brief_id": loaded["brief_id"]}
    tables = {"naming_table": ("네이밍 표", composed["naming_rows"]), "utm_table": ("UTM 표", composed["utm_rows"])}
    saved = {}
    for artifact_type, (label, rows) in tables.items():
        if not rows:  # 랜딩 주소가 없으면 UTM 표는 만들지 않는다
            saved[artifact_type] = None
            continue
        codes = {row.get("creative_code") for row in rows}
        basis = {**loaded["basis"], **{key: value for key, value in composed["assets"].items() if key.split("#")[0] in codes}}
        existing = _existing(context.workspace, artifact_type, loaded["brief_id"])

        def recheck(tx):
            locked = context.in_tx(tx)
            if locked.contracts.versions() != used:
                raise StepFailed("조합에 사용한 계약이 바뀌었다. 처음부터 다시 실행한다")
            brief = _load(locked)
            if brief["brief_id"] != loaded["brief_id"] or (brief["basis"] == loaded["basis"] and brief != loaded):
                raise StepFailed("승인된 브리프가 바뀌었다")
            # 참조 필드가 바뀌면 저장소가 읽을 때의 해시를 보존하고 카드를 drifted 로 만든다.
            linked = _linked(locked)
            if linked["assets"] != composed["assets"] or linked["sources"] != composed.get("sources"):
                raise StepFailed("추적 표를 만드는 동안 소재가 바뀌었다")
            if _existing(locked.workspace, artifact_type, loaded["brief_id"]) != existing:
                raise StepFailed(f"{label}가 바뀌었다. 다시 읽고 실행한다")

        if existing and existing["rows"] == rows and existing["contract_versions"] == used \
                and existing["deps_hash_map"] == basis and not existing["stale"] and existing["status"] in ("in_review", "approved"):
            # 내용도 근거도 그대로다: 같은 버전을 다시 만들지 않는다(승인된 표는 승인된 채로 남는다).
            with context.workspace.write(context.ctx) as tx:
                recheck(tx)
            saved[artifact_type] = {"artifact_id": existing["artifact_id"], "version": existing["version"]}
            continue
        result = versions.save_draft(
            context.workspace, context.ctx, artifact_type=artifact_type, title=f"{label} · {loaded['title']}",
            artifact_id=existing["artifact_id"] if existing else None, data={**common, "rows": rows},
            deps=list(basis), basis=basis, expected_version=existing["version"] + 1 if existing else 1, fixed=("brief_id",), recheck=recheck,
        )
        versions.mark_checked(context.workspace, context.ctx, result["artifact_id"], result["version"])
        saved[artifact_type] = {"artifact_id": result["artifact_id"], "version": result["version"]}
    return saved


def _cards(context: StepContext) -> list[tuple[str, int]]:
    return [(item["artifact_id"], item["version"]) for item in context.outputs["save"].values() if item]


STEPS = {
    "load": {"run": _load, "reads": approved_brief},
    "compose": {"run": _compose, "reads": _linked},
    "lint": {"run": _lint},
    "save": {"run": _save, "reads": lambda c: (approved_brief(c), _linked(c))},
    "approve": {"cards": _cards},
}
