"""state_log.jsonl(부록 J): 줄 모양, 가리기, 끊긴 쓰기, 여러 프로세스의 동시 쓰기."""
from __future__ import annotations

import json

import pytest
from conftest import delete_index, dump_index, run_workers

from haven_marketing.state import index, layout, log, projects
from haven_marketing.state.workspace import Ctx, StateError, Workspace

SYSTEM = Ctx(actor="system")


def read_log(project: str) -> list[dict]:
    return [json.loads(line) for line in layout.state_log_file(project).read_text(encoding="utf-8").splitlines()]


def link_thread(workspace: Workspace, session: str, ctx: Ctx = SYSTEM) -> None:
    with workspace.write(ctx) as tx:
        tx.emit("thread.linked", {"kind": "thread", "id": session}, detail={"agent": "haven-cmo"})


@pytest.fixture
def workspace() -> Workspace:
    projects.create("acme", "Acme 가을 캠페인", SYSTEM)
    return Workspace("acme")


def test_a_line_carries_the_appendix_fields(workspace):
    ctx = Ctx(actor="agent", agent="haven-content", origin="routine", run_id="run_1")
    link_thread(workspace, "session-1", ctx)
    line = read_log("acme")[-1]
    assert set(line) == {
        "seq", "txn", "txn_len", "ts", "actor", "agent", "origin", "action", "target", "run_id", "hashes", "result", "detail",
    }
    assert (line["seq"], line["txn"], line["txn_len"]) == (2, 2, 1)
    assert (line["actor"], line["agent"], line["origin"], line["run_id"]) == ("agent", "haven-content", "routine", "run_1")
    assert (line["action"], line["result"]) == ("thread.linked", "ok")


def test_values_outside_the_enums_are_refused(workspace):
    for ctx, action in ((Ctx(actor="robot"), "thread.linked"), (Ctx(origin="cron"), "thread.linked"), (SYSTEM, "thread.made")):
        with pytest.raises(ValueError), workspace.write(ctx) as tx:
            tx.emit(action, {"kind": "thread", "id": "s"})
    assert len(read_log("acme")) == 1  # 프로젝트를 만든 줄뿐


def test_writing_to_a_project_that_does_not_exist_is_refused():
    with pytest.raises(StateError, match="없는 프로젝트"), Workspace("ghost").write(SYSTEM):
        pass
    with pytest.raises(ValueError, match="형식"):
        Workspace("../escape")


@pytest.mark.parametrize(("text", "expected"), [
    ("링크(https://example.org:8443)를", "링크(https://example.org:8443)를"),
    ("[https://[::1]:8443]", "[https://[::1]:8443]"),
    ("(HTTPS://me:pw@EXAMPLE.org:8443?q=한+글&%73ig=bad&x=a%20b&q=나)를",
     "(HTTPS://***@EXAMPLE.org:8443?q=한+글&%73ig=***&x=a%20b&q=나)를"),
    ("(https://x:8443?q=봄+여름&sig=bad)를", "(https://x:8443?q=봄+여름&sig=***)를"),
    ("https://me:pw@host:bad/?token=bad&flag", "https://***@host:bad/?token=***&flag"),
    ("https://me:pw@[bad?key=bad", "https://***@[bad?key=***"),
])
def test_url_mask_preserves_non_secret_spelling_even_when_repeated(text, expected):
    assert log.mask(text) == expected
    assert log.mask(expected) == expected


def test_secrets_are_masked_before_they_reach_the_log(workspace):
    with workspace.write(SYSTEM) as tx:
        tx.emit(
            "tool.denied",
            {"kind": "url", "id": "https://user:hunter2@example.com/p?utm_source=meta&access_token=abc123&sig=zz"},
            result="refused",
            detail={"api_key": "sk-live-1", "note": "see https://example.com/?token=t0p&q=1", "headers": {"Authorization": "Bearer x"}},
        )
    text = layout.state_log_file("acme").read_text(encoding="utf-8")
    for secret in ("hunter2", "abc123", "sk-live-1", "t0p", "Bearer x", "zz"):
        assert secret not in text
    line = read_log("acme")[-1]
    assert line["target"]["id"] == "https://***@example.com/p?utm_source=meta&access_token=***&sig=***"
    assert line["detail"]["note"] == "see https://example.com/?token=***&q=1"


def test_masking_goes_by_the_end_of_the_key_so_token_lists_and_counts_stay_readable(workspace):
    """사소 17: `tokens`, `token_count` 처럼 비밀 값이 아닌 키는 가리지 않는다. 비밀 값 키는 접두가 붙어도 가린다."""
    with workspace.write(SYSTEM) as tx:
        tx.emit("check.failed", {"kind": "step", "id": "compose"}, result="failed", detail={
            "tokens": {"brand": "acme", "channel": "meta"}, "token_count": 4, "cookies_enabled": True,
            "accessToken": "a1", "client_secret": "s1", "refresh-token": "r1", "password": "p1", "session_cookie": "c1",
        })
    detail = read_log("acme")[-1]["detail"]
    assert detail["tokens"] == {"brand": "acme", "channel": "meta"} and detail["token_count"] == 4
    assert detail["cookies_enabled"] is True
    assert {detail[key] for key in ("accessToken", "client_secret", "refresh-token", "password", "session_cookie")} == {"***"}


def test_a_failed_write_leaves_no_line_and_no_index_row(workspace):
    with pytest.raises(RuntimeError), workspace.write(SYSTEM) as tx:
        tx.emit("thread.linked", {"kind": "thread", "id": "session-x"}, detail={})
        raise RuntimeError("단계 도중 실패")
    assert len(read_log("acme")) == 1
    assert dump_index()["thread_link"] == []


def test_a_torn_last_line_is_ignored_and_cut_by_the_next_write(workspace):
    link_thread(workspace, "session-1")
    path = layout.state_log_file("acme")
    good = path.read_bytes()
    path.write_bytes(good + b'{"seq":3,"txn":3,"txn_len":1,"action":"thread.li')  # 쓰다 죽은 줄
    with workspace.read() as db:
        assert [row["session_id"] for row in db.execute("SELECT session_id FROM thread_link")] == ["session-1"]
    link_thread(workspace, "session-2")
    assert [line["seq"] for line in read_log("acme")] == [1, 2, 3]
    assert path.read_bytes().startswith(good) and b"thread.li\n" not in path.read_bytes()


def test_a_group_shorter_than_its_length_is_dropped_whole(workspace):
    path = layout.state_log_file("acme")
    good = path.read_bytes()
    # 3줄짜리 묶음 가운데 2줄만 붙고 죽었다.
    lines = [
        log.build_line(seq=seq, ts=log.now(), actor="system", origin="user", action="thread.linked",
                       target={"kind": "thread", "id": f"half-{seq}"})
        for seq in (2, 3)
    ]
    with path.open("ab") as file:
        for line in lines:
            file.write(json.dumps({**line, "txn": 2, "txn_len": 3}).encode() + b"\n")
    with workspace.read() as db:
        assert db.execute("SELECT COUNT(*) FROM thread_link").fetchone()[0] == 0
    link_thread(workspace, "session-after")
    assert [(line["seq"], line["target"]["id"]) for line in read_log("acme")] == [(1, "acme"), (2, "session-after")]
    assert path.read_bytes().startswith(good)


def test_damage_before_the_end_stops_replay(workspace):
    link_thread(workspace, "session-1")
    link_thread(workspace, "session-2")
    path = layout.state_log_file("acme")
    rows = path.read_bytes().splitlines(keepends=True)

    path.write_bytes(rows[0] + b"{not json}\n" + rows[2])
    delete_index()
    with pytest.raises(log.LogCorrupt, match="읽을 수 없다"), workspace.read():
        pass

    path.write_bytes(rows[0] + rows[2])  # 가운데 줄이 빠졌다
    delete_index()
    with pytest.raises(log.LogCorrupt, match="이어지지 않는다"), workspace.read():
        pass

    path.write_bytes(rows[0])  # 인덱스가 본 것보다 로그가 짧다
    delete_index()
    path.write_bytes(b"".join(rows))
    with workspace.read():
        pass
    path.write_bytes(rows[0])
    with pytest.raises(log.LogCorrupt, match="줄었다.*doctor --reindex"), workspace.read():  # 검증 발견 2: 고치는 방법을 알린다
        pass


WORKER = """
import sys
from haven_marketing.state.workspace import Ctx, Workspace
number, count = sys.argv[1], int(sys.argv[2])
workspace = Workspace("acme")
for step in range(count):
    with workspace.write(Ctx(actor="agent", agent=f"worker-{number}")) as tx:
        # 한 동작이 두 줄을 내는 묶음. 다른 프로세스의 줄이 사이에 끼면 안 된다.
        tx.emit("thread.linked", {"kind": "thread", "id": f"w{number}-s{step}"}, detail={"agent": f"worker-{number}"})
        tx.emit("tool.denied", {"kind": "tool", "id": f"w{number}-s{step}"}, result="refused")
"""


def test_processes_writing_at_once_keep_the_log_whole(workspace):
    workers, steps = 6, 15
    run_workers(WORKER, workers, str(steps))
    lines = read_log("acme")
    assert [line["seq"] for line in lines] == list(range(1, 2 + workers * steps * 2))
    groups = lines[1:]
    for first, second in zip(groups[0::2], groups[1::2]):
        assert first["txn"] == second["txn"] == first["seq"] and first["txn_len"] == 2
        assert first["target"]["id"] == second["target"]["id"]  # 묶음이 섞이지 않았다
    live = dump_index()
    assert len(live["thread_link"]) == workers * steps
    delete_index()
    index.reindex()
    assert dump_index() == live
