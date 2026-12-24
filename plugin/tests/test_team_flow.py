"""부록 B·C·F. 도구와 REST에서 본 원문, 실제 응답, 실행별 흐름 및 이전 로그 재생."""
from __future__ import annotations

import json
import sys
from contextlib import closing, nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from appendix import section
from conftest import approved_brief, brief_data, read_log

from haven_marketing import hermes_host, settings
from haven_marketing.calc.brief import differences
from haven_marketing.hooks import answer_format
from haven_marketing.roster import load_roster
from haven_marketing.runner import engine
from haven_marketing.state import index, layout

FLOW = "/projects/acme/team-flow"
START = {"playbook": "brief.create", "project": "acme", "args": {"request": "전환 브리프"}}
DRAFT = {k: v for k, v in brief_data().items() if k not in ("schema_version", "playbook_version")}


def transcript(monkeypatch, sessions):
    def read(session, page):
        rows = sessions[session]
        if page.latest:
            rows = list(reversed(rows))
        selected = rows[page.offset:page.offset + page.limit]
        return tuple(reversed(selected)) if page.latest else selected

    store = SimpleNamespace(messages=SimpleNamespace(read_transcript=read))
    monkeypatch.setitem(sys.modules, "persistence_assembly", SimpleNamespace(
        open_persistence_reader=lambda path: nullcontext(store), profile_scope=lambda: SimpleNamespace(profile_dir="active")))
    monkeypatch.setitem(sys.modules, "persistence.conversation.messages", SimpleNamespace(
        TranscriptRead=lambda **kw: SimpleNamespace(**kw), TranscriptView=SimpleNamespace(DISPLAY="display")))


def row(role, content, timestamp=1):
    return SimpleNamespace(role=role, content=content, timestamp=timestamp, compressed_summary=False)


def test_chat_and_worker_are_independent_of_arguments_and_final_answer(api, tools, hermes, acme, monkeypatch):
    text = "  봄  행사 https://example.org/?q=봄+행사\n예산: 20000000원\n기간: 2026-12-14~2027-01-15\n"
    reply = "할인 없이 봄 행사를 준비하고 링크(https://example.org:8443)를 넣겠습니다."
    transcript(monkeypatch, {"chat": [row("user", "옛 요청"), row("user", text, 2)] + [row("tool", "잡음")] * 18,
                             "work": [row("user", "카드"), row("assistant", reply, 3), row("assistant", "마침")]})
    hermes.profile = "haven-cmo"
    start = tools("haven_start", {**START, "origin": "모델이 넣은 값"}, session="chat")
    rid = start["run_id"]
    expected = {"source": "chat", "session_id": "chat", "text": text, "ts": "1970-01-01T00:00:02.000+00:00", "truncated": False}
    run = api.get("/runs/" + rid)
    assert run["origin"] == "user" and run["request_origin"] == expected
    assert run["args"] == START["args"]
    assert api.get("/projects/acme/threads")["threads"][0]["session_id"] == "chat"
    created = next(line for line in read_log() if line["action"] == "run.updated")
    assert created["detail"]["origin"] == expected
    body = tools.board.cards[start["kanban_task_id"]]["body"]
    assert text in body and "사용자 원문(바꾸지 말 것)" in body and "한두 문장" in body
    tools.as_worker("haven-cmo", start["kanban_task_id"])
    assert tools("haven_next", session="work")["request_origin"] == expected
    assert tools("haven_submit", {"result": DRAFT}, session="work")["status"] == "reviewing"
    gate = tools.review(rid)
    approval = gate["reason"]["approval_ids"][0]
    ref = api.get("/inbox", project="acme")["items"][0]["ref"]
    api.post(f"/approvals/{approval}/approve", {})
    items = api.get(FLOW)["items"]
    assert {item["kind"] for item in items} == {"delegation", "reply", "progress", "result", "inbox", "review"}
    assert all(item["agent"] == "cmo" and item["run_id"] == rid for item in items)
    assert [(i["status"], i["verdict"]) for i in reversed(items) if i["kind"] == "review"] == [("open", None), ("decided", "pass")]
    assert items[0]["status"] == "succeeded"
    delegation, = [i for i in items if i["kind"] == "delegation"]
    assert delegation["origin"] == expected and delegation["request"] == "전환 브리프"
    assert delegation["from"] == "haven-cmo" and delegation["to"] == "cmo"
    assert delegation["ts"] == created["ts"]
    assert [i["ref"] for i in items if i["kind"] == "inbox"] == [ref]
    answer, = [i for i in items if i["kind"] == "reply"]
    assert (answer["session_id"], answer["text"], answer["ts"]) == ("work", reply, "1970-01-01T00:00:03.000+00:00")
    result, = [i for i in items if i["kind"] == "result" and i["status"] == "approved"]
    assert result["differences"] == [
        {"field": "budget.amount", "requested": 20000000, "actual": 30000000},
        {"field": "period.start", "requested": "2026-12-14", "actual": "2026-12-15"}]
    assert delegation["artifacts"] == [{"artifact_id": result["artifact_id"], "version": 1}]
    assert api.get(FLOW, artifact_id=result["artifact_id"], run_id=rid, agent="cmo")["items"] == items
    assert api.get(FLOW, agent="researcher")["items"] == []
    assert api.get(FLOW, artifact_id="unknown")["items"] == []
    assert api.get(FLOW, run_id="unknown")["items"] == []
    index.reindex()
    assert api.get(FLOW)["items"] == items
    contract = section("## F. 인터페이스").split("**팀 흐름 응답**")[1]
    for item in items:
        assert all(key in contract for key in item)
        assert item["kind"] in contract


@pytest.mark.parametrize("first", [None, "", "  "])
def test_silent_first_call_and_unavailable_origin(api, tools, hermes, acme, monkeypatch, first):
    transcript(monkeypatch, {"work": [row("assistant", first), row("assistant", "마지막 답")]})
    hermes.profile = "haven-cmo"
    start = tools("haven_start", START, session="missing")
    tools.as_worker("haven-cmo", start["kanban_task_id"])
    tools("haven_next", session="work")
    for _ in range(3):
        tools("haven_submit", {"result": {}}, session="work")
    items = api.get(FLOW)["items"]
    assert not any(item["kind"] == "reply" for item in items)
    assert items[-1]["origin"] is None and items[-1]["session_id"] == "missing"
    item, = [i for i in items if i["kind"] == "inbox"]
    # 진행과 입력 요청은 같은 로그 순번을 쓴다. 한 건씩 읽어도 둘 다 한 번만 온다.
    one = api.get(FLOW, limit=1)
    assert one["items"] + api.get(FLOW, cursor=one["next_cursor"])["items"] == items
    assert item["tag"] == "input_needed" and item["ref"] == {"kind": "run", "id": start["run_id"]}


@pytest.mark.parametrize("source", ["chat", "form"])
def test_origin_preserves_link_and_surrounding_text(api, tools, hermes, acme, monkeypatch, source):
    text = "별개위임, 안내 링크(https://example.org:8443)를 넣어 주세요."
    if source == "chat":
        transcript(monkeypatch, {"chat": [row("user", text)]})
        hermes.profile = "haven-cmo"
        start = tools("haven_start", START, session="chat")
    else:
        start = api.post("/runs", {**START, "args": {"request": text}})
    run = api.get("/runs/" + start["run_id"])
    origin = run["request_origin"]
    assert origin["text"] == text and origin["truncated"] is False
    assert api.get(FLOW)["items"][0]["origin"] == origin
    assert text in tools.board.cards[start["kanban_task_id"]]["body"]


def test_direct_chat_cannot_delegate_into_a_project_it_only_read(api, tools, hermes, acme, monkeypatch):
    hermes.profile = "haven-cmo"
    api.post("/projects", {"slug": "blue", "name": "Blue"})
    api.post("/projects/acme/threads", {"session_id": "chat", "agent": "haven-cmo"})
    tools("haven_read", {"project": "blue"}, session="chat")
    before = read_log("blue")
    index.reindex()
    with monkeypatch.context() as m:
        m.setattr(hermes_host, "session_message", lambda *_: pytest.fail("다른 프로젝트에서 원문을 읽었다"))
        refused = tools("haven_start", {**START, "project": "blue"}, session="chat")
    assert "직접 연결" in refused["error"]
    assert not tools.board.cards and read_log("blue") == before
    assert api.get("/projects/blue/team-flow")["items"] == []
    api.post("/projects/blue/threads", {"session_id": "chat", "agent": "haven-performance"})
    assert tools("haven_start", START, session="chat")["run_id"]


def test_form_and_truncation(api, acme, board):
    text = "예산: 15원\n" + "봄" * 4000
    started = api.post("/runs", {**START, "args": {"request": text}})
    origin = api.get(FLOW)["items"][0]["origin"]
    assert origin["text"] == text[:4000] and origin["truncated"] and origin["ts"]
    assert origin["source"] == "form" and origin["session_id"] is None
    assert "잘림" in board.cards[started["kanban_task_id"]]["body"]
    assert differences(origin, DRAFT) == []


@pytest.mark.parametrize("text", ["3천만 원쯤", "예산: 10원 이하", "예산: 10원\n예산: 20원",
                                  "기간: 2026-02-31~2026-03-01", "예산: 30000000원"])
def test_never_guess_a_change(text):
    assert differences({"text": text, "truncated": False}, DRAFT) == []


def test_solo_tracking_with_no_request_and_no_reply_timestamp(api, acme, tools, hermes, monkeypatch):
    approved_brief(acme)
    settings.save_global({"team_mode": "solo"})
    transcript(monkeypatch, {"worker": [row("assistant", "표를 만들겠습니다.", None)]})
    args = {"items": [{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta",
                                                       "objective": "conv", "date": "261215"}}]}
    queued = api.post("/runs", {"project": "acme", "playbook": "tracking.build", "args": args})
    tools.as_worker("haven-cmo", queued["kanban_task_id"])
    assert not tools.visible("haven_start")
    assert tools("haven_next", session="worker")["status"] == "reviewing"  # 1인 모드: CMO가 자기 결과를 다시 읽는다
    items = api.get(FLOW, run_id=queued["run_id"])["items"]
    (opened,) = [item for item in items if item["kind"] == "review"]
    assert opened["status"] == "open" and opened["self_review"] is True
    assert all(item["agent"] == "cmo" for item in items)
    assert items[-1]["kind"] == "reply" and items[-1]["ts"] is None
    assert json.loads(items[-2]["origin"]["text"]) == args


def test_cursor_and_filters_never_read_internal_events(api, acme, board, monkeypatch):
    from haven_marketing.state import log
    monkeypatch.setattr(log, "now", lambda: "2026-12-12T01:02:03.001+00:00")
    for _ in range(4):
        api.post("/runs", START)
    first = api.get(FLOW, limit=2)
    before = api.get(FLOW)["items"]
    api.post("/runs", START)

    def no_replay(*args):
        pytest.fail("동기화된 색인은 로그를 다시 읽지 않는다")

    monkeypatch.setattr(log, "read_from", no_replay)
    last = api.get(FLOW, limit=2, cursor=first["next_cursor"])
    assert first["items"] + last["items"] == before and last["next_cursor"] is None
    assert len(before) == 4
    for params in ({"cursor": "fake"}, {"limit": 0}, {"limit": 101}, {"agent": "../"}):
        api.get(FLOW, status=400, **params)
    api.get("/projects/other/team-flow", status=404)


def test_cmo_asks_before_changing_scope():
    section_text = answer_format.make_section(load_roster().id_of)
    text = section_text({"profile_name": "haven-cmo"})
    assert all(token in text for token in ("haven_start", "「이름」", "pipeline", "recommended_order", "대상·범위·예산·기간", "먼저 묻고 답을 기다린다"))
    assert "haven_start" not in section_text({"profile_name": "haven-content"})


@pytest.mark.parametrize("interrupt", [False, True])
def test_replay_v030_without_rewriting_the_log(acme, api, monkeypatch, interrupt):
    # v0.3.0의 도구·실행기로 생성한 로그. 같은 프로젝트의 낡은 색인은 버려야 한다.
    original = (Path(__file__).parent / "fixtures/team-v0.3.0.jsonl").read_bytes()
    with acme.read() as db:
        db.execute("PRAGMA user_version=9")
    path = layout.state_log_file("acme")
    path.write_bytes(original)
    if interrupt:
        apply = index.apply

        def stop(db, project, line):
            apply(db, project, line)
            if line["seq"] == 3:
                raise InterruptedError

        with monkeypatch.context() as patch:
            patch.setattr(index, "apply", stop)
            with pytest.raises(InterruptedError):
                with acme.read():
                    pytest.fail("중단이 전파되어야 한다")
    item, = api.get(FLOW)["items"]
    assert item["origin"] is None and item["request"] == "봄 캠페인" and item["title"] == "브리프 만들기"
    assert engine.get("acme", item["run_id"])["request_origin"] is None
    assert len(api.get("/projects/acme/threads")["threads"]) == 2
    assert path.read_bytes() == original


def test_artifact_filter_excludes_other_results_of_the_same_run(api, acme, tools, hermes):
    approved_brief(acme)
    args = {"items": [{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta",
                                                       "objective": "conv", "date": "261215"},
                       "landing_url": "https://example.org/", "utm_source": "meta", "utm_medium": "paid_social"}]}
    queued = api.post("/runs", {"playbook": "tracking.build", "project": "acme", "args": args})
    tools.as_worker("haven-performance", queued["kanban_task_id"])
    tools("haven_next")
    waiting = tools.review(queued["run_id"])
    first, second = waiting["reason"]["artifact_ids"]
    items = api.get(FLOW, artifact_id=first)["items"]
    assert {i["artifact_id"] for i in items} == {None, first}
    assert sum(i["kind"] == "inbox" for i in items) == 1
    assert {ref["artifact_id"] for ref in items[-1]["artifacts"]} == {first, second}
    page = api.get(FLOW, artifact_id=first, limit=2)
    tail = api.get(FLOW, artifact_id=first, cursor=page["next_cursor"])
    assert page["items"] + tail["items"] == items
    assert [i["status"] for i in reversed(items) if i["kind"] == "progress"] == ["running", "reviewing", "running", "waiting_human"]


def test_reply_without_a_tool_is_taken_only_from_the_assigned_session(api, acme, tools, hermes, monkeypatch):
    from test_plugin_entry import RecordingContext, _register

    ctx = RecordingContext()
    _register(ctx)
    transcript(monkeypatch, {"talk": [row("assistant", "직접 대화")], "worker": [row("assistant", "작업을 준비하겠습니다.")]})
    started = api.post("/runs", START)
    callback = ctx.callbacks["post_llm_call"]
    callback(session_id="talk", assistant_response="직접 대화")
    tools.as_worker("haven-cmo", started["kanban_task_id"])
    for _ in range(2):
        callback(session_id="worker", assistant_response="마지막 대답")
    replies = [i for i in api.get(FLOW)["items"] if i["kind"] == "reply"]
    assert [i["text"] for i in replies] == ["작업을 준비하겠습니다."]


def test_new_card_keeps_original_even_after_a_change_request(api, acme, board, tools):
    started = api.post("/runs", START)
    task = started["kanban_task_id"]
    tools.as_worker("haven-cmo", task)
    tools("haven_next")
    tools("haven_submit", {"result": DRAFT})
    approval, = tools.review(started["run_id"])["reason"]["approval_ids"]
    board.close_card(task, "종료")
    changed = api.post(f"/approvals/{approval}/request-changes", {"comment": "가을 행사로 수정"})
    replacement = changed["run"]["kanban_task_id"]
    assert replacement != task
    assert board.cards[replacement]["body"] == board.cards[task]["body"]


def test_no_secret_query_in_card_or_flow_and_no_cross_project_results(api, tools, acme, hermes, monkeypatch):
    message = "참고 https://example.org/?q=autumn&signature=private-value"
    transcript(monkeypatch, {"session": [row("user", message)]})
    hermes.profile = "haven-cmo"
    started = tools("haven_start", START, session="session")
    card = tools.board.cards[started["kanban_task_id"]]
    assert "signature=***" in card["body"] and "private-value" not in card["body"]
    assert "private-value" not in str(api.get(FLOW))
    api.post("/projects", {"slug": "another", "name": "Another"})
    assert api.get("/projects/another/team-flow") == {"items": [], "next_cursor": None}


def test_chat_over_limit_is_marked_in_card_and_flow(api, acme, hermes, tools, monkeypatch):
    text = "원문" * 2000 + "마지막"
    transcript(monkeypatch, {"session": [row("user", text)]})
    hermes.profile = "haven-cmo"
    started = tools("haven_start", START, session="session")
    original = api.get(FLOW)["items"][0]["origin"]
    assert original["text"] == text[:4000] and original["truncated"] is True
    body = tools.board.cards[started["kanban_task_id"]]["body"]
    assert "잘림" in body and "마지막" not in body

def test_threads_get_latest_message_times_in_one_read_per_direct_profile(api, acme, tmp_path, monkeypatch):
    import sqlite3

    profiles = []
    queries = []

    def location(profile):
        profiles.append(profile)
        return tmp_path / profile

    monkeypatch.setitem(sys.modules, "persistence_assembly", SimpleNamespace(
        profile_scope=lambda name: SimpleNamespace(name=name), store_location=lambda scope: location(scope.name)))
    for agent in ("cmo", "researcher"):
        api.post("/projects/acme/threads", {"session_id": "first", "agent": agent})
    api.post("/projects/acme/threads", {"session_id": "second", "agent": "cmo"})
    before = api.get("/projects/acme/threads")
    connect = sqlite3.connect
    with closing(connect(tmp_path / "haven-cmo")) as db, db:
        db.execute("CREATE TABLE messages(session_id, timestamp, role, active, compacted)")
        db.executemany("INSERT INTO messages VALUES (?,?,?,?,?)", [
            ("first", 1800000000, "user", 1, 0), ("first", 1800000005, "assistant", 1, 0),
            ("first", 1800000007, "tool", 1, 0), ("first", 1800000009, "user", 0, 0),
            ("first", 1e100, "user", 1, 0), ("second", 1800000001, "user", 0, 1),
            ("unlinked", 1800000010, "user", 1, 0)])

    def trace(path, *args, **kwargs):
        db = connect(path, *args, **kwargs)
        if "haven-cmo" in str(path):
            db.set_trace_callback(queries.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", trace)
    links = api.get("/threads", project="acme")["threads"]
    assert len(links) == 3
    assert {(t["agent"], t["session_id"]): t.get("last_message_at") for t in links} == {
        ("haven-cmo", "first"): 1800000005, ("haven-cmo", "second"): 1800000001,
        ("haven-researcher", "first"): None}
    assert len(queries) == 1 and "content" not in queries[0]
    assert sorted(profiles) == ["haven-cmo", "haven-researcher"]
    assert not (tmp_path / "haven-researcher").exists()
    assert api.get("/projects/acme/threads") == before
