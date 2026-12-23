"""샘플 프로젝트(PRD §2.2, flow.md §1): 설치할 때 실제 실행기로 만든 한 벌. 설치 직후의 홈이 flow.md §1 의 끝 상태다."""
from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import delete_index, dump_index, pass_review, read_log

from haven_marketing import sample
from haven_marketing.approvals import cards
from haven_marketing.evidence import claims, store as evidence
from haven_marketing.runner import controls, engine, inbox
from haven_marketing.state import index, layout, projects, versions
from haven_marketing.state.workspace import Ctx, StateError, Workspace

USER = Ctx(actor="user")
INSTALLER = Ctx(actor="system", origin="sample")  # 설치가 샘플을 만들 때 쓰는 조합


def _files(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def _end_state(slug: str = "sample") -> tuple[int, int, int]:
    """(내 차례, 완료·안 읽음, 저장된 산출물 버전 수). 다 만든 샘플은 (1, 2, 7) 이다."""
    return len(inbox.items(slug)), len(inbox.unread(slug)), len(list(layout.workspace_dir(slug).rglob("data.json")))


def _pending_card(slug: str) -> str:
    (item,) = inbox.items(slug)
    return item["ref"]["id"]


def test_the_sample_project_is_a_full_set_made_by_the_real_playbooks(home, hermes):
    slug = sample.create()

    assert slug == "sample" and projects.load(slug)["sample"] is True
    workspace = Workspace(slug)
    effective = {item["type"]: item for item in versions.list_versions(workspace) if item["effective"]}
    assert {kind: item["status"] for kind, item in effective.items()} == {
        "brief": "approved", "naming_table": "approved", "utm_table": "approved", "research": "checked",
        "strategy": "approved", "content_plan": "checked"}
    # flow.md §1 의 끝: 내 차례 1장(미디어 플랜), 완료·안 읽음 2건(리서치, 콘텐츠 기획).
    assert [(item["tag"], item["type"]) for item in inbox.items(slug)] == [("approval", "media_plan")]
    assert sorted(item["type"] for item in inbox.unread(slug)) == ["content_plan", "research"]
    # 리서치의 사실은 전부 인용구 대조를 통과했다(강등된 것이 없다).
    research = versions.read_data(workspace, effective["research"]["artifact_id"])
    assert len(research["facts"]) == 3 and [item["id"] for item in research["open_questions"]] == ["o1"]
    cited = {evidence_id for fact in research["facts"] for evidence_id in fact["evidence_ids"]}
    assert set(evidence.levels_of(slug, cited).values()) == {"L2"} and claims.trust(slug)["evidence_ratio"]["rate"] == 1.0
    # 미디어 플랜은 가져온 더미 CSV 의 값(meta)과 추정값(google)을 함께 쓴다: 추정값 경고가 붙어 있다.
    (plan,) = [item for item in versions.list_versions(workspace) if item["type"] == "media_plan"]
    sources = {channel["channel"]: {given["source"] for given in channel["assumptions"].values() if given}
               for channel in versions.read_data(workspace, plan["artifact_id"], plan["version"])["channels"]}
    assert "imported" in sources["meta"] and "llm_guess" in sources["google"]
    assert versions.verify(workspace) == []


def test_the_sample_is_made_once_and_left_alone_after_that(home, hermes):
    assert sample.create() == "sample"
    before = versions.list_versions(Workspace("sample"))

    assert sample.create() is None
    assert versions.list_versions(Workspace("sample")) == before


def test_every_line_of_the_sample_is_the_installers_and_none_is_a_persons(home, hermes):
    """부록 A·C.3: 샘플의 승인은 사람이 한 것이 아니다. 로그와 카드와 버전이 그것을 가린다."""
    slug = sample.create()
    lines = read_log(slug)

    assert {(line["actor"], line["origin"]) for line in lines} == {("system", "sample")}
    assert lines[0]["action"] == "project.created" and lines[0]["detail"]["sample"] is True
    assert [line["action"] for line in lines].count("sample.seeded") == 1 and lines[-1]["action"] == "sample.seeded"
    with Workspace(slug).read() as db:
        decided = {tuple(row) for row in db.execute("SELECT status, origin, decided_by FROM approval")}
        levels = {row[0] for row in db.execute("SELECT level FROM evidence")}
        state = db.execute("SELECT sample FROM project WHERE id=?", (slug,)).fetchone()[0]
    assert decided == {("approved", "sample", "system"), ("pending", "sample", None)} and state == "seeded"
    assert {item["approved_by"] for item in versions.list_versions(Workspace(slug)) if item["status"] == "approved"} == {"system"}
    assert "L3" not in levels, "사람 확인 등급은 사람만 올린다: 샘플에는 없다"
    assert not any(layout.seed_dir().iterdir()), "만드는 자리는 비워 둔다"
    # 로그만으로 같은 인덱스가 다시 만들어진다(누가 승인했는지도).
    live = dump_index()
    delete_index()
    index.reindex()
    assert dump_index() == live


def test_once_the_sample_is_made_only_a_person_decides_in_it(home, hermes):
    """설치 절차의 승인 예외는 만드는 동안뿐이다. 다 만든 샘플에서는 그 조합으로도 승인되지 않는다."""
    slug = sample.create()
    workspace, card = Workspace(slug), _pending_card(slug)
    before = _files(layout.workspace_dir(slug))

    for refused in (lambda: cards.approve(workspace, INSTALLER, card),
                    lambda: cards.request_changes(workspace, INSTALLER, card, "다시"),
                    lambda: cards.approve(workspace, Ctx(actor="system"), card),
                    lambda: cards.approve(workspace, Ctx(actor="agent", agent="haven-cmo", origin="sample"), card)):
        with pytest.raises(StateError, match="사람만"):
            refused()
    assert _files(layout.workspace_dir(slug)) == before and cards.get(workspace, card)["status"] == "pending"

    assert cards.approve(workspace, USER, card)["status"] == "approved"
    controls.after_decision(slug, card)
    assert cards.get(workspace, card)["decided_by"] == "user"
    (plan,) = [item for item in versions.list_versions(workspace) if item["type"] == "media_plan"]
    assert (plan["status"], plan["approved_by"]) == ("approved", "user")


def test_evidence_is_marked_checked_by_a_person_only_by_a_person_and_the_sample_has_none(home, hermes):
    """'사람 확인'(L3)은 줄의 actor 로 가린다(출처 표시가 아니다): 설치 절차의 조합으로는 올리지 못하고, 샘플에는 하나도 없다."""
    slug = sample.create()
    pages = [item for item in evidence.list_all(slug) if item["level"] == "L2"]
    assert pages and "L3" not in {item["level"] for item in evidence.list_all(slug)}

    with pytest.raises(StateError, match="사람만"):
        evidence.confirm(slug, INSTALLER, pages[0]["id"])
    assert evidence.get(slug, pages[0]["id"])["level"] == "L2"

    assert evidence.confirm(slug, USER, pages[0]["id"])["level"] == "L3"


def test_changes_asked_for_on_the_sample_card_reach_a_worker(home, hermes, board):
    """샘플의 실행은 칸반 카드 없이 만들어졌다. 사람이 수정 요청을 하면 판단 단계로 돌아가므로 그때 작업자를 부를 카드를 건다."""
    slug = sample.create()
    fixed = json.loads((sample.samples_dir() / "project" / "sample.json").read_text(encoding="utf-8"))
    card = _pending_card(slug)
    cards.request_changes(Workspace(slug), USER, card, "예산을 다시 나눠 주세요")

    back = controls.after_decision(slug, card, board)

    assert (back["status"], back["step"]) == ("running", "assume")
    task_id = back["kanban_task_id"]
    assert task_id and board.cards[task_id]["status"] == "ready", "작업자가 집어 갈 카드가 없다"
    assert board.cards[task_id]["assignee"] == "haven-performance", "담당은 그 에이전트의 프로필이다"
    board.claim(task_id)
    performance = engine.Caller(actor="agent", agent="haven-performance", worker_task=task_id)
    asked = engine.next_step(slug, back["run_id"], performance, board)
    assert asked["step"] == "assume" and "예산을 다시 나눠 주세요" in json.dumps(asked, ensure_ascii=False)
    revised = fixed["mix"]["assume"]
    revised["channels"][0]["share"], revised["channels"][1]["share"] = 0.5, 0.5
    assert engine.submit(slug, back["run_id"], revised, performance, board)["status"] == "reviewing"
    again = pass_review(slug, back["run_id"], board)  # 수정 요청 뒤 판도 CMO 검수를 거친다
    assert (again["status"], again["reason"]["kind"]) == ("waiting_human", "approval"), again["reason"]
    (plan,) = [item for item in versions.list_versions(Workspace(slug)) if item["type"] == "media_plan" and item["status"] == "in_review"]
    assert plan["version"] == 2 and [item["type"] for item in inbox.items(slug)] == ["media_plan"]

    # 새 카드는 실행의 출처를 따라 origin=sample 이지만, 사람이 승인하면 그 승인은 사람의 것으로 남는다.
    revised_card = again["reason"]["approval_ids"][0]
    assert cards.get(Workspace(slug), revised_card)["origin"] == "sample"
    cards.approve(Workspace(slug), USER, revised_card)
    assert controls.after_decision(slug, revised_card, board)["status"] == "succeeded"
    assert cards.get(Workspace(slug), revised_card)["decided_by"] == "user"
    (approved,) = [item for item in versions.list_versions(Workspace(slug)) if item["type"] == "media_plan" and item["status"] == "approved"]
    assert (approved["version"], approved["approved_by"]) == (2, "user")


def test_the_installers_mark_cannot_be_made_outside_the_sample(home, hermes):
    """origin=sample 과 그 승인 예외는 설치가 만든 샘플 프로젝트 밖에서는 한 줄도 남지 않는다."""
    fixed = json.loads((sample.samples_dir() / "project" / "sample.json").read_text(encoding="utf-8"))
    projects.create("mine", "내 프로젝트", USER)
    reply = engine.start("brief.create", "mine", {"request": fixed["brief"]["request"]}, engine.USER)
    reply = engine.submit("mine", reply["run_id"], fixed["brief"]["draft"], engine.USER)
    (card,) = reply["reason"]["approval_ids"]
    before = _files(layout.workspace_dir("mine"))

    with pytest.raises(StateError, match="샘플 프로젝트 밖"):
        cards.approve(Workspace("mine"), INSTALLER, card)
    with pytest.raises(StateError, match="샘플 프로젝트 밖"):
        with Workspace("mine").write(INSTALLER) as tx:
            tx.emit("check.failed", {"kind": "project", "id": "mine"})
    with pytest.raises(StateError, match="샘플 프로젝트 밖"):
        engine.start("brief.create", "mine", {"request": "x"}, engine.Caller(actor="system"), origin="sample")
    assert _files(layout.workspace_dir("mine")) == before and cards.get(Workspace("mine"), card)["status"] == "pending"
    # 샘플 표시가 붙은 프로젝트는 설치 절차의 줄로만 만들어진다: 사람의 줄로도, 표시 없는 설치 줄로도 안 된다.
    for ctx, flag in ((USER, True), (Ctx(actor="agent", agent="haven-cmo", origin="sample"), True), (INSTALLER, False)):
        with pytest.raises(StateError, match="설치 절차"):
            projects.create("fake", "가짜 샘플", ctx, sample=flag)
        assert not layout.project_file("fake").exists()


def test_rest_cannot_make_a_sample_project_or_use_the_installers_origin(api, home):
    made = api.post("/projects", {"slug": "mine", "name": "내 프로젝트", "sample": True})
    assert "sample" not in made and "sample" not in projects.load("mine")
    assert read_log("mine")[0]["origin"] == "user" and "sample" not in read_log("mine")[0]["detail"]
    refused = api.post("/runs", {"project": "mine", "playbook": "brief.create", "args": {"request": "x"}, "origin": "sample"}, status=400)
    assert "설치 절차" in refused["error"] and len(read_log("mine")) == 1


@pytest.mark.parametrize("stop_at", ["brief.create", "tracking.build", "research.run", "strategy.build", "mix.plan", "content.plan", "landing"])
def test_a_sample_cut_off_while_being_made_never_shows_and_the_next_setup_makes_it_whole(home, hermes, monkeypatch, stop_at):
    """끊긴 설치: 덜 만든 샘플은 workspaces/ 에 생기지 않고, 다음 설치가 처음부터 다시 만든다."""
    answer, land = sample._answer, sample._land

    def cut(project, playbook, *args, **kwargs):
        if playbook == stop_at:
            raise KeyboardInterrupt
        return answer(project, playbook, *args, **kwargs)

    def cut_landing(seed, project):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(sample, "_answer", cut)
        if stop_at == "landing":
            patched.setattr(sample, "_land", cut_landing)
        with pytest.raises(KeyboardInterrupt):
            sample.create()
    assert not layout.workspace_dir("sample").exists() and projects.list_all() == []
    assert (layout.seed_dir() / "workspaces" / "sample" / "project.json").is_file(), "끊긴 흔적은 설치 전용 자리에만 있다"

    assert sample.create() == "sample" and _end_state() == (1, 2, 7)
    assert versions.verify(Workspace("sample")) == [] and not any(layout.seed_dir().iterdir())


def test_a_sample_whose_material_fails_a_check_is_not_left_half_made(home, hermes, monkeypatch):
    """잡히는 실패(자료가 검사를 통과하지 못함)에서도 덜 만든 샘플이 남지 않는다. 다음 설치가 다시 만든다."""
    answer = sample._answer

    def failing(project, playbook, *args, **kwargs):
        if playbook == "strategy.build":
            raise StateError("샘플 자료가 검사를 통과하지 못했다")
        return answer(project, playbook, *args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(sample, "_answer", failing)
        with pytest.raises(StateError):
            sample.create()
    assert not layout.workspace_dir("sample").exists() and projects.list_all() == []
    assert sample.create() == "sample" and _end_state() == (1, 2, 7)


def test_a_setup_process_killed_right_after_project_json_leaves_nothing_in_workspaces(home, hermes):
    """실제 프로세스를 project.json 을 쓴 직후(로그 줄을 남기기 전)에 강제 종료한다. 다음 설치는 온전한 샘플을 만든다."""
    child = (
        "import os, signal\n"
        "from haven_marketing import sample\n"
        "from haven_marketing.state import projects\n"
        "write = projects._write_file\n"
        "def write_then_die(meta):\n"
        "    write(meta)\n"
        "    os.kill(os.getpid(), signal.SIGKILL)\n"
        "projects._write_file = write_then_die\n"
        "sample.create()\n"
    )
    plugin = Path(sample.__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-c", child], env={**os.environ, "HOME": str(home), "PYTHONPATH": str(plugin)},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == -signal.SIGKILL, done.stderr
    staged = layout.seed_dir() / "workspaces" / "sample"
    assert json.loads((staged / "project.json").read_text(encoding="utf-8"))["sample"] is True
    assert not (staged / "state_log.jsonl").exists(), "로그 줄을 남기기 전에 죽었다"
    assert not layout.workspace_dir("sample").exists()

    assert sample.create() == "sample" and _end_state() == (1, 2, 7)
    assert versions.verify(Workspace("sample")) == []


# ---- "샘플을 넣었다"는 표식: 다 만든 뒤에만 쓴다. 표식이 있으면 다시 넣지 않는다 ----


def _mark() -> dict | None:
    path = layout.sample_mark()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@pytest.mark.parametrize("failure", ["cut_off", "material", "move"])
def test_the_mark_is_written_only_after_the_sample_is_whole(home, hermes, monkeypatch, failure):
    """끊긴 설치, 자료가 검사를 못 넘은 설치, 옮기지 못한 설치에는 표식이 없다: 다음에 다시 만든다."""
    place, rename = layout.workspace_dir("sample"), os.rename

    def fail(*args, **kwargs):
        raise KeyboardInterrupt if failure == "cut_off" else StateError("샘플 자료가 검사를 통과하지 못했다")

    def cannot_move(source, target):
        if Path(target) == place:
            raise OSError(errno.EACCES, "Permission denied")
        return rename(source, target)

    with monkeypatch.context() as patched:
        if failure == "move":
            patched.setattr(os, "rename", cannot_move)
        else:
            patched.setattr(sample, "_answer", fail)
        with pytest.raises((KeyboardInterrupt, StateError, OSError)):
            sample.create()
    assert _mark() is None and not place.exists()

    assert sample.create() == "sample" and _mark() == {"state": "seeded"}


def test_a_sample_the_person_removed_is_not_put_back(home, hermes):
    """표식이 있는데 workspaces/sample 이 없으면 사람이 지운 것이다: 다시 만들지 않는다."""
    assert sample.create() == "sample"
    shutil.rmtree(layout.workspace_dir("sample"))

    assert sample.create() is None

    assert not layout.workspace_dir("sample").exists() and not layout.seed_dir().joinpath("workspaces").exists()
    assert _mark() == {"state": "seeded"}


def test_skipping_the_sample_stops_further_attempts_and_does_not_undo_one_already_put(home, hermes):
    """'샘플 없이 계속': 건너뜀 표식을 쓰고 더 만들지 않는다. 이미 넣은 표식은 바꾸지 않는다."""
    sample.skip()
    assert _mark() == {"state": "skipped"}
    assert sample.create() is None and not layout.workspace_dir("sample").exists()

    layout.sample_mark().unlink()
    assert sample.create() == "sample"
    sample.skip()
    assert _mark() == {"state": "seeded"} and _end_state() == (1, 2, 7)


def test_a_sample_put_without_its_mark_gets_the_mark_and_a_persons_project_never_does(home, hermes):
    """옮긴 직후 표식을 쓰기 전에 끊긴 설치: 다음 설치가 표식을 채운다. 사람이 만든 같은 이름의 프로젝트는 샘플이 아니다."""
    assert sample.create() == "sample"
    layout.sample_mark().unlink()
    assert sample.create() is None and _mark() == {"state": "seeded"}

    shutil.rmtree(layout.workspace_dir("sample"))
    layout.sample_mark().unlink()
    projects.create("sample", "내가 만든 프로젝트", USER)
    assert sample.create() is None and _mark() is None


# ---- 만드는 자리(seed)에서 치우는 것은 설치가 만든 것뿐이다 ----


def _cut_off_install(monkeypatch) -> Path:
    """샘플을 만들다 끊긴 설치를 남기고 만드는 자리를 돌려준다."""
    def cut(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(sample, "_answer", cut)
        with pytest.raises(KeyboardInterrupt):
            sample.create()
    return layout.seed_dir()


def test_clearing_the_seed_place_removes_only_what_the_installer_made(home, hermes, monkeypatch, tmp_path):
    """끊긴 설치가 남긴 것만 치운다. 그 자리의 무관한 파일과, 안에 있는 링크가 가리키는 다른 폴더는 그대로다."""
    seed = _cut_off_install(monkeypatch)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("남의 것", encoding="utf-8")
    (seed / "메모.txt").write_text("무관한 파일", encoding="utf-8")
    (seed / "workspaces" / "sample" / "link").symlink_to(elsewhere, target_is_directory=True)

    assert sample.create() == "sample" and _end_state() == (1, 2, 7)

    assert sorted(path.name for path in seed.iterdir()) == ["메모.txt"], "설치가 만든 것만 치웠다"
    assert (seed / "메모.txt").read_text(encoding="utf-8") == "무관한 파일"
    assert _files(elsewhere) == {"keep.txt": "남의 것".encode()}


def test_a_seed_place_that_is_a_link_is_not_followed(home, hermes, tmp_path):
    """seed 자리가 다른 폴더를 가리키는 링크면 따라가지 않는다: 그 폴더에서 샘플을 만들지도, 그 안의 것을 지우지도 않고 멈춘다."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("남의 것", encoding="utf-8")
    before = _files(elsewhere)
    layout.haven_home().mkdir(parents=True, exist_ok=True)
    layout.seed_dir().symlink_to(elsewhere, target_is_directory=True)

    with pytest.raises(StateError, match="건드리지 않는다"):
        sample.create()

    assert layout.seed_dir().is_symlink() and _files(elsewhere) == before
    assert not layout.workspace_dir("sample").exists()


@pytest.mark.parametrize("unclear", ["no_mark", "linked_workspaces", "linked_db"])
def test_what_the_installer_cannot_tell_is_its_own_is_left_and_the_sample_is_not_made(home, hermes, monkeypatch, tmp_path, unclear):
    """표식 없이 그 자리에 있는 것, 설치가 만드는 자리에 놓인 링크는 누구 것인지 알 수 없다: 그대로 두고 멈춘다."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("남의 것", encoding="utf-8")
    seed = layout.seed_dir()
    if unclear == "no_mark":
        (seed / "workspaces" / "sample").mkdir(parents=True)
        (seed / "workspaces" / "sample" / "project.json").write_text('{"mine": true}', encoding="utf-8")
    else:
        seed = _cut_off_install(monkeypatch)
        name = "workspaces" if unclear == "linked_workspaces" else "db"
        (seed / name).rename(tmp_path / "moved")
        (seed / name).symlink_to(elsewhere, target_is_directory=True)
    before = {path.name: path.is_symlink() for path in seed.iterdir()}, _files(seed), _files(elsewhere)

    with pytest.raises(StateError, match="건드리지 않는다"):
        sample.create()

    assert ({path.name: path.is_symlink() for path in seed.iterdir()}, _files(seed), _files(elsewhere)) == before
    assert not layout.workspace_dir("sample").exists()


def _tree(root: Path) -> dict[str, object]:
    """폴더 아래의 모든 것: 링크는 가리키는 곳, 파일은 바이트, 폴더는 None. 링크를 따라가지 않는다."""
    return {str(path.relative_to(root)): os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
            for path in sorted(root.rglob("*"))}


@pytest.mark.parametrize("mark", ["link_to_a_file", "link_to_a_real_mark", "other_content", "folder"])
@pytest.mark.parametrize("leftovers", [True, False])
def test_a_mark_the_installer_did_not_write_proves_nothing(home, hermes, monkeypatch, tmp_path, mark, leftovers):
    """표식 이름으로 놓인 링크(진짜 표식을 가리켜도), 내용이 다른 파일, 폴더는 설치의 표식이 아니다. 그 자리의 것을 지우지도,
    그 표식을 지우거나 따라가 덮어쓰지도 않고 멈춘다. 두 폴더가 없어도 같다."""
    note = tmp_path / "note.txt"
    note.write_text("남의 메모", encoding="utf-8")
    seed = layout.seed_dir()
    seed.mkdir(parents=True)
    if leftovers:
        (seed / "workspaces" / "mine").mkdir(parents=True)
        (seed / "workspaces" / "mine" / "keep.txt").write_text("내 것 1", encoding="utf-8")
        (seed / "db").mkdir()
        (seed / "db" / "keep.txt").write_text("내 것 2", encoding="utf-8")
    (seed / "keep.txt").write_text("내 것 3", encoding="utf-8")
    place = seed / sample._SEED_MARK
    if mark == "link_to_a_file":
        place.symlink_to(note)
    elif mark == "link_to_a_real_mark":
        note.write_bytes(sample._SEED_MARK_TEXT)
        place.symlink_to(note)
    elif mark == "other_content":
        place.write_text("내가 쓴 파일", encoding="utf-8")
    else:
        place.mkdir()
    before = _tree(seed), note.read_bytes()

    with pytest.raises(StateError, match="건드리지 않는다"):
        sample.create()

    assert (_tree(seed), note.read_bytes()) == before
    assert not layout.workspace_dir("sample").exists() and not layout.sample_mark().exists()


@pytest.mark.parametrize("stranger", ["workspaces/mine/keep.txt", "workspaces/keep.txt", "db/keep.txt", "db/more/keep.txt",
                                      "db/haven.sqlite-backup", "db/haven.sqlite.bak"])
def test_with_its_own_mark_the_installer_still_leaves_what_it_does_not_make(home, hermes, monkeypatch, stranger):
    """설치의 표식이 있어도 두 폴더 안에 설치가 만드는 것(샘플 프로젝트 폴더, 인덱스 DB 와 SQLite 의 보조 파일) 말고 다른 것이
    있으면 멈춘다. DB 와 이름이 비슷한 파일(haven.sqlite-backup)도 남의 것이다. 하나라도 있으면 아무것도 지우지 않는다."""
    seed = _cut_off_install(monkeypatch)
    assert (seed / "workspaces" / "sample" / "project.json").is_file() and (seed / "db" / "haven.sqlite").is_file()
    (seed / stranger).parent.mkdir(parents=True, exist_ok=True)
    (seed / stranger).write_text("내 것", encoding="utf-8")
    before = _tree(seed)

    with pytest.raises(StateError, match="건드리지 않는다"):
        sample.create()

    assert _tree(seed) == before and not layout.workspace_dir("sample").exists()


def test_the_seed_place_holds_nothing_of_the_installer_after_the_sample_is_put(home, hermes):
    """다 넣은 뒤 seed 자리에는 설치가 만든 것이 남지 않는다(치우는 목록이 설치가 만드는 것을 다 안다)."""
    assert sample.create() == "sample"
    assert _tree(layout.seed_dir()) == {}


@pytest.mark.parametrize("stop_at", ["workspaces", "db", sample._SEED_MARK])
def test_tidying_cut_off_part_way_does_not_block_the_next_install(home, hermes, monkeypatch, stop_at):
    """치우다가 끊겨도 표식은 맨 마지막까지 남는다: 남은 것이 설치의 것임을 다음 실행이 알아보고 다시 넣는다."""
    seed = _cut_off_install(monkeypatch)
    stopped = seed / stop_at
    rmdir, unlink = Path.rmdir, Path.unlink

    def cut(real):
        def acting(path, *args, **kwargs):
            if path == stopped:
                raise OSError(5, "끊겼다")
            return real(path, *args, **kwargs)
        return acting

    monkeypatch.setattr(Path, "rmdir", cut(rmdir))
    monkeypatch.setattr(Path, "unlink", cut(unlink))
    with pytest.raises(OSError, match="끊겼다"):
        sample.create()
    assert not layout.sample_mark().exists() and not layout.workspace_dir("sample").exists()
    monkeypatch.setattr(Path, "rmdir", rmdir)
    monkeypatch.setattr(Path, "unlink", unlink)

    assert sample.create() == "sample" and _end_state() == (1, 2, 7)
    assert _tree(seed) == {}


def test_a_mark_is_written_whole_or_not_at_all(home, hermes, monkeypatch):
    """표식은 다 쓴 파일을 그 이름으로 걸어 만든다: 쓰다가 끊겨도 빈 표식(누구 것인지 모를 파일)이 남지 않아 다음 실행이 막히지 않는다."""
    link = os.link

    def cut(source, target, **kwargs):
        raise OSError(5, "끊겼다")

    monkeypatch.setattr(os, "link", cut)
    with pytest.raises(OSError, match="끊겼다"):
        sample.create()
    assert not (layout.seed_dir() / sample._SEED_MARK).exists()
    monkeypatch.setattr(os, "link", link)

    assert sample.create() == "sample" and _tree(layout.seed_dir()) == {}


def test_strangers_that_appear_while_tidying_after_the_move_do_not_undo_the_sample(home, hermes, monkeypatch):
    """옮긴 뒤의 뒷정리에서 누구 것인지 모르는 것이 보이면 그대로 두고 끝낸다: 샘플은 넣은 것이다."""
    land = sample._land

    def land_then_drop(seed, project):
        landed = land(seed, project)
        (seed / "db" / "keep.txt").write_text("내 것", encoding="utf-8")
        return landed

    monkeypatch.setattr(sample, "_land", land_then_drop)

    assert sample.create() == "sample" and _end_state() == (1, 2, 7)
    assert (layout.seed_dir() / "db" / "keep.txt").read_text(encoding="utf-8") == "내 것"
    assert json.loads(layout.sample_mark().read_text(encoding="utf-8")) == {"state": "seeded"}


# ---- 옮기기: 사람이 그새 차지한 이름과 그 인덱스는 그대로, 옮기지 못한 것은 숨기지 않는다 ----


def _index_names() -> list[str]:
    """인덱스에 지금 적혀 있는 sample 프로젝트의 이름(로그를 따라잡지 않고 읽는다)."""
    db = index.connect()
    try:
        return [row[0] for row in db.execute("SELECT name FROM project WHERE id='sample'")]
    finally:
        db.close()


def test_a_project_a_person_made_under_that_name_meanwhile_keeps_its_files_and_index(home, hermes, monkeypatch):
    """샘플을 만드는 동안 사람이 같은 이름의 프로젝트를 먼저 만들었다: 그 프로젝트도, 그 인덱스 행도 건드리지 않는다."""
    land = sample._land

    def person_first(seed, project):
        projects.create("sample", "내가 만든 프로젝트", USER)
        return land(seed, project)

    monkeypatch.setattr(sample, "_land", person_first)

    assert sample.create() is None

    assert _index_names() == ["내가 만든 프로젝트"], "사람의 프로젝트의 인덱스 행을 지웠다"
    assert [line["actor"] for line in read_log("sample")] == ["user"] and projects.load("sample")["name"] == "내가 만든 프로젝트"
    assert not any(layout.seed_dir().iterdir())


def _installer(home: Path) -> subprocess.Popen:
    """다른 프로세스에서 도는 설치의 샘플 만들기. 끝나면 만든 슬러그(또는 None)를 한 줄로 낸다."""
    plugin = Path(sample.__file__).resolve().parents[1]
    return subprocess.Popen([sys.executable, "-c", "from haven_marketing import sample; print(sample.create())"],
                            env={**os.environ, "HOME": str(home), "PYTHONPATH": str(plugin)},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_two_installs_at_once_make_one_sample(home, hermes):
    """실제 프로세스 둘이 같은 때 만든다: 하나만 만들고 다른 하나는 아무것도 하지 않는다."""
    children = [_installer(home), _installer(home)]
    made = []
    for child in children:
        out, err = child.communicate(timeout=120)
        assert child.returncode == 0, err
        made.append(out.strip())

    assert sorted(made) == ["None", "sample"] and _end_state() == (1, 2, 7)
    assert versions.verify(Workspace("sample")) == [] and not any(layout.seed_dir().iterdir())


def test_a_person_and_an_install_making_that_name_at_once_leave_one_whole_project(home, hermes):
    """실제 프로세스가 샘플을 만드는 도중에 사람이 같은 이름의 프로젝트를 만든다. 누가 먼저든 한쪽의 온전한 프로젝트만 남는다."""
    child = _installer(home)
    staged = layout.seed_dir() / "workspaces" / "sample" / "project.json"
    deadline = time.time() + 60
    while not staged.exists():
        assert child.poll() is None and time.time() < deadline, child.stderr.read()
        time.sleep(0.001)
    try:
        projects.create("sample", "내가 만든 프로젝트", USER)
        mine = True
    except StateError:  # 설치가 먼저 옮겼다: 이미 있는 프로젝트
        mine = False
    out, err = child.communicate(timeout=120)
    assert child.returncode == 0, err

    if mine:
        assert out.strip() == "None" and _index_names() == ["내가 만든 프로젝트"]
        assert [line["actor"] for line in read_log("sample")] == ["user"] and projects.load("sample")["name"] == "내가 만든 프로젝트"
    else:
        assert out.strip() == "sample" and _end_state() == (1, 2, 7) and versions.verify(Workspace("sample")) == []
    assert not any(layout.seed_dir().iterdir())


def test_files_put_in_that_place_at_the_last_moment_are_kept_and_the_index_is_not_touched(home, hermes, monkeypatch):
    """자리를 확인한 뒤 옮기기 직전에 누가(잠금을 쓰지 않는 손) 그 폴더에 파일을 넣었다: 옮기지 않고 그대로 둔다."""
    projects.create("sample", "지워진 옛 프로젝트", USER)
    for path in sorted(layout.workspace_dir("sample").rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    layout.workspace_dir("sample").rmdir()  # 폴더만 손으로 지운 프로젝트: 인덱스 행은 남아 있다
    rename, place = os.rename, layout.workspace_dir("sample")

    def dropped_in(source, target):
        if Path(target) == place:  # 옮기는 그 한 번
            place.mkdir()
            (place / "내 파일.txt").write_text("내 것", encoding="utf-8")
        return rename(source, target)

    monkeypatch.setattr(os, "rename", dropped_in)

    assert sample.create() is None

    assert _files(layout.workspace_dir("sample")) == {"내 파일.txt": "내 것".encode()}
    assert _index_names() == ["지워진 옛 프로젝트"], "옮기지 못했는데 인덱스 행을 지웠다"


def test_a_move_that_fails_is_an_error_and_the_next_setup_makes_the_sample(home, hermes, monkeypatch):
    """이름이 차지된 것이 아닌 까닭으로 옮기지 못하면 성공인 척하지 않는다."""
    rename, place = os.rename, layout.workspace_dir("sample")

    def cannot_move(source, target):
        if Path(target) == place:  # 옮기는 그 한 번
            raise OSError(errno.EACCES, "Permission denied")
        return rename(source, target)

    with monkeypatch.context() as patched:
        patched.setattr(os, "rename", cannot_move)
        with pytest.raises(OSError, match="Permission denied"):
            sample.create()
    assert not layout.workspace_dir("sample").exists() and projects.list_all() == []

    assert sample.create() == "sample" and _end_state() == (1, 2, 7)


def test_a_persons_project_named_sample_and_a_sample_they_changed_are_left_byte_for_byte(home, hermes):
    projects.create("sample", "내가 만든 프로젝트", USER)
    mine = _files(layout.workspace_dir("sample"))
    assert sample.create() is None and _files(layout.workspace_dir("sample")) == mine
    assert not layout.seed_dir().exists(), "만들 일이 없으면 만드는 자리도 건드리지 않는다"


def test_a_sample_a_person_has_worked_in_is_left_byte_for_byte(home, hermes):
    slug = sample.create()
    card = _pending_card(slug)
    cards.request_changes(Workspace(slug), USER, card, "예산을 다시 나눠 주세요")
    changed = _files(layout.workspace_dir(slug))
    assert sample.create() is None and _files(layout.workspace_dir(slug)) == changed
