"""폴더 이름을 예약한 사실만으로 기존 폴더를 관리하지 않는다."""
from pathlib import Path

import pytest
from test_folders import NAME, folder, state
from test_review import USER

from haven_marketing import folders
from haven_marketing.folders import storage
from haven_marketing.state import projects


@pytest.mark.parametrize("empty", [False, True])
def test_reserved_name_is_not_proof_of_creation(api, home, monkeypatch, empty):
    folders.follow.stop()
    mine = home / "Haven" / NAME
    mine.mkdir(parents=True)
    if not empty:
        (mine / "메모").write_text("내 글")

    def interrupted(*args):
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(storage, "project_directory", interrupted)
        with pytest.raises(SystemExit):
            projects.create("acme", NAME, USER)
    api.post("/folders/refill")
    assert "이미 있습니다" in state(api)["last_error"]["message"]
    assert not (mine / "목차.md").exists()
    projects.update("acme", {"name": "다른 이름"}, USER)
    assert mine.is_dir()
    assert sorted(p.name for p in mine.iterdir()) == ([] if empty else ["메모"])
    assert Path(state(api)["path"]).name == "다른 이름"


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
