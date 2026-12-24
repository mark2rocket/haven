"""한 번 확정된 작업은 새 사건이 없어도 켜진 앱에서 사본으로 따라잡는다."""
import time
from threading import Event, current_thread

from conftest import approved_brief
from test_folders import NAME
from test_review import USER

from haven_marketing import folders
from haven_marketing.folders import follow, records
from haven_marketing.state import layout, projects
from haven_marketing.state.workspace import Workspace


def wait_for_copy(path):
    end = time.monotonic() + 6
    while not path.exists() and time.monotonic() < end:
        time.sleep(0.05)
    assert path.is_file()
    folders.wait()


def test_catalog_error_retries_the_same_approval_without_another_event(acme, api, home, monkeypatch):
    failed = Event()
    original = records.catalog

    def fail_once(root):
        if current_thread().name == "haven-folder-events" and not failed.is_set():
            failed.set()
            raise OSError("한 번만 읽기 실패")
        return original(root)

    # 확정한 작업자가 끝난 상황. 앱은 기동할 때 받은 예약 함수를 계속 쓴다.
    monkeypatch.setattr(folders, "schedule", lambda slug: None)
    monkeypatch.setattr(records, "catalog", fail_once)
    approved_brief(acme)
    assert failed.wait(4)
    wait_for_copy(home / "Haven" / NAME / "1 기획/브리프 v1.md")
    assert not api.get("/folders")["projects"][0]["pending"]


def test_unreadable_project_does_not_hide_later_project(acme, api, home, monkeypatch):
    projects.create("next", "두 번째", USER)
    monkeypatch.setattr(folders, "schedule", lambda slug: None)
    broken = layout.state_log_file("acme")
    original = type(broken).open

    def deny(path, *args, **kwargs):
        if path == broken and current_thread().name == "haven-folder-events":
            raise PermissionError("첫 프로젝트만 거부")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(type(broken), "open", deny)
    approved_brief(acme)
    approved_brief(Workspace("next"))
    wait_for_copy(home / "Haven/두 번째/1 기획/브리프 v1.md")
    assert not (home / "Haven" / NAME / "1 기획").exists()
    monkeypatch.setattr(type(broken), "open", original)
    wait_for_copy(home / "Haven" / NAME / "1 기획/브리프 v1.md")


def test_recorded_position_precedes_the_snapshot(acme, api, home, monkeypatch):
    follow.stop()
    monkeypatch.setattr(folders, "schedule", lambda slug: None)
    read = folders.list_results

    def approve_after_snapshot(meta):
        items = read(meta)
        approved_brief(acme)
        return items

    with monkeypatch.context() as patch:
        patch.setattr(folders, "list_results", approve_after_snapshot)
        item, = api.post("/folders/refill")["projects"]
        assert item["pending"] and item["file_count"] == 2
    item, = api.post("/folders/refill")["projects"]
    assert not item["pending"] and item["file_count"] == 3


def test_index_removal_waits_for_the_last_background_reader(acme, monkeypatch):
    from threading import Thread

    from conftest import delete_index

    reading, release, deleted = Event(), Event(), Event()
    original = folders.list_results

    def slow_read(meta):
        reading.set()
        assert release.wait(10)
        return original(meta)

    def remove():
        delete_index()
        deleted.set()

    monkeypatch.setattr(folders, "list_results", slow_read)
    folders.schedule(acme.project)
    assert reading.wait(5)
    worker = Thread(target=remove)
    worker.start()
    try:
        assert not deleted.wait(0.25)
    finally:
        release.set()
        worker.join(10)
    folders.wait()
    assert deleted.is_set() and not list(layout.db_file().parent.glob("haven.sqlite*"))
