"""확정 기록과 사본의 처리 시간은 서로 독립이다."""
import errno
import json
import os
from datetime import datetime
from pathlib import Path
from threading import Event, Thread
from zoneinfo import ZoneInfo

from conftest import approved_brief, brief_data
from test_folders import NAME, folder, state
from test_review import USER

from haven_marketing import folders
from haven_marketing.approvals import cards
from haven_marketing.folders import storage
from haven_marketing.state import layout, projects, versions


def record():
    path, = layout.folder_records_dir().glob("*.json")
    return path


def test_recover_after_writing_but_before_committing_the_manifest(acme, api, monkeypatch):
    original = folders.atomic_write
    target = folder() / "1 기획/브리프 v1.md"

    def crash(path, data):
        if (Path.home() / "Haven" / NAME / "1 기획/브리프 v1.md").exists() and path.parent == layout.folder_records_dir():
            raise OSError(errno.ENOSPC, "기록 중단")
        original(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(folders, "atomic_write", crash)
        approved_brief(acme)
        folders.wait()
    assert target.is_file()
    assert "공간" in state(api)["last_error"]["message"]
    api.post("/folders/refill")
    assert not state(api)["last_error"] and state(api)["file_count"] == 3
    current = record().read_bytes()
    projects.update("acme", {"name": "바꾼 이름"}, USER)
    record().write_bytes(current)
    api.post("/folders/refill")
    assert not state(api)["last_error"]
    assert (Path(state(api)["path"]) / target.relative_to(folder())).is_file()


def test_quarantine_broken_record_preserves_unknown_and_modified_files(acme, api):
    approved_brief(acme)
    api.post("/folders/refill")
    original = folder() / "1 기획/브리프 v1.md"
    note = folder() / "읽어보기.md"
    note.write_text("내가 고친 글")
    path = record()
    path.write_text('{"acme":')
    assert api.get("/folders")["recovered"]
    assert any(p.is_file() and p.read_text() == '{"acme":' for p in path.parent.iterdir())
    api.post("/folders/refill")
    assert not state(api)["last_error"] and "읽어보기.md" in state(api)["preserved"]
    assert note.read_text() == "내가 고친 글"
    assert "승인됨" in original.read_text()
    api.post("/folders/refill")
    assert not state(api)["last_error"] and "읽어보기.md" in state(api)["preserved"]


def test_slow_copy_blocks_neither_approval_nor_another_project(acme, api, monkeypatch):
    projects.create("next", "다음", USER)
    draft = versions.save_draft(acme, USER, artifact_type="brief", title="예약", data=brief_data())
    aid = draft["artifact_id"]
    versions.mark_checked(acme, USER, aid, 1)
    card = cards.create(acme, USER, aid, 1)["id"]
    entered, release, responded, other = Event(), Event(), Event(), Event()
    put = storage.put

    def slow(parent, path, data, entry):
        if path.name == "브리프 v1.md":
            entered.set()
            assert release.wait(15)
        return put(parent, path, data, entry)

    def approve():
        api.post(f"/approvals/{card}/approve")
        responded.set()

    def refill():
        api.post("/folders/refill", {"project": "next"})
        other.set()

    monkeypatch.setattr(storage, "put", slow)
    first, second = Thread(target=approve), Thread(target=refill)
    first.start()
    try:
        assert entered.wait(5)
        second.start()
        assert responded.wait(2) and other.wait(2)
    finally:
        release.set()
        first.join()
        if second.ident:
            second.join()


def test_archived_failure_can_be_retried(acme, api, monkeypatch):
    with monkeypatch.context() as patch:
        def fail(*args):
            raise PermissionError(errno.EACCES, "거부")

        patch.setattr(storage, "put", fail)
        approved_brief(acme)
        projects.update("acme", {"status": "archived"}, USER)
        assert state(api)["last_error"]
    api.post("/folders/refill")
    assert state(api)["last_error"] is None
    assert (folder() / "1 기획/브리프 v1.md").is_file()


def test_no_device_number_and_no_hard_link_required(home, api, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "링크 미지원")

    monkeypatch.setattr(storage.os, "link", fail)
    projects.create("acme", NAME, USER)
    assert "identity" not in json.loads(record().read_text())["acme"]
    assert not state(api)["last_error"] and (folder() / "목차.md").exists()


def test_unwritable_file_leaves_no_empty_categories(acme, api, monkeypatch):
    original = os.open

    def fail_temp(path, flags, *args, **kwargs):
        if flags & os.O_EXCL and kwargs.get("dir_fd") is not None:
            raise OSError(errno.ENOSPC, "용량 부족")
        return original(path, flags, *args, **kwargs)

    monkeypatch.setattr(storage.os, "open", fail_temp)
    approved_brief(acme)
    api.post("/folders/refill")
    assert state(api)["last_error"] and not (folder() / "1 기획").exists()


def test_times_and_real_root(acme, api, home):
    stamp = datetime.fromisoformat(state(api)["filled_at"]).astimezone(ZoneInfo("Asia/Seoul"))
    for name in ("목차.md", "읽어보기.md"):
        assert stamp.strftime("%Y-%m-%d %H:%M") in (folder() / name).read_text()
    alias = home / "앱"
    alias.symlink_to(layout.haven_home())
    api.put("/folders", {"root": str(alias / "내부")}, status=400)
    if Path("/System/Volumes/Data").exists():
        api.put("/folders", {"root": "/System/Volumes/Data" + str(layout.haven_home())}, status=400)


def test_quarantine_keeps_project_names_and_does_not_claim_future_directories(acme, api, home):
    projects.create("aaa", NAME, USER)
    paths = {item["project"]: item["path"] for item in api.get("/folders")["projects"]}
    record().write_text("{")
    assert {item["project"]: item["path"] for item in api.post("/folders/refill")["projects"]} == paths
    other = home / "Haven/다른 사람"
    other.mkdir()
    projects.create("new", other.name, USER)
    assert not list(other.iterdir())
    assert next(item for item in api.get("/folders")["projects"] if item["project"] == "new")["last_error"]


def test_unwritable_new_project_leaves_no_empty_directory(home, monkeypatch, api):
    def fail(*args):
        raise PermissionError(errno.EACCES, "거부")

    monkeypatch.setattr(storage, "put", fail)
    projects.create("acme", NAME, USER)
    assert state(api)["last_error"] and not folder().exists()


def test_invalid_manifest_with_valid_json(acme, api):
    path = record()
    path.write_text('{"acme":{"preserved":false,"files":{"목차.md":15}}}')
    assert api.get("/folders")["recovered"]
    api.post("/folders/refill")
    assert state(api)["file_count"] == 2 and not state(api)["last_error"]
