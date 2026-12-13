"""샘플 프로젝트(PRD §2.2, flow.md §1, 부록 A): 지어낸 브랜드의 브리프 → 추적 표 → 리서치 → 전략 → 미디어 플랜 → 콘텐츠 기획 한 벌.

`hermes haven setup` 이 처음 한 번 만든다. 파일과 로그를 손으로 쓰지 않고 실제 실행기를 돈다: 고정 입력(`samples/project/sample.json`)을
에이전트의 답 자리에 넣고, 플레이북의 검사·계산기·증거 대조가 그대로 돈다. 그래서 샘플의 해시·증거 등급·수는 다른 프로젝트와 같은 규칙을 통과한 것이다.

샘플의 줄은 전부 `actor=system, origin=sample` 로 남는다. 브리프·추적 표·전략의 승인도 그렇다(뒤의 플레이북이 승인된 상위를
요구해서 설치 절차가 승인한다). "결정은 사람만 한다"의 유일한 예외이고, 만드는 중인 샘플 프로젝트 밖에서는 리듀서가 거부한다(부록 C.3).
그래서 샘플의 승인은 로그와 화면에서 사람의 승인과 구분된다: 사람의 줄(`actor=user`)은 하나도 없다.

만드는 자리는 `~/.haven/workspaces/` 가 아니라 설치 절차만 쓰는 `~/.haven/seed/` 다. 다 만든 한 벌만 이름 바꾸기 한 번으로 옮긴다.
도중에 끊기면 `workspaces/sample` 은 생기지 않고, 다음 설치가 seed 자리를 비우고 처음부터 다시 만든다. 사람의 프로젝트는 지우지 않는다.
끝 상태는 flow.md §1 과 같다: 내 차례 1장(미디어 플랜 승인 카드), 완료·안 읽음 2건(리서치, 콘텐츠 기획).
"""
from __future__ import annotations

import base64
import json
import os
import shutil
from pathlib import Path

from . import imports, plugin_dir
from .approvals import cards
from .evidence import store as evidence
from .runner import controls, engine
from .state import index, layout, lock, projects
from .state.workspace import Ctx, StateError, Workspace

SYSTEM = engine.Caller(actor="system")
_SEED = Ctx(actor="system", origin="sample")  # 샘플을 만드는 줄 전부(모듈 머리말). 이 모듈 밖에서는 쓰지 않는다


def samples_dir() -> Path | None:
    """샘플 자료 폴더. 배포 묶음은 플러그인 폴더 안, 저장소에서는 그 옆에 있다(스킬·로스터와 같다)."""
    for candidate in (plugin_dir() / "samples", plugin_dir().parent / "samples"):
        if (candidate / "project" / "sample.json").is_file():
            return candidate
    return None


def _answer(project: str, playbook: str, args: dict, answers: dict[str, dict], *, until: str) -> dict:
    """플레이북을 돌리며 judge 단계마다 고정 답을 낸다. 끝 상태가 `until` 이 아니면 샘플 자료가 검사를 통과하지 못한 것이다."""
    reply = engine.start(playbook, project, args, SYSTEM, origin=_SEED.origin)
    while reply["status"] == "running" and reply.get("type") == "judge":
        reply = engine.submit(project, reply["run_id"], answers[reply["step"]], SYSTEM)
        if reply["status"] == "rejected":
            raise StateError(f"샘플 자료가 {playbook} 의 {reply['step']} 검사를 통과하지 못했다: "
                             f"{json.dumps(reply['violations'], ensure_ascii=False)}")
    if reply["status"] != until:
        raise StateError(f"샘플의 {playbook} 이 {until} 까지 가지 못했다: {reply['status']} "
                         f"{json.dumps(reply.get('reason'), ensure_ascii=False)}")
    return reply


def _approve(project: str, waiting: dict) -> None:
    for approval_id in waiting["reason"]["approval_ids"]:
        cards.approve(Workspace(project), _SEED, approval_id)
        controls.after_decision(project, approval_id, caller=SYSTEM)


def _clear_seed() -> None:
    """seed 자리를 비운다. 설치 절차만 쓰는 자리라 사람이 만든 것이 없다(앞의 설치가 끊기며 남긴 것뿐이다)."""
    for leftover in layout.seed_dir().iterdir():
        shutil.rmtree(leftover) if leftover.is_dir() else leftover.unlink()


def _land(project: str) -> bool:
    """seed 자리에서 다 만든 프로젝트를 workspaces/ 로 옮긴다(이름 바꾸기 한 번). 그 이름이 그새 생겼으면 옮기지 않는다."""
    target = layout.workspace_dir(project)
    target.parent.mkdir(parents=True, exist_ok=True)
    db = index.connect()
    try:  # 지워진 같은 이름 프로젝트의 행이 남아 있으면 로그를 처음부터 따라가지 못한다
        db.execute("BEGIN IMMEDIATE")
        index.forget(db, project)
        db.execute("COMMIT")
    finally:
        db.close()
    try:
        os.rename(layout.seed_dir() / "workspaces" / project, target)
    except OSError:  # 비어 있지 않은 폴더로는 옮겨지지 않는다: 사람이 그새 만든 프로젝트다
        return False
    return True


def create() -> str | None:
    """샘플 프로젝트를 만들고 그 슬러그를 돌려준다. 그 이름의 프로젝트가 이미 있거나 샘플 자료가 없으면 아무것도 하지 않고 None."""
    root = samples_dir()
    if root is None:
        return None
    fixed = json.loads((root / "project" / "sample.json").read_text(encoding="utf-8"))
    project = fixed["project"]["slug"]
    if layout.workspace_dir(project).exists():  # 넣어 둔 샘플이든 사람이 만든 같은 이름의 프로젝트든 건드리지 않는다
        return None
    with lock.locked(layout.seed_dir()):  # 설치가 겹쳐도 만드는 것은 한 번에 하나다
        if layout.workspace_dir(project).exists():
            return None
        _clear_seed()
        with layout.seeding():
            _build(root, fixed, project)
        landed = _land(project)
        _clear_seed()
    return project if landed else None


def _build(root: Path, fixed: dict, project: str) -> None:
    """한 벌을 만든다. `layout.seeding()` 안에서 부른다."""
    projects.create(project, fixed["project"]["name"], _SEED, sample=True)

    _approve(project, _answer(project, "brief.create", {"request": fixed["brief"]["request"]},
                              {"draft": fixed["brief"]["draft"]}, until="waiting_human"))
    _approve(project, _answer(project, "tracking.build", fixed["tracking"], {}, until="waiting_human"))

    # 리서치의 출처는 함께 배포한 지어낸 글이다. 브라우저로 읽은 것이 아니라서 `via` 가 없다. 인용구 대조는 그대로 돈다.
    pages = {page["key"]: evidence.save_page(project, _SEED, url=page["url"], final_url=page["url"], title=page["title"],
                                             text=page["text"], links=[], via=None, sensitive=False)["evidence_id"]
             for page in fixed["research"]["pages"]}
    extract = {**fixed["research"]["extract"], "facts": [
        {**{key: value for key, value in fact.items() if key != "page"}, "evidence_ids": [pages[fact["page"]]]}
        for fact in fixed["research"]["extract"]["facts"]]}
    _answer(project, "research.run", {"request": fixed["research"]["request"]},
            {"scope": fixed["research"]["scope"], "extract": extract}, until="succeeded")

    _approve(project, _answer(project, "strategy.build", {}, {"draft": fixed["strategy"]["draft"]}, until="waiting_human"))

    source = (root / fixed["import"]["file"]).read_bytes()
    imports.run(project, {**{key: fixed["import"][key] for key in ("kind", "preset", "currency")},
                          "file_name": Path(fixed["import"]["file"]).name,
                          "content_base64": base64.b64encode(source).decode("ascii")}, _SEED)
    _answer(project, "mix.plan", {}, {"assume": fixed["mix"]["assume"]}, until="waiting_human")  # 승인하지 않는다: 내 차례 1장

    content = fixed["content"]
    _answer(project, "content.plan", {"request": content["request"]},
            {step: content[step] for step in ("angles", "score", "outline")}, until="succeeded")
    with Workspace(project).write(_SEED) as tx:  # 다 만들었다: 이 줄 뒤로 설치 절차의 승인 예외가 닫힌다
        tx.emit("sample.seeded", {"kind": "project", "id": project})
