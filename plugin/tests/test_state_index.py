"""인덱스 DB: 로그를 재생하면 같은 내용이 된다(부록 A·G)."""
from __future__ import annotations

from conftest import delete_index, dump_index

from haven_marketing.state import index, layout, projects
from haven_marketing.state.workspace import Ctx, Workspace

USER = Ctx(actor="user")


def test_layout_puts_everything_under_dot_haven(home):
    assert layout.haven_home() == home / ".haven"
    assert layout.db_file() == home / ".haven/db/haven.sqlite"
    assert layout.state_log_file("acme") == home / ".haven/workspaces/acme/state_log.jsonl"
    assert layout.version_dir("acme", "asset", "cr0001", 3) == home / ".haven/workspaces/acme/artifacts/asset/cr0001/v3"
    assert layout.run_dir("acme", "run_1") == home / ".haven/workspaces/acme/runs/run_1"


def test_project_file_holds_the_meta_and_the_index_row_comes_from_the_log():
    meta = projects.create("acme", "Acme 가을 캠페인", USER)
    assert meta == projects.load("acme")
    assert (meta["id"], meta["slug"], meta["status"], meta["currency"], meta["market"]) == ("acme", "acme", "active", "KRW", "KR")
    projects.update("acme", {"status": "paused", "name": "Acme 겨울"}, USER)
    with Workspace("acme").read() as db:
        row = dict(db.execute("SELECT * FROM project").fetchone())
    assert (row["name"], row["status"], row["created_at"]) == ("Acme 겨울", "paused", meta["created_at"])


def test_an_index_deleted_or_emptied_comes_back_the_same_from_the_log():
    for slug in ("acme", "globex"):
        projects.create(slug, slug.title(), USER)
        with Workspace(slug).write(Ctx(actor="agent", agent="haven-cmo", run_id="run_1")) as tx:
            tx.emit("thread.linked", {"kind": "thread", "id": f"{slug}-session"}, detail={"agent": "haven-cmo"})
    projects.update("globex", {"status": "archived"}, USER)
    live = dump_index()
    assert len(live["project"]) == 2 and len(live["thread_link"]) == 2

    delete_index()  # 파일을 지운다: 다음 접근이 로그에서 다시 만든다
    with Workspace("acme").read(), Workspace("globex").read():
        pass
    assert dump_index() == live

    report = index.reindex()  # doctor --reindex: 행을 비우고 처음부터 재생한다
    assert report["projects"] == {"acme": 2, "globex": 3}
    assert dump_index() == live


def test_one_session_can_link_several_artifact_versions():
    """한 실행의 세션이 산출물 둘(네이밍 표와 UTM 표)을 만든다. 뒤의 연결이 앞의 것을 지우면 안 된다."""
    projects.create("acme", "Acme", USER)
    links = [("art_naming", 1), ("art_utm", 1), ("art_naming", 1), (None, None), ("art_naming", 2)]
    for artifact_id, version in links:
        with Workspace("acme").write(Ctx(actor="agent", agent="haven-producer", run_id="run_1")) as tx:
            tx.emit("thread.linked", {"kind": "thread", "id": "session-1"},
                    detail={"agent": "haven-producer", "artifact_id": artifact_id, "version": version})
    with Workspace("acme").read() as db:
        rows = sorted((row["artifact_id"] or "", row["version"] or 0, row["run_id"]) for row in db.execute("SELECT * FROM thread_link"))
    assert rows == [("", 0, "run_1"), ("art_naming", 1, "run_1"), ("art_naming", 2, "run_1"), ("art_utm", 1, "run_1")]
    live = dump_index()
    delete_index()
    index.reindex()
    assert dump_index() == live


def test_a_line_written_but_not_yet_indexed_is_picked_up(monkeypatch):
    projects.create("acme", "Acme", USER)
    live = dump_index()
    # 로그에는 붙었는데 DB 커밋 전에 죽은 경우를 만든다: 줄을 로그에만 붙인다.
    from haven_marketing.state import log

    line = log.build_line(seq=2, ts=log.now(), actor="system", origin="user", action="thread.linked",
                          target={"kind": "thread", "id": "late"}, detail={"agent": "haven-cmo"})
    log.append(layout.state_log_file("acme"), [line])
    assert dump_index() == live  # 아직 모른다
    with Workspace("acme").read() as db:
        assert db.execute("SELECT session_id FROM thread_link").fetchone()[0] == "late"
