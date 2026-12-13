"""샘플 프로젝트(PRD §2.2, flow.md §1, 부록 A): 지어낸 브랜드의 브리프 → 추적 표 → 리서치 → 전략 → 미디어 플랜 → 콘텐츠 기획 한 벌.

`hermes haven setup` 이 처음 한 번 만든다. 파일과 로그를 손으로 쓰지 않고 실제 실행기를 돈다: 고정 입력(`samples/project/sample.json`)을
에이전트의 답 자리에 넣고, 플레이북의 검사·계산기·증거 대조가 그대로 돈다. 그래서 샘플의 해시·증거 등급·수는 다른 프로젝트와 같은 규칙을 통과한 것이다.

샘플의 줄은 전부 `actor=system, origin=sample` 로 남는다. 브리프·추적 표·전략의 승인도 그렇다(뒤의 플레이북이 승인된 상위를
요구해서 설치 절차가 승인한다). "결정은 사람만 한다"의 유일한 예외이고, 만드는 중인 샘플 프로젝트 밖에서는 리듀서가 거부한다(부록 C.3).
그래서 샘플의 승인은 로그와 화면에서 사람의 승인과 구분된다: 사람의 줄(`actor=user`)은 하나도 없다.

만드는 자리는 `~/.haven/workspaces/` 가 아니라 설치 절차만 쓰는 `~/.haven/seed/` 다. 다 만든 한 벌만 이름 바꾸기 한 번으로 옮긴다.
도중에 끊기면 `workspaces/sample` 은 생기지 않고, 다음 설치가 seed 자리에서 앞의 설치가 남긴 것을 치우고 처음부터 다시 만든다.
치우는 것은 설치 절차가 만든 것뿐이다(표식 파일로 가린다). 누구 것인지 알 수 없는 것과 사람의 프로젝트는 지우지 않는다.
끝 상태는 flow.md §1 과 같다: 내 차례 1장(미디어 플랜 승인 카드), 완료·안 읽음 2건(리서치, 콘텐츠 기획).

다 만들어 옮긴 뒤에 "넣었다"는 표식(`~/.haven/sample.json`)을 쓴다. 표식이 있으면 다시 만들지 않는다: 그 뒤에 `workspaces/sample` 이
없으면 사람이 지운 것이다. 끊기거나 실패한 설치에는 표식이 없어 다음에 다시 만든다. 사람이 샘플 없이 쓰기로 하면 건너뜀 표식을 쓴다.
"""
from __future__ import annotations

import base64
import errno
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path

from . import imports, plugin_dir
from .approvals import cards
from .evidence import store as evidence
from .runner import controls, engine
from .state import index, layout, lock, projects
from .state.atomic import atomic_write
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


_SEED_MARK = ".haven-seed"  # seed 자리의 아래 것들이 설치 절차의 것임을 가리는 표식. 만들기 전에 먼저 쓴다
_SEED_MARK_TEXT = b"haven sample seed\n"
# seed/db 에 설치가 만드는 것 전부: 인덱스 DB 와 SQLite 가 그 옆에 두는 보조 파일. 이름이 비슷한 다른 파일(…-backup 등)은 남의 것이다
_SEED_DB_FILES = ("haven.sqlite", "haven.sqlite-wal", "haven.sqlite-shm", "haven.sqlite-journal")


def _seed_place() -> Path:
    """seed 자리. 다른 곳을 가리키는 링크이거나 폴더가 아니면 Haven 이 만든 자리가 아니다: 따라가지 않고 멈춘다."""
    seed = layout.seed_dir()
    if seed.is_symlink() or (seed.exists() and not seed.is_dir()):
        raise StateError(f"{seed} 는 Haven 이 만든 폴더가 아니라 건드리지 않는다. 옮기거나 지우면 다음에 다시 만든다")
    return seed


def _there(path: Path) -> bool:
    return path.is_symlink() or path.exists()


def _plain(path: Path, kind) -> bool:
    """링크를 따라가지 않고 본 종류(stat.S_ISREG, stat.S_ISDIR)."""
    return kind(path.lstat().st_mode)


def _own_leftovers(seed: Path, project: str) -> list[Path]:
    """seed 자리에서 설치 절차가 만든 것을 지울 순서로: 샘플 프로젝트 폴더, DB 파일, 비게 될 두 폴더, 맨 끝에 표식.
    설치가 만든 것인지 알 수 없는 것이 하나라도 있으면 아무것도 건드리지 않고 멈춘다(StateError):
      - 표식 이름으로 놓인 것이 설치가 쓴 보통 파일이 아니다(링크, 폴더, 다른 내용). 링크는 진짜 표식을 가리켜도 표식이 아니다.
      - 표식 없이 workspaces/ 나 db/ 가 있다.
      - 그 둘이 실제 폴더가 아니거나, 안에 설치가 만드는 것(샘플 프로젝트 폴더, 인덱스 DB 와 그 보조 파일) 말고 다른 것이 있다.
    두 폴더를 다 본 뒤에 판정한다: 하나라도 알 수 없으면 지우기를 시작하지 않는다."""
    mark, workspaces, db = seed / _SEED_MARK, seed / "workspaces", seed / "db"
    marked = _there(mark)
    unclear: list[Path] = []
    if marked and not (_plain(mark, stat.S_ISREG) and mark.stat().st_size == len(_SEED_MARK_TEXT)
                       and mark.read_bytes() == _SEED_MARK_TEXT):
        unclear.append(mark)
    made_here: list[Path] = []
    for place, made in ((workspaces, lambda entry: entry.name == project and _plain(entry, stat.S_ISDIR)),
                        (db, lambda entry: entry.name in _SEED_DB_FILES and _plain(entry, stat.S_ISREG))):
        if not _there(place):
            continue
        if not marked or not _plain(place, stat.S_ISDIR):
            unclear.append(place)
            continue
        entries = sorted(place.iterdir())
        unclear.extend(entry for entry in entries if not made(entry))
        made_here.extend(entries)
    made_here.extend(place for place in (workspaces, db) if _there(place))
    if marked:
        made_here.append(mark)
    if unclear:
        names = ", ".join(str(path) for path in unclear)
        raise StateError(f"{names} 는 설치가 만든 것인지 알 수 없어 건드리지 않는다. 옮기거나 지우면 다음에 다시 만든다")
    return made_here


def _clear_seed(seed: Path, project: str) -> None:
    """설치 절차가 seed 자리에 만든 것만 치운다(끊긴 설치가 남긴 것, 다 옮기고 남은 것). 그 자리의 다른 파일은 그대로 둔다.
    표식은 맨 끝에 지운다: 치우다가 끊겨도 남은 것이 설치의 것임을 다음 실행이 알아본다."""
    for path in _own_leftovers(seed, project):
        if path.parent == seed / "workspaces":
            shutil.rmtree(path)  # 안에 있는 링크는 링크만 지운다(가리키는 곳은 그대로)
        elif path.parent == seed / "db" or path.name == _SEED_MARK:
            path.unlink()
        else:
            path.rmdir()


def _mark_seed(seed: Path) -> None:
    """표식을 새로 만든다: 다 쓴 임시 파일을 표식 이름으로 건다. 쓰다가 끊겨도 반쯤 쓴 표식이 남지 않고,
    그 이름으로 무엇이 있으면(그새 놓인 링크 포함) 따라가 덮어쓰지 않고 실패한다."""
    descriptor, draft = tempfile.mkstemp(dir=seed, prefix=_SEED_MARK + ".")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(_SEED_MARK_TEXT)
        os.link(draft, seed / _SEED_MARK)
    finally:
        os.unlink(draft)


def _land(seed: Path, project: str) -> bool:
    """seed 자리에서 다 만든 프로젝트를 workspaces/ 로 옮긴다(이름 바꾸기 한 번). 그 이름을 그새 사람이 차지했으면 옮기지 않는다.
    프로젝트를 만드는 쓰기는 인덱스의 쓰기 트랜잭션 안에서 자리를 확인하고 쓴다(Workspace.write). 같은 트랜잭션 안에서
    확인하고 옮기므로 그 쓰기와 겹치지 않는다. 지워진 같은 이름 프로젝트의 인덱스 행은 옮겨졌을 때만 지운다."""
    target = layout.workspace_dir(project)
    target.parent.mkdir(parents=True, exist_ok=True)
    db = index.connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        landed = False
        try:
            if not (target.is_symlink() or target.exists()):
                index.forget(db, project)  # 지워진 같은 이름 프로젝트의 행이 남아 있으면 로그를 처음부터 따라가지 못한다
                try:
                    os.rename(seed / "workspaces" / project, target)
                    landed = True
                except OSError as failed:
                    # 확인한 뒤에 그 자리에 파일이 놓였다(잠금을 쓰지 않는 손): 그대로 둔다. 그 밖의 실패는 숨기지 않는다.
                    if failed.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                        raise
        finally:
            db.execute("COMMIT" if landed else "ROLLBACK")
    finally:
        db.close()
    return landed


def _mark(state: str) -> None:
    atomic_write(layout.sample_mark(), (json.dumps({"state": state}) + "\n").encode("utf-8"))


def skip() -> None:
    """사람이 샘플 없이 쓰기로 했다: 더 만들지 않게 적는다. 이미 넣었으면 그대로 둔다."""
    if not layout.sample_mark().exists():
        _mark("skipped")


def create() -> str | None:
    """샘플 프로젝트를 만들고 그 슬러그를 돌려준다. 이미 넣었거나 넣지 않기로 했으면(표식), 그 이름의 프로젝트가 이미 있으면,
    샘플 자료가 없으면 아무것도 하지 않고 None."""
    root = samples_dir()
    if root is None or layout.sample_mark().exists():
        return None
    fixed = json.loads((root / "project" / "sample.json").read_text(encoding="utf-8"))
    project = fixed["project"]["slug"]
    if layout.workspace_dir(project).exists():  # 넣어 둔 샘플이든 사람이 만든 같은 이름의 프로젝트든 건드리지 않는다
        if layout.project_file(project).is_file() and projects.load(project).get("sample") is True:
            _mark("seeded")  # 옮긴 직후 표식을 쓰기 전에 끊긴 설치다
        return None
    seed = _seed_place()
    with lock.locked(seed):  # 설치가 겹쳐도 만드는 것은 한 번에 하나다
        if layout.workspace_dir(project).exists():
            return None
        _clear_seed(seed, project)
        _mark_seed(seed)
        with layout.seeding():
            _build(root, fixed, project)
        landed = _land(seed, project)
        if landed:
            _mark("seeded")
        try:
            _clear_seed(seed, project)
        except StateError:  # 그새 누구 것인지 모르는 것이 놓였다: 그대로 둔다. 샘플을 넣은 것은 달라지지 않는다
            pass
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
