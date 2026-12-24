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


def test_first_read_failure_does_not_skip_the_rest_of_one_poll(acme, api, monkeypatch):
    follow.stop()
    monkeypatch.setattr(folders, "schedule", lambda slug: None)
    projects.create("next", "두 번째", USER)
    approved_brief(acme)
    approved_brief(Workspace("next"))
    read = follow.log.read_from
    seen, queued = [], []

    def fail_first(path, *args):
        seen.append(path.parent.name)
        if len(seen) == 1:
            raise PermissionError("먼저 읽는 프로젝트 거부")
        return read(path, *args)

    monkeypatch.setattr(follow.log, "read_from", fail_first)
    follow._listen(Polls(1), queued.append)
    assert set(seen) == {"acme", "next"} and queued == seen[1:]


class Polls:
    def __init__(self, seconds):
        self.seconds = seconds
        self.now = 0

    def wait(self, delay):
        self.now += delay
        return self.now > self.seconds


def test_repeated_save_failure_slows_down_and_recovers_without_new_events(acme, api, monkeypatch, caplog):
    follow.stop()
    monkeypatch.setattr(folders, "schedule", lambda slug: None)
    projects.create("next", "두 번째", USER)
    approved_brief(acme)
    clock = Polls(130)
    monkeypatch.setattr(follow, "monotonic", lambda: clock.now, raising=False)
    attempts, other = [], []
    write = folders.atomic_write

    def save(path, data):
        if path.parent == layout.folder_records_dir() and clock.now < 100:
            raise PermissionError("목록 저장 실패")
        write(path, data)

    def update(slug):
        if slug == "next":
            other.append(clock.now)
            folders.refresh(slug)
            return
        if not attempts:
            approved_brief(Workspace("next"))
        attempts.append(clock.now)
        with monkeypatch.context() as patch:
            patch.setattr(folders, "atomic_write", save)
            folders.refresh(slug)

    follow._listen(clock, update)
    assert attempts == [1, 3, 7, 15, 31, 63, 123]
    assert other == [2]
    assert sum(bool(record.exc_info) for record in caplog.records) == 1
    item = next(i for i in api.get("/folders")["projects"] if i["project"] == "acme")
    assert item["file_count"] == 3 and not item["pending"] and not item["last_error"]
    # 회복한 뒤의 새 오류는 처음부터 다시 센다.
    approved_brief(acme)
    clock = Polls(3)
    follow._listen(clock, update)
    assert attempts[-2:] == [1, 3]
    assert sum(bool(record.exc_info) for record in caplog.records) == 2
    items = api.post("/folders/refill", {"project": "acme"})["projects"]
    assert all(not i["last_error"] and not i["pending"] for i in items)


def test_poll_does_not_queue_an_immediate_retry_while_saving(acme, monkeypatch):
    folders.wait()
    callbacks = []
    monkeypatch.setattr(follow, "start", callbacks.append)
    folders.startup(watch=True).join()
    saving, release = Event(), Event()
    attempts = []

    def fail(path, data):
        attempts.append(path)
        saving.set()
        assert release.wait(5)
        raise PermissionError("느린 디스크")

    with monkeypatch.context() as patch:
        patch.setattr(folders, "atomic_write", fail)
        folders.schedule("acme")
        try:
            assert saving.wait(5)
            callbacks[0]("acme")
        finally:
            release.set()
            folders.wait()
    assert len(attempts) == 1
    folders.refresh("acme")


def test_catalog_retries_are_bounded_and_log_only_changed_errors(acme, monkeypatch, caplog):
    folders.wait()
    clock = Polls(124)
    original = records.catalog
    attempts = []

    def unavailable(root):
        attempts.append(clock.now)
        if clock.now < 30:
            raise PermissionError("읽기 권한 없음")
        if clock.now < 100:
            raise OSError("디스크 분리")
        return original(root)

    monkeypatch.setattr(records, "catalog", unavailable)
    follow._listen(clock, folders.refresh)
    assert attempts == [1, 3, 7, 15, 31, 63, 123]
    assert sum(bool(record.exc_info) for record in caplog.records) == 2
