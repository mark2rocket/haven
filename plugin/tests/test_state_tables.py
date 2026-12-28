"""부록 C.2(버전)·C.3(승인)의 전이 표를 그대로 읽어 한 줄씩 실제로 일으켜 본다.

표의 줄이 늘거나 바뀌면 여기에 맞는 시나리오가 없어서 실패한다. 표에 없는 전이는 전부 거부돼야 한다.
"""
from __future__ import annotations

import json

import pytest
from appendix import section, table_rows, transition
from conftest import COMMON, brief_data, delete_index, dump_index, naming_data, naming_row

from haven_marketing import enums
from haven_marketing.approvals import cards
from haven_marketing.contracts import changes
from haven_marketing.state import index, layout, machine, projects, versions
from haven_marketing.state.workspace import Ctx, StateError, Workspace

AGENT = Ctx(actor="agent", agent="haven-performance", run_id="run_1")
USER = Ctx(actor="user")

# 부록의 표: (출발 상태들, 도착 상태, 키)
VERSION_ROWS = [(*transition(row[0]), row[2].strip("`")) for row in table_rows(section("### C.2 산출물 버전"))]
CARD_ROWS = [
    {"key": row[3].strip("`"), "card": transition(row[1]), "version": None if row[2] == "그대로" else transition(row[2])}
    for row in table_rows(section("### C.3 승인"))
]


# ---- 상태를 만드는 재료 (전부 공개 API 로) ----

def save(acme, artifact_type="brief", artifact_id=None, data=None, deps=()) -> tuple[str, int]:
    saved = versions.save_draft(acme, AGENT, artifact_type=artifact_type, title="산출물", artifact_id=artifact_id,
                                data=data or brief_data(), deps=deps)
    return saved["artifact_id"], saved["version"]


def checked(acme, **kwargs) -> tuple[str, int]:
    artifact_id, version = save(acme, **kwargs)
    versions.mark_checked(acme, AGENT, artifact_id, version)
    return artifact_id, version


def in_review(acme, **kwargs) -> tuple[str, int, str]:
    artifact_id, version = checked(acme, **kwargs)
    return artifact_id, version, cards.create(acme, AGENT, artifact_id, version)["id"]


def approved(acme, **kwargs) -> tuple[str, int]:
    artifact_id, version, card = in_review(acme, **kwargs)
    cards.approve(acme, USER, card)
    return artifact_id, version


def dependent_card(acme) -> tuple[str, str, int, str]:
    """승인된 브리프의 예산을 읽은 전략 v1 이 승인을 기다린다. (브리프, 전략, 버전, 카드)"""
    brief, _ = approved(acme)
    strategy, version, card = in_review(acme, artifact_type="strategy", data={**COMMON}, deps=[f"{brief}#/budget/amount"])
    return brief, strategy, version, card


def change_upstream(acme, brief: str) -> None:
    approved(acme, artifact_id=brief, data=brief_data(budget={"amount": 99000000, "currency": "KRW"}))


def drifted_card(acme) -> tuple[str, str, int, str]:
    brief, strategy, version, card = dependent_card(acme)
    change_upstream(acme, brief)
    return brief, strategy, version, card


def status_of(acme, artifact_id: str, version: int) -> str:
    return versions.get(acme, artifact_id, version)["status"]


# ---- C.2: 원인 키 → 시나리오. (산출물, 버전, 그 전이를 일으키는 동작)을 돌려준다 ----

def _checks_passed(acme, source):
    artifact_id, version = save(acme)
    return artifact_id, version, lambda: versions.mark_checked(acme, AGENT, artifact_id, version)


def _card_created(acme, source):
    artifact_id, version = checked(acme)
    return artifact_id, version, lambda: cards.create(acme, AGENT, artifact_id, version)


def _approved(acme, source):
    artifact_id, version, card = in_review(acme)
    return artifact_id, version, lambda: cards.approve(acme, USER, card)


def _changes_requested(acme, source):
    artifact_id, version, card = in_review(acme)
    return artifact_id, version, lambda: cards.request_changes(acme, USER, card, "다시 써 주세요")


def _card_drifted(acme, source):
    brief, strategy, version, _ = dependent_card(acme)
    return strategy, version, lambda: change_upstream(acme, brief)


def _card_superseded(acme, source):
    artifact_id, version, _ = in_review(acme)
    return artifact_id, version, lambda: in_review(acme, artifact_id=artifact_id)


def _approved_as_is(acme, source):
    _, strategy, version, card = drifted_card(acme)
    return strategy, version, lambda: cards.approve_as_is(acme, USER, card)


def _new_effective(acme, source):
    """v1 을 source 상태로 두고 v2 를 유효 버전으로 만든다."""
    artifact_id, version = {"draft": save, "checked": checked, "approved": approved}[source](acme)
    return artifact_id, version, lambda: approved(acme, artifact_id=artifact_id, data=brief_data(constraints=[]))


VERSION_SCENARIOS = {
    "checks_passed": _checks_passed, "card_created": _card_created, "approved": _approved,
    "changes_requested": _changes_requested, "card_drifted": _card_drifted, "card_superseded": _card_superseded,
    "approved_as_is": _approved_as_is, "new_effective": _new_effective,
}


def test_the_code_tables_are_the_appendix_tables():
    assert {key: (sources, target) for sources, target, key in VERSION_ROWS} == machine.VERSION_TRANSITIONS
    assert {row["key"]: row["card"] for row in CARD_ROWS} == machine.APPROVAL_TRANSITIONS
    assert [key for _, _, key in VERSION_ROWS] == list(enums.values("version_cause"))
    assert [row["key"] for row in CARD_ROWS] == list(enums.values("approval_event"))
    assert set(VERSION_SCENARIOS) == {key for _, _, key in VERSION_ROWS}  # 표의 모든 줄에 시나리오가 있다
    assert set(CARD_SCENARIOS) == {row["key"] for row in CARD_ROWS}
    statuses = {status for sources, target, _ in VERSION_ROWS for status in (*sources, target)}
    assert statuses == set(enums.values("version_status"))
    card_statuses = {status for row in CARD_ROWS for status in (*row["card"][0], row["card"][1])}
    assert card_statuses == set(enums.values("approval_status"))


@pytest.mark.parametrize(
    ("source", "target", "cause"),
    [(source, target, cause) for sources, target, cause in VERSION_ROWS for source in sorted(sources)],
    ids=[f"{cause}:{source}->{target}" for sources, target, cause in VERSION_ROWS for source in sorted(sources)],
)
def test_version_transition_row(acme, loose_types, source, target, cause):
    artifact_id, version, act = VERSION_SCENARIOS[cause](acme, source)
    assert status_of(acme, artifact_id, version) == source
    act()
    assert status_of(acme, artifact_id, version) == target
    lines = [json.loads(line) for line in layout.state_log_file("acme").read_text(encoding="utf-8").splitlines()]
    last = [line for line in lines if line["action"] == "artifact.status_changed"
            and line["target"] == {"kind": "artifact", "id": artifact_id, "version": version}][-1]
    assert last["detail"] == {"from": source, "to": target, "cause": cause}


# ---- C.3: 사건 키 → 시나리오. (카드, 산출물, 버전, 동작) ----

def _approve(acme, source):
    artifact_id, version, card = in_review(acme)
    return card, artifact_id, version, lambda: cards.approve(acme, USER, card)


def _request_changes(acme, source):
    artifact_id, version, card = in_review(acme)
    return card, artifact_id, version, lambda: cards.request_changes(acme, USER, card, "다시 써 주세요")


def _new_card(acme, source):
    if source == "pending":
        artifact_id, version, card = in_review(acme)
        return card, artifact_id, version, lambda: in_review(acme, artifact_id=artifact_id)
    brief, strategy, version, card = drifted_card(acme)
    return card, strategy, version, lambda: in_review(acme, artifact_type="strategy", artifact_id=strategy, data={**COMMON},
                                                      deps=[f"{brief}#/budget/amount"])


def _basis_changed(acme, source):
    brief, strategy, version, card = dependent_card(acme)
    return card, strategy, version, lambda: change_upstream(acme, brief)


def _approve_as_is(acme, source):
    _, strategy, version, card = drifted_card(acme)
    return card, strategy, version, lambda: cards.approve_as_is(acme, USER, card)


CARD_SCENARIOS = {
    "approve": _approve, "request_changes": _request_changes, "new_card": _new_card, "basis_changed": _basis_changed,
    "approve_as_is": _approve_as_is,
}


@pytest.mark.parametrize(
    ("row", "source"),
    [(row, source) for row in CARD_ROWS for source in sorted(row["card"][0])],
    ids=[f"{row['key']}:{source}->{row['card'][1]}" for row in CARD_ROWS for source in sorted(row["card"][0])],
)
def test_approval_event_row(acme, loose_types, row, source):
    card, artifact_id, version, act = CARD_SCENARIOS[row["key"]](acme, source)
    before = status_of(acme, artifact_id, version)
    assert cards.get(acme, card)["status"] == source
    if row["version"]:
        assert before in row["version"][0]
    act()
    assert cards.get(acme, card)["status"] == row["card"][1]
    assert status_of(acme, artifact_id, version) == (row["version"][1] if row["version"] else before)
    if row["key"] == "basis_changed":  # 표의 "+ stale"
        assert versions.get(acme, artifact_id, version)["stale"] is True
    lines = [json.loads(line) for line in layout.state_log_file("acme").read_text(encoding="utf-8").splitlines()]
    resolved = [line for line in lines if line["action"] == "approval.resolved" and line["target"]["id"] == card][-1]
    assert (resolved["detail"]["status"], resolved["detail"]["event"]) == (row["card"][1], row["key"])


# ---- 표에 없는 전이는 일어나지 않는다 ----

def test_every_version_transition_outside_the_table_is_refused(acme, loose_types):
    brief, strategy, strategy_version, _ = dependent_card(acme)
    by_status = {
        "draft": save(acme), "checked": checked(acme), "in_review": (strategy, strategy_version),
        "approved": (brief, 1),
    }
    change_upstream(acme, brief)  # 브리프 v1 → superseded, 전략 v1 → checked(낡음)
    by_status["superseded"] = (brief, 1)
    by_status["approved"] = (brief, 2)
    by_status["in_review"] = in_review(acme)[:2]
    assert {status: status_of(acme, *where) for status, where in by_status.items()} == {status: status for status in by_status}

    lines_before = layout.state_log_file("acme").read_bytes()
    refused = 0
    for status, (artifact_id, version) in by_status.items():
        for cause, (sources, _) in machine.VERSION_TRANSITIONS.items():
            if status in sources:
                continue
            with pytest.raises(StateError, match=f"{status} 상태라"), acme.write(USER) as tx:
                machine.move_version(tx, artifact_id, version, cause)
            refused += 1
    allowed = sum(len(sources) for sources, _ in machine.VERSION_TRANSITIONS.values())
    assert refused == 5 * len(machine.VERSION_TRANSITIONS) - allowed
    assert layout.state_log_file("acme").read_bytes() == lines_before  # 거부는 아무것도 남기지 않는다
    with pytest.raises(ValueError), acme.write(USER) as tx:  # 표에 없는 원인 키
        machine.move_version(tx, *by_status["draft"], "manual")


def test_every_approval_transition_outside_the_table_is_refused(acme, loose_types):
    _, _, _, drifted = drifted_card(acme)
    _, _, pending = in_review(acme)
    _, _, approved_card = in_review(acme)
    cards.approve(acme, USER, approved_card)
    _, _, rejected = in_review(acme)
    cards.request_changes(acme, USER, rejected, "다시")
    artifact_id, _, superseded = in_review(acme)
    in_review(acme, artifact_id=artifact_id)
    by_status = {"pending": pending, "drifted": drifted, "approved": approved_card, "rejected": rejected, "superseded": superseded}
    assert {status: cards.get(acme, card)["status"] for status, card in by_status.items()} == {status: status for status in by_status}

    lines_before = layout.state_log_file("acme").read_bytes()
    for status, card in by_status.items():
        for event, (sources, _) in machine.APPROVAL_TRANSITIONS.items():
            if status in sources:
                continue
            with pytest.raises(StateError, match=f"{status} 상태라"), acme.write(USER) as tx:
                row = tx.db.execute("SELECT * FROM approval WHERE id=?", (card,)).fetchone()
                machine.move_card(tx, row, event)
    for card in (approved_card, rejected, superseded):  # 닫힌 카드에는 어떤 공개 동작도 듣지 않는다
        for act in (lambda: cards.approve(acme, USER, card), lambda: cards.request_changes(acme, USER, card, "x"),
                    lambda: cards.approve_as_is(acme, USER, card)):
            with pytest.raises(StateError):
                act()
    assert layout.state_log_file("acme").read_bytes() == lines_before


def test_a_line_emitted_directly_cannot_leave_the_tables_or_the_enums(acme, loose_types):
    """발견 9: 리듀서가 표·Enum 을 검사한다. Tx.emit 으로 줄을 직접 내도 표 밖 전이는 일어나지 않고 아무것도 남지 않는다."""
    draft, version = save(acme)
    _, _, card = in_review(acme)
    log_before = layout.state_log_file("acme").read_bytes()
    target = {"kind": "artifact", "id": draft, "version": version}
    bad_lines = [
        ("artifact.status_changed", target, {"from": "draft", "to": "approved", "cause": "approved"}),  # 표 밖 전이
        ("artifact.status_changed", target, {"from": "draft", "to": "없는상태", "cause": "checks_passed"}),  # Enum 밖 상태
        ("artifact.status_changed", target, {"from": "draft", "to": "checked", "cause": "manual"}),  # 없는 원인 키
        ("artifact.status_changed", target, {"from": "checked", "to": "in_review", "cause": "card_created"}),  # 출발 상태가 다름
        ("artifact.status_changed", {**target, "version": 9}, {"from": "draft", "to": "checked", "cause": "checks_passed"}),
        ("approval.resolved", {"kind": "approval", "id": card}, {"status": "approved", "event": "approve_as_is", "comment": None}),
        ("approval.resolved", {"kind": "approval", "id": card}, {"status": "executed", "event": "approve", "comment": None}),
        ("approval.resolved", {"kind": "approval", "id": "apr_missing"}, {"status": "approved", "event": "approve", "comment": None}),
        ("approval.created", {"kind": "approval", "id": "apr_direct"}, {"artifact_id": draft, "version": version, "batch_id": None}),
        ("artifact.version_created", {"kind": "artifact", "id": draft, "version": 7},
         {"type": "brief", "title": "건너뛴 번호", "origin_kind": "generated", "vocab_refs": []}),
        ("artifact.version_created", {"kind": "artifact", "id": "art_new", "version": 1},
         {"type": "없는유형", "title": "x", "origin_kind": "generated", "vocab_refs": []}),
    ]
    for action, where, detail in bad_lines:
        with pytest.raises(StateError), acme.write(USER) as tx:
            tx.emit(action, where, detail=detail, hashes={"content_hash": "0" * 64, "deps_hash_map": {}})
    assert status_of(acme, draft, version) == "draft" and cards.get(acme, card)["status"] == "pending"
    assert layout.state_log_file("acme").read_bytes() == log_before


def test_replay_stops_at_a_logged_line_that_is_outside_the_tables(acme):
    """발견 9: 로그에 표 밖 전이가 적혀 있으면(코어를 거치지 않고 쓴 줄) 재생은 그 줄을 반영하지 않고 깨진 로그로 멈춘다."""
    from haven_marketing.state.log import LogCorrupt

    draft, version = save(acme)
    path = layout.state_log_file("acme")
    last = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    forged = {**last, "seq": last["seq"] + 1, "txn": last["seq"] + 1, "txn_len": 1, "action": "artifact.status_changed",
              "target": {"kind": "artifact", "id": draft, "version": version}, "hashes": {},
              "detail": {"from": "draft", "to": "approved", "cause": "approved"}}
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(forged, ensure_ascii=False) + "\n")
    with pytest.raises(LogCorrupt, match="전이 표"):
        index.reindex()
    with pytest.raises(LogCorrupt, match="전이 표"):
        versions.get(acme, draft, version)


# ---- 재생: 모든 action 을 쓴 로그에서 DB 가 같게 돌아온다 ----

def test_a_log_that_uses_every_action_replays_to_the_same_index(acme, loose_types):
    projects.update("acme", {"name": "Acme 겨울"}, USER)
    brief, strategy, version, card = drifted_card(acme)  # version_created, status_changed, stale, approval.created/resolved
    cards.approve_as_is(acme, USER, card)
    _, _, rejected = in_review(acme, artifact_id=brief, data=brief_data(constraints=[]))
    cards.request_changes(acme, USER, rejected, "제약을 지우지 마세요")
    in_review(acme, artifact_id=brief)
    in_review(acme, artifact_id=brief)  # new_card
    research, _ = checked(acme, artifact_type="content_plan", data={**COMMON})
    checked(acme, artifact_type="content_plan", artifact_id=research, data={**COMMON})  # new_effective(비게이트)
    versions.mark_read(acme, USER, research, 2)
    versions.set_archived(acme, USER, research)
    table, _ = save(acme, artifact_type="naming_table", data=naming_data(naming_row(channel="kakao")))
    changes.put("naming_rules", {"codes": {"channel": {"kakao": None}}}, USER, project="acme")  # contract.changed + stale
    with acme.write(Ctx(actor="agent", agent="haven-cmo", run_id="run_9")) as tx:
        tx.emit("thread.linked", {"kind": "thread", "id": "session-1"}, detail={"agent": "haven-cmo", "artifact_id": brief, "version": 1})
        for action in ("check.failed", "citation.broken", "tool.denied", "connector.connected",
                       "connector.disconnected", "access.changed", "import.completed", "import.excluded", "import.restored", "export.completed"):
            tx.emit(action, {"kind": "audit", "id": action})  # 감사 기록만 남는 줄
    from haven_marketing.evidence import store as evidence

    page = evidence.save_page("acme", Ctx(actor="agent", agent="haven-researcher"), url="https://example.com/a",
                              final_url="https://example.com/a", title="A", text="본문에 있는 스무 자가 넘는 인용구 한 줄이다.",
                              links=[], via="builtin", sensitive=False)  # evidence.saved
    evidence.match_claim("acme", Ctx(actor="system"), page["evidence_id"], "본문에 있는 스무 자가 넘는 인용구 한 줄이다", None)  # level_changed
    from conftest import FakeBoard

    from haven_marketing.runner import engine

    board = FakeBoard()
    from haven_marketing.runner import controls

    draft = {key: value for key, value in brief_data().items() if key not in ("schema_version", "playbook_version")}
    for verdict in ("pass", None):  # review.opened·review.decided, 그리고 검수 중 취소의 review.closed
        reviewed = engine.start("brief.create", "acme", {"request": "z"}, engine.Caller(actor="agent", agent="haven-cmo"), board=board)
        board.claim(reviewed["kanban_task_id"])
        maker = engine.Caller(actor="agent", agent="haven-cmo", worker_task=reviewed["kanban_task_id"])
        engine.next_step("acme", reviewed["run_id"], maker, board)
        engine.submit("acme", reviewed["run_id"], draft, maker, board)
        (review,) = engine.get("acme", reviewed["run_id"])["reviews"]
        if verdict is None:
            controls.cancel("acme", reviewed["run_id"], board)
            continue
        board.claim(review["task_id"])
        controls.decide_review("acme", review["id"], verdict, "맞다", engine.Caller(actor="agent", agent="haven-cmo",
                                                                                     worker_task=review["task_id"]), board)
    carded = engine.start("brief.create", "acme", {"request": "x"}, engine.Caller(actor="agent", agent="haven-cmo"), board=board)  # run.updated, task.linked
    board.claim(carded["kanban_task_id"])
    engine.next_step("acme", carded["run_id"], engine.Caller(actor="agent", agent="haven-cmo", worker_task=carded["kanban_task_id"]), board)
    from datetime import datetime, timedelta, timezone

    from haven_marketing.runner.reconcile import reconcile

    reconcile(board, now=datetime.now(timezone.utc) + timedelta(minutes=11))  # task.stalled
    engine.start("brief.create", "acme", {"request": "y"}, engine.Caller(actor="agent", agent="haven-cmo"))  # step.updated

    lines = [json.loads(line) for line in layout.state_log_file("acme").read_text(encoding="utf-8").splitlines()]
    # sample.seeded 는 설치가 만든 샘플 프로젝트에만 남는다: 그 줄의 재생은 test_sample_project.py 가 본다.
    assert {line["action"] for line in lines} == set(enums.values("log_action")) - {"sample.seeded"}
    assert {line["detail"]["cause"] for line in lines if line["action"] == "artifact.status_changed"} == set(enums.values("version_cause"))
    assert {line["detail"]["event"] for line in lines if line["action"] == "approval.resolved"} == set(enums.values("approval_event"))

    live = dump_index()
    assert all(live[table] for table in ("project", "artifact", "artifact_version", "evidence", "approval", "thread_link", "run",
                                         "step_result", "task_extra", "log_cursor"))
    delete_index()
    assert index.reindex()["projects"] == {"acme": len(lines)}
    assert dump_index() == live
    index.reindex()  # 지우지 않고 다시 만들어도 같다
    assert dump_index() == live
    with Workspace("acme").read():
        pass
    assert dump_index() == live
