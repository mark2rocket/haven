"""프로젝트 폴더는 기록에서 다시 만드는 확정 판의 사본이다."""
import errno
import json
import os
import unicodedata
from pathlib import Path

import pytest
from conftest import approved_brief, brief_data
from test_review import PASS, USER, decide, to_review

from haven_marketing import folders
from haven_marketing.approvals import cards
from haven_marketing.folders import records
from haven_marketing.state import layout, projects, versions

NAME = "Acme 가을 캠페인"


def folder():
    folders.wait()
    return Path.home() / "Haven" / NAME


def state(api):
    folders.wait()
    return next(item for item in api.get("/folders")["projects"] if item["project"] == "acme")


def approve(api, board, **args):
    run = to_review(board, args={"request": "신제품", **args})
    decide(board, run, "pass", PASS)
    card = api.get("/runs/" + run["id"])["reason"]["approval_ids"][0]
    assert api.post(f"/approvals/{card}/approve")["run"]["status"] == "succeeded"
    folders.wait()
    return api.get("/approvals/" + card)["artifact_id"]


def test_only_human_approved_versions_and_their_own_review(acme, api, board):
    target = folder() / "1 기획"
    assert not any(p.is_dir() for p in folder().iterdir())
    empty = (folder() / "목차.md").read_text()
    draft = versions.save_draft(acme, USER, artifact_type="brief", title="수정 전", data=brief_data())["artifact_id"]
    assert (folder() / "목차.md").read_text() == empty
    versions.mark_checked(acme, USER, draft, 1)
    cards.request_changes(acme, USER, cards.create(acme, USER, draft, 1)["id"], "수정 필요")
    run = to_review(board)
    assert not target.exists()
    assert (folder() / "목차.md").read_text() == empty
    decide(board, run, "pass", PASS)
    assert not target.exists()
    index = (folder() / "목차.md").read_text()
    assert index == empty and "아직 사본 없음" not in index
    card, = cards.open_cards(acme)
    api.post(f"/approvals/{card['id']}/approve")
    folders.wait()
    first, = target.iterdir()
    doc = first.read_text()
    index = (folder() / "목차.md").read_text()
    assert "브리프 (2) v1.md" in index and "수정 전" not in index
    for word in (NAME, "브리프", "승인됨", PASS, "그대로 올림", "CMO 에이전트", "## 목표", "## 기간과 예산",
                 "30,000,000 KRW", "할인 문구 금지"):
        assert word in doc
    assert "schema_version" not in doc and card["artifact_id"] not in first.name
    approve(api, board, artifact_id=card["artifact_id"])
    assert first.read_text() == doc and len(list(target.glob("* v2.md"))) == 1
    assert state(api)["file_count"] == 4


def test_startup_catches_up_and_keeps_old_reviews_unknown(acme, monkeypatch, request):
    with monkeypatch.context() as patch:
        patch.setattr(folders, "refresh", lambda *args: None)
        approved_brief(acme)
        folders.wait()
    api = request.getfixturevalue("api")
    doc, = (folder() / "1 기획").glob("*.md")
    assert "검수 기록 없음" in doc.read_text() and "CMO 에이전트" in doc.read_text()
    assert state(api)["file_count"] == 3


def test_manual_edits_unknown_files_and_old_location_survive(acme, api, home):
    approved_brief(acme)
    doc, = (folder() / "1 기획").glob("*.md")
    mine = [doc, folder() / "목차.md", folder() / "읽어보기.md", folder() / "메모.md"]
    for path in mine:
        path.write_text("내 글")
    api.post("/folders/refill", {"project": "acme"})
    assert len(state(api)["preserved"]) == 3
    moved = api.put("/folders", {"root": str(home / "사본")})
    assert moved["previous_kept"] and moved["previous_root"] == str(home / "Haven")
    assert Path(moved["projects"][0]["path"]) == home / "사본" / NAME
    assert (home / "사본" / NAME / "목차.md").read_text() != "내 글"
    assert json.loads(layout.settings_file().read_text())["folder_root"] == moved["root"]
    api.put("/folders", {"root": moved["previous_root"]})
    assert all(path.read_text() == "내 글" for path in mine)
    doc.unlink()
    api.post("/folders/refill", {})
    assert "검수 기록 없음" in doc.read_text()
    assert all(path.read_text() == "내 글" for path in mine[1:])


def test_names_do_not_merge_and_rename_keeps_notes(api, acme, home):
    names = ["../a:b. ", ".CON", "NUL.txt", "LPT1", "...", "가" * 500, "가을", "가을", "A\x01\\B", "a/b"]
    for i, name in enumerate(names):
        projects.create(f"p{i}", name, USER)
    paths = [Path(item["path"]) for item in api.get("/folders")["projects"]]
    assert len({path.name.casefold() for path in paths}) == len(paths)
    for path in paths:
        assert path.parent == home / "Haven" and path.is_dir()
        assert path.name == unicodedata.normalize("NFC", path.name).strip(". ")
        assert not set(":\\\x01").intersection(path.name) and len(path.name.encode()) < 240
        assert path.stem.upper() not in {"CON", "NUL", "LPT1"}
    (folder() / "메모").write_text("내 글")
    projects.update("acme", {"name": "가을"}, USER)
    new = Path(state(api)["path"])
    assert new.name == "가을 (3)" and not folder().exists() and (new / "메모").read_text() == "내 글"
    before = {p: p.read_bytes() for p in new.rglob("*") if p.is_file()}
    projects.update("acme", {"status": "archived"}, USER)
    api.post("/folders/refill")
    assert before == {p: p.read_bytes() for p in new.rglob("*") if p.is_file()}


@pytest.mark.parametrize("failure", ["file", "symlink", "collision", "denied", "full", "missing"])
def test_failed_write_cannot_reject_review_or_approval(acme, api, board, home, failure, monkeypatch):
    from haven_marketing.folders import storage
    root = home / "사본"
    with monkeypatch.context() as patch:
        if failure == "file":
            root.write_text("내 파일")
        elif failure == "symlink":
            root.symlink_to(home)
        elif failure == "collision":
            root.mkdir()
            (root / NAME).write_text("내 파일")
        else:
            code = {"denied": errno.EACCES, "full": errno.ENOSPC, "missing": errno.ENOENT}[failure]

            def fail(*args, **kwargs):
                raise OSError(code, "사본 쓰기 실패")

            patch.setattr(storage, "put", fail)
        api.put("/folders", {"root": str(root)})
        approve(api, board)
        assert state(api)["last_error"]["message"]
        assert not (home / NAME).exists()
    if failure == "collision":
        assert (root / NAME).read_text() == "내 파일"
        (root / NAME).unlink()
    if root.is_symlink() or root.is_file():
        root.unlink()
    api.post("/folders/refill")
    assert state(api)["last_error"] is None and state(api)["file_count"] == 3
    assert PASS in next((root / NAME / "1 기획").glob("*.md")).read_text()


def test_unowned_collision_and_nested_link(acme, api, home):
    path = folder() / "목차.md"
    path.unlink()
    path.symlink_to(home / "밖")
    target = folder() / "1 기획"
    target.symlink_to(home)
    approved_brief(acme)
    assert state(api)["last_error"] and not (home / "밖").exists() and not list(home.glob("*.md"))
    target.unlink()
    target.mkdir()
    path.unlink()
    api.post("/folders/refill")
    doc, = target.iterdir()
    assert state(api)["last_error"] is None
    other = home / "다른 위치"
    other_doc = other / NAME / "1 기획" / doc.name
    other_doc.parent.mkdir(parents=True)
    other_doc.write_text("내 문서")
    api.put("/folders", {"root": str(other)})
    assert other_doc.read_text() == "내 문서" and state(api)["last_error"]


def test_rest_errors_and_fixture(api, acme, home, monkeypatch):
    for body in ({"root": ""}, {"root": f"{home}/../밖"}, {}):
        api.put("/folders", body, status=400)
    api.post("/folders/refill", {"project": "absent"}, status=404)
    api.post("/folders/refill", {"all": True}, status=400)
    seen = {"initial": api.get("/folders")}
    with monkeypatch.context() as patch:
        from threading import Event

        release = Event()
        real = folders.storage.put

        def hold(*args):
            assert release.wait(10)
            return real(*args)

        patch.setattr(folders.storage, "put", hold)
        try:
            approved_brief(acme)
            seen["pending"] = api.get("/folders")
            assert seen["pending"]["projects"][0]["pending"]
        finally:
            release.set()
            folders.wait()
    seen["filled"] = api.post("/folders/refill", {"project": "acme"})
    (folder() / "읽어보기.md").write_text("내 글")
    seen["edited"] = api.post("/folders/refill")
    bad = home / "일반파일"
    bad.write_text("내 파일")
    seen["failed"] = api.put("/folders", {"root": str(bad)})
    assert seen["filled"]["projects"][0]["last_error"] is None
    assert seen["edited"]["projects"][0]["preserved"] == ["읽어보기.md"]
    assert seen["failed"]["projects"][0]["last_error"]["message"]
    seen["moved"] = api.put("/folders", {"root": str(home / "사본")})
    path = records.location(home / "사본")
    path.write_text("{")
    seen["recovered"] = api.post("/folders/refill")
    assert seen["recovered"]["recovered"]
    for result in seen.values():
        for item in result["projects"]:
            for entry, key in [(item, "filled_at"), (item["last_error"], "at")]:
                if entry and entry[key]:
                    entry[key] = "2026-12-24T09:40:00.000+00:00"
    seen["relative"] = api.put("/folders", {"root": "./상대"}, status=400)
    seen["app_data"] = api.put("/folders", {"root": str(home / ".haven")}, status=400)
    seen = json.loads(json.dumps(seen, ensure_ascii=False).replace(str(home), "/home/example"))
    fixture = Path(__file__).resolve().parents[2] / "ui/test/folder-states.json"
    if os.environ.get("HAVEN_WRITE_UI_FIXTURES"):
        fixture.write_text(json.dumps(seen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert json.loads(fixture.read_text(encoding="utf-8")) == seen


def test_startup_is_background_and_one_broken_destination_does_not_stop_others(acme, api, home, monkeypatch):
    from threading import Event

    projects.create("next", "두 번째", USER)
    blocked = folder() / "목차.md"
    blocked.unlink()
    blocked.symlink_to(home / "바깥")
    second = home / "Haven/두 번째/목차.md"
    second.unlink()
    entered, release = Event(), Event()
    read = folders.list_results

    def slow(meta):
        if meta["slug"] == "acme":
            entered.set()
            assert release.wait(10)
        return read(meta)

    monkeypatch.setattr(folders, "list_results", slow)
    worker = folders.startup()
    try:
        assert entered.wait(5) and worker.is_alive()
        assert api.get("/health")["ok"]
    finally:
        release.set()
        worker.join(10)
    assert not worker.is_alive() and second.is_file() and state(api)["last_error"]
    second.unlink()
    api.post("/folders/refill")
    assert second.is_file() and not (home / "바깥").exists()


def test_repeating_refill_keeps_file_bytes_and_never_claims_a_user_file(acme, api):
    target = folder() / "1 기획"
    target.mkdir()
    path = target / "브리프 v1.md"
    path.write_text("내 글")
    approved_brief(acme)
    assert state(api)["last_error"] and path.read_text() == "내 글"
    api.post("/folders/refill")
    assert state(api)["last_error"] and path.read_text() == "내 글"
    assert "1 기획/브리프 v1.md" in state(api)["preserved"]
    path.unlink()
    first = api.post("/folders/refill")
    assert "승인됨" in path.read_text()
    before = {p: p.read_bytes() for p in folder().rglob("*") if p.is_file()}
    assert api.post("/folders/refill") == first
    assert before == {p: p.read_bytes() for p in folder().rglob("*") if p.is_file()}


def test_default_root_is_not_written_to_settings(api, home):
    before = layout.settings_file().read_bytes() if layout.settings_file().exists() else None
    folders.startup()
    folders.wait()
    assert api.get("/folders")["root"] == str(home / "Haven")
    after = layout.settings_file().read_bytes() if layout.settings_file().exists() else None
    assert after == before and b"folder_root" not in (after or b"")


def test_test_guard_rejects_an_escaping_setting(monkeypatch):
    import runpy
    import subprocess

    scripts = Path(__file__).resolve().parents[2] / "scripts"
    guard = scripts / "check-folder-root.py"
    with pytest.raises(SystemExit, match="격리 HOME"):
        runpy.run_path(str(guard))
    nested = subprocess.check_output([scripts / "new-home.sh"], text=True).strip()
    try:
        monkeypatch.setenv("HOME", nested)
        runpy.run_path(str(guard))
        path = layout.settings_file()
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"folder_root": str(Path(nested).parent / "밖")}))
        with pytest.raises(SystemExit, match="격리 HOME"):
            runpy.run_path(str(guard))
    finally:
        subprocess.run([scripts / "remove-temp.sh", nested], check=True)
