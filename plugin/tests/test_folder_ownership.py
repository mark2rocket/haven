"""프로젝트 폴더와 사본을 이어받을 때 사용자 항목을 보호한다."""
from pathlib import Path

import pytest
from test_folders import NAME, folder, state
from test_review import USER

from haven_marketing import folders
from haven_marketing.folders import storage
from haven_marketing.state import projects


@pytest.mark.parametrize("note", ["메모", ".숨김", None])
def test_only_an_empty_directory_can_resume_a_reservation(api, home, monkeypatch, note):
    folders.follow.stop()
    mine = home / "Haven" / NAME
    if note:
        mine.mkdir(parents=True)
        (mine / note).write_text("내 글")

    mkdir = storage.os.mkdir

    def interrupt_before_mkdir(*args):
        raise SystemExit

    def interrupt_after_mkdir(name, *args, **kwargs):
        mkdir(name, *args, **kwargs)
        if name == NAME:
            raise SystemExit

    with monkeypatch.context() as patch:
        if note:
            patch.setattr(storage, "project_directory", interrupt_before_mkdir)
        else:
            patch.setattr(storage.os, "mkdir", interrupt_after_mkdir)
        with pytest.raises(SystemExit):
            projects.create("acme", NAME, USER)
    assert mine.is_dir()
    api.post("/folders/refill")
    if not note:
        assert not state(api)["last_error"] and (mine / "목차.md").is_file()
        return
    message = state(api)["last_error"]["message"]
    assert "이미 있습니다" in message and "옮기" in message and "다시 채우기" in message
    assert not (mine / "목차.md").exists()
    projects.update("acme", {"name": "다른 이름"}, USER)
    assert mine.is_dir()
    assert [p.name for p in mine.iterdir()] == [note] and (mine / note).read_text() == "내 글"
    assert Path(state(api)["path"]).name == "다른 이름"


def test_empty_directory_without_an_earlier_reservation_is_never_claimed(api, home):
    mine = home / "Haven" / NAME
    mine.mkdir(parents=True)
    projects.create("acme", NAME, USER)
    for _ in range(2):
        api.post("/folders/refill")
        assert state(api)["path"] is None and "이미 있습니다" in state(api)["last_error"]["message"]
        assert not list(mine.iterdir())


def test_directory_identity_saved_before_first_copy(api, home, monkeypatch):
    folders.follow.stop()
    mine = home / "Haven" / NAME

    def interrupt(*args):
        (mine / "메모").write_text("작성 중")
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(storage, "put", interrupt)
        with pytest.raises(SystemExit):
            projects.create("acme", NAME, USER)
    api.post("/folders/refill")
    assert not state(api)["last_error"] and (mine / "목차.md").is_file()
    assert (mine / "메모").read_text() == "작성 중"


def test_unassigned_names_have_no_open_path(home, api):
    blocked = home / "파일"
    blocked.write_text("내 글")
    api.put("/folders", {"root": str(blocked)})
    for slug in ("aaa", "bbb"):
        projects.create(slug, NAME, USER)
    items = api.get("/folders")["projects"]
    assert len(items) == 2 and all(i["path"] is None and i["last_error"] for i in items)
    paths = [i["path"] for i in api.put("/folders", {"root": str(home / "Haven")})["projects"]]
    assert len(set(paths)) == 2 and all(Path(p).is_dir() for p in paths)


def test_explain_and_recover_from_directory_replacement(acme, api):
    target = folder()
    restored = target.with_name("백업")
    target.rename(restored)
    target.mkdir()
    (target / "메모").write_text("내 글")
    api.post("/folders/refill")
    message = state(api)["last_error"]["message"]
    assert "옮기" in message and "다시 채우기" in message
    other = target.with_name("내 폴더")
    target.rename(other)
    api.post("/folders/refill")
    assert not state(api)["last_error"] and (target / "목차.md").is_file()
    assert (other / "메모").read_text() == "내 글"


@pytest.mark.parametrize("existing", [False, True])
def test_two_interruptions_keep_ownership_only_of_unchanged_guides(api, monkeypatch, existing):
    from conftest import approved_brief

    from haven_marketing.folders import records
    from haven_marketing.state.workspace import Workspace

    folders.follow.stop()
    monkeypatch.setattr(folders, "schedule", lambda slug: None)
    if existing:
        projects.create("acme", NAME, USER)
        approved_brief(Workspace("acme"))

    def stop(*args, **kwargs):
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(records, "remember", stop)
        patch.setattr(folders.log, "now", lambda: "2030-01-01T01:00:00.000+00:00")
        with pytest.raises(SystemExit):
            if existing:
                folders.refresh("acme")
            else:
                projects.create("acme", NAME, USER)

    replace = storage.os.replace

    def stop_before_index(src, dst, **kwargs):
        if dst == "목차.md":
            stop()
        return replace(src, dst, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "replace", stop_before_index)
        patch.setattr(folders.log, "now", lambda: "2030-01-01T02:00:00.000+00:00")
        with pytest.raises(SystemExit):
            folders.refresh("acme")
    guide = folder() / "읽어보기.md"
    if existing:
        guide.write_text("내가 수정")
    approved_brief(Workspace("acme"))
    for _ in range(2):
        item, = api.post("/folders/refill")["projects"]
        assert not item["last_error"] and item["preserved"] == ([guide.name] if existing else [])
        if existing:
            assert guide.read_text() == "내가 수정"
        assert (folder() / "목차.md").read_text().count("1 기획/브리프") == 1 + existing
