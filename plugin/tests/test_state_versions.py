"""불변 버전, 유효 버전, 근거 낡음(부록 A·B·C.2·G)."""
from __future__ import annotations

import json

import pytest
from conftest import COMMON, brief_data, delete_index, dump_index, naming_data, naming_row, run_workers

from haven_marketing.contracts import artifact_types, changes, store
from haven_marketing.state import hashing, index, layout, projects, versions
from haven_marketing.state.workspace import Ctx, StateError, Workspace

AGENT = Ctx(actor="agent", agent="haven-producer", run_id="run_1")
USER = Ctx(actor="user")


def log_actions(project: str = "acme") -> list[str]:
    return [json.loads(line)["action"] for line in layout.state_log_file(project).read_text(encoding="utf-8").splitlines()]


def research(**fields) -> dict:
    return {**COMMON, "facts": ["경쟁사 A는 무료 배송을 한다"], **fields}


def test_a_saved_version_is_a_folder_with_data_json_and_starts_as_a_draft(acme):
    saved = versions.save_draft(acme, AGENT, artifact_type="brief", title="가을 브리프", data=brief_data(), view_md="# 가을 브리프\n")
    folder = layout.version_dir("acme", "brief", saved["artifact_id"], 1)
    data = json.loads((folder / "data.json").read_text(encoding="utf-8"))
    assert (saved["version"], saved["status"]) == (1, "draft")
    assert (folder / "view.md").read_text(encoding="utf-8") == "# 가을 브리프\n"
    assert {"schema_version", "playbook_version", "contract_versions"} <= set(data)  # 부록 A: 모든 data.json 이 가진다
    assert data["contract_versions"]["channel_vocab"] == {"global": 1, "project": None}
    assert saved["content_hash"] == hashing.json_hash(data) == versions.get(acme, saved["artifact_id"], 1)["content_hash"]
    assert [event["action"] for event in saved["events"]] == ["artifact.version_created"]
    assert versions.read_data(acme, saved["artifact_id"], 1) == data


def test_each_save_is_a_new_version_and_never_rewrites_an_old_one(acme):
    first = versions.save_draft(acme, AGENT, artifact_type="brief", title="가을 브리프", data=brief_data())
    artifact_id = first["artifact_id"]
    before = (layout.version_dir("acme", "brief", artifact_id, 1) / "data.json").read_bytes()
    second = versions.save_draft(acme, AGENT, artifact_type="brief", artifact_id=artifact_id, data=brief_data(constraints=[]))
    assert second["version"] == 2
    assert (layout.version_dir("acme", "brief", artifact_id, 1) / "data.json").read_bytes() == before
    assert [item["version"] for item in versions.list_versions(acme, artifact_id)] == [1, 2]
    with pytest.raises(StateError, match="brief 유형이다"):
        versions.save_draft(acme, AGENT, artifact_type="naming_table", artifact_id=artifact_id, data=naming_data())


def test_an_asset_keeps_its_creative_code_as_the_artifact_id(acme, loose_types):
    image = b"\x89PNG..."
    data = {**COMMON, "attachments": {"image.png": hashing.sha256_hex(image)}}
    saved = versions.save_draft(
        acme, AGENT, artifact_type="asset", artifact_id="cr0001", title="가을 배너", data=data,
        attachments={"image.png": image}, origin_kind="imported",
    )
    assert saved["artifact_id"] == "cr0001"
    assert (layout.haven_home() / "workspaces/acme/artifacts/asset/cr0001/v1/image.png").read_bytes() == image
    assert versions.get(acme, "cr0001", 1)["origin_kind"] == "imported"
    with pytest.raises(StateError, match="바이트 해시"):
        versions.save_draft(acme, AGENT, artifact_type="asset", artifact_id="cr0002", title="x", data={**COMMON},
                            attachments={"image.png": image})
    with pytest.raises(StateError, match="첨부 파일 이름"):
        versions.save_draft(acme, AGENT, artifact_type="asset", artifact_id="cr0003", title="x", data=data,
                            attachments={"../escape.png": image})


def test_a_refused_save_leaves_nothing_behind(acme):
    lines = len(log_actions())
    with pytest.raises(artifact_types.ContractViolation):
        versions.save_draft(acme, AGENT, artifact_type="brief", title="x", data=brief_data(budget={"amount": 0, "currency": "USD"}))
    with pytest.raises(artifact_types.UnknownArtifactType):
        artifact_types.schema_for("unregistered", store.load("acme"))
    with pytest.raises(artifact_types.ContractViolation):
        versions.save_draft(acme, AGENT, artifact_type="content_plan", title="x", data=research())
    with pytest.raises(ValueError, match="artifact_type"):
        versions.save_draft(acme, AGENT, artifact_type="memo", title="x", data={})
    with pytest.raises(StateError, match="제목"):
        versions.save_draft(acme, AGENT, artifact_type="brief", data=brief_data())
    assert len(log_actions()) == lines and dump_index()["artifact"] == []
    assert not (layout.workspace_dir("acme") / "artifacts").exists()


def test_the_contract_is_read_while_the_project_is_locked(acme, monkeypatch):
    """계약 검사와 저장 사이에 다른 프로세스가 계약을 바꿀 틈이 없어야 한다: 계약을 읽는 순간 프로젝트가 잠겨 있다."""
    import fcntl
    import os

    seen = []
    real_load = store.load

    def load_and_probe(project=None):
        descriptor = os.open(layout.workspace_dir("acme"), os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            seen.append("unlocked")
        except BlockingIOError:
            seen.append("locked")
        finally:
            os.close(descriptor)
        return real_load(project)

    monkeypatch.setattr(store, "load", load_and_probe)
    versions.save_draft(acme, AGENT, artifact_type="brief", title="가을 브리프", data=brief_data())
    assert seen == ["locked"]


def test_a_failure_after_the_folder_was_written_removes_the_folder(acme, monkeypatch):
    from haven_marketing.state import machine

    def explode(*args, **kwargs):
        raise OSError("디스크가 가득 찼다")

    monkeypatch.setattr(machine, "set_stale", explode)
    first = versions.save_draft(acme, AGENT, artifact_type="brief", title="가을 브리프", data=brief_data())
    with Workspace("acme").write(USER) as tx:  # v1 에 근거 낡음을 켜 두면 다음 저장이 set_stale 을 부른다
        tx.emit("artifact.stale", {"kind": "artifact", "id": first["artifact_id"], "version": 1},
                detail={"stale": True, "reasons": ["upstream:x#/y"]})
    lines = len(log_actions())
    with pytest.raises(OSError):
        versions.save_draft(acme, AGENT, artifact_type="brief", artifact_id=first["artifact_id"], data=brief_data())
    assert not layout.version_dir("acme", "brief", first["artifact_id"], 2).exists()
    assert len(log_actions()) == lines
    assert [item["version"] for item in versions.list_versions(acme)] == [1]


def test_a_log_append_that_fails_at_fsync_leaves_no_phantom_version(acme, monkeypatch):
    """발견 2: 줄을 다 쓴 뒤 디스크에 내리다 실패하면 저장은 실패로 돌아가고, 폴더도 줄도 남지 않는다."""
    import os

    from haven_marketing.state import log as state_log

    versions.save_draft(acme, AGENT, artifact_type="brief", title="브리프", data=brief_data())
    log_before = layout.state_log_file("acme").read_bytes()

    class FailingFsync:  # 로그 모듈이 보는 os 만 바꾼다: 줄은 다 쓰이고 디스크에 내리는 데서 실패한다
        def __getattr__(self, name):
            return getattr(os, name)

        def fsync(self, descriptor):
            assert os.fstat(descriptor).st_size > len(log_before)
            raise OSError(5, "Input/output error")

    monkeypatch.setattr(state_log, "os", FailingFsync())
    with pytest.raises(OSError):
        versions.save_draft(acme, AGENT, artifact_type="brief", title="두 번째", data=brief_data())
    monkeypatch.setattr(state_log, "os", os)

    assert layout.state_log_file("acme").read_bytes() == log_before
    assert [item["version"] for item in versions.list_versions(acme)] == [1]  # 다음 접근이 유령 버전을 되살리지 않는다
    assert versions.verify(acme) == []
    assert len(list((layout.workspace_dir("acme") / "artifacts" / "brief").glob("*/v*"))) == 1


def test_a_folder_left_by_a_crash_before_the_log_line_is_not_a_version(acme):
    first = versions.save_draft(acme, AGENT, artifact_type="brief", title="가을 브리프", data=brief_data())
    orphan = layout.version_dir("acme", "brief", first["artifact_id"], 2)
    orphan.mkdir()
    (orphan / "data.json").write_text('{"left": "by a crash"}', encoding="utf-8")
    assert index.reindex()["unlogged_folders"] == [f"artifacts/brief/{first['artifact_id']}/v2"]
    assert orphan.is_dir()  # 재색인은 지우지 않는다
    second = versions.save_draft(acme, AGENT, artifact_type="brief", artifact_id=first["artifact_id"], data=brief_data())
    assert second["version"] == 2 and versions.read_data(acme, first["artifact_id"], 2)["market"] == "KR"


def test_a_checked_non_gate_version_becomes_effective_and_supersedes_older_ones(acme, loose_types):
    first = versions.save_draft(acme, AGENT, artifact_type="content_plan", title="경쟁사 조사", data=research())
    artifact_id = first["artifact_id"]
    with pytest.raises(StateError, match="유효 버전이 없다"):
        versions.get(acme, artifact_id)
    versions.mark_checked(acme, AGENT, artifact_id, 1)
    assert versions.get(acme, artifact_id)["version"] == 1

    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=artifact_id, data=research(facts=[]))  # v2: 검사 실패로 남는 초안
    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=artifact_id, data=research(facts=["새 사실"]))
    checked = versions.mark_checked(acme, AGENT, artifact_id, 3)
    assert [(item["version"], item["status"], item["effective"]) for item in versions.list_versions(acme, artifact_id)] == [
        (1, "superseded", False), (2, "superseded", False), (3, "checked", True),
    ]
    assert [(event["target"]["version"], event["detail"]["cause"]) for event in checked["events"]] == [
        (3, "checks_passed"), (1, "new_effective"), (2, "new_effective"),
    ]
    assert versions.read_data(acme, artifact_id)["facts"] == ["새 사실"]  # 하위는 유효 버전을 읽는다
    with pytest.raises(StateError, match="superseded 상태라"):
        versions.mark_checked(acme, AGENT, artifact_id, 2)


def test_a_checked_gate_version_is_not_effective_until_approved(acme):
    saved = versions.save_draft(acme, AGENT, artifact_type="brief", title="가을 브리프", data=brief_data())
    versions.mark_checked(acme, AGENT, saved["artifact_id"], 1)
    assert versions.get(acme, saved["artifact_id"], 1)["effective"] is False
    with pytest.raises(StateError, match="유효 버전이 없다"):
        versions.read_data(acme, saved["artifact_id"])


def make_research(acme, **fields) -> str:
    saved = versions.save_draft(acme, AGENT, artifact_type="content_plan", title="경쟁사 조사", data=research(**fields))
    versions.mark_checked(acme, AGENT, saved["artifact_id"], 1)
    return saved["artifact_id"]


def test_deps_record_the_hash_of_each_upstream_field_at_its_effective_version(acme, loose_types):
    upstream = make_research(acme, summary="가격이 핵심", audience={"age": "25-34"})
    saved = versions.save_draft(
        acme, AGENT, artifact_type="content_plan", title="콘텐츠 기획", data={**COMMON},
        deps=[f"{upstream}#/summary", f"{upstream}#/audience/age", f"{upstream}#/not_there"],
    )
    assert saved["deps_hash_map"] == {
        f"{upstream}#/summary": hashing.json_hash("가격이 핵심"),
        f"{upstream}#/audience/age": hashing.json_hash("25-34"),
        f"{upstream}#/not_there": None,
    }
    assert versions.get(acme, saved["artifact_id"], 1)["deps_hash_map"] == saved["deps_hash_map"]


def test_deps_must_point_at_another_artifact_that_has_an_effective_version(acme, loose_types):
    draft = versions.save_draft(acme, AGENT, artifact_type="content_plan", title="아직 초안", data=research())
    for bad, reason in ((f"{draft['artifact_id']}#/facts", "유효 버전이 없다"), ("art_missing#/x", "유효 버전이 없다"),
                        ("no-pointer", "json_pointer"), (f"{draft['artifact_id']}#facts", "json_pointer")):
        with pytest.raises(StateError, match=reason):
            versions.save_draft(acme, AGENT, artifact_type="content_plan", title="기획", data={**COMMON}, deps=[bad])


def test_a_changed_upstream_field_turns_stale_on_and_a_new_version_turns_it_off(acme, loose_types):
    upstream = make_research(acme, summary="가격이 핵심", note="처음")
    plan = versions.save_draft(acme, AGENT, artifact_type="content_plan", title="기획", data={**COMMON},
                               deps=[f"{upstream}#/summary"])["artifact_id"]
    versions.mark_checked(acme, AGENT, plan, 1)

    # 상위의 유효 버전이 바뀌었지만 참조한 필드는 그대로다: 낡지 않는다.
    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=upstream, data=research(summary="가격이 핵심", note="고침"))
    versions.mark_checked(acme, AGENT, upstream, 2)
    assert versions.get(acme, plan, 1)["stale"] is False

    # 참조한 필드가 달라졌다: 상태는 그대로이고 근거 낡음만 켜진다.
    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=upstream, data=research(summary="배송이 핵심"))
    changed = versions.mark_checked(acme, AGENT, upstream, 3)
    stale = versions.get(acme, plan, 1)
    assert (stale["status"], stale["effective"], stale["stale"]) == ("checked", True, True)
    assert stale["stale_reason"] == [f"upstream:{upstream}#/summary"]
    assert "artifact.stale" in [event["action"] for event in changed["events"]]

    # 새 버전을 만들어도 유효 버전(v1)의 근거 낡음은 남는다. 새 버전은 지금 상위를 읽었으므로 낡지 않았다.
    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=plan, data={**COMMON}, deps=[f"{upstream}#/summary"])
    assert [versions.get(acme, plan, version)["stale"] for version in (1, 2)] == [True, False]

    # 상위가 또 바뀌면 가장 최근 버전(v2)에도 켜진다.
    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=upstream, data=research(summary="후기가 핵심"))
    versions.mark_checked(acme, AGENT, upstream, 4)
    assert [versions.get(acme, plan, version)["stale"] for version in (1, 2)] == [True, True]

    # 더 새로운 초안이 생기면 유효 버전도 가장 최근 버전도 아닌 v2 의 것은 꺼진다.
    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=plan, data={**COMMON}, deps=[f"{upstream}#/summary"])
    assert [versions.get(acme, plan, version)["stale"] for version in (1, 2, 3)] == [True, False, False]

    # v3 이 유효 버전이 되면 대체된 v1 의 근거 낡음이 꺼진다.
    replaced = versions.mark_checked(acme, AGENT, plan, 3)
    assert [(versions.get(acme, plan, version)["status"], versions.get(acme, plan, version)["stale"]) for version in (1, 2, 3)] == [
        ("superseded", False), ("superseded", False), ("checked", False)]
    assert {"stale": False, "reasons": []} in [event["detail"] for event in replaced["events"]]


def test_the_effective_version_shows_stale_even_when_a_newer_draft_exists(acme):
    """발견 4(지휘자 결정): 근거 낡음은 가장 최근 버전뿐 아니라 유효 버전에도 건다. 초안을 먼저 만들었든 나중에 만들었든 같다."""
    from haven_marketing.approvals import cards

    def approve(artifact_type, data, artifact_id=None, deps=(), title="산출물"):
        saved = versions.save_draft(acme, AGENT, artifact_type=artifact_type, artifact_id=artifact_id, title=title, data=data, deps=deps)
        versions.mark_checked(acme, AGENT, saved["artifact_id"], saved["version"])
        cards.approve(acme, USER, cards.create(acme, AGENT, saved["artifact_id"], saved["version"])["id"])
        return saved["artifact_id"]

    brief = approve("brief", brief_data())
    deps = [f"{brief}#/budget/amount"]
    changed_budget = brief_data(budget={"amount": 55000000, "currency": "KRW"})

    # 순서 1: 표 v1 승인 → 같은 근거로 v2 초안 → 브리프 예산 변경 승인. 유효 버전 v1 과 초안 v2 가 모두 낡는다.
    first = approve("naming_table", naming_data(brief_id=brief), deps=deps, title="표 1")
    versions.save_draft(acme, AGENT, artifact_type="naming_table", artifact_id=first, data=naming_data(brief_id=brief), deps=deps)
    # 순서 2: 표 v1 승인 → 브리프 예산 변경 승인 → v2 초안. 유효 버전 v1 은 낡은 채로 남고 v2 는 새 근거라 낡지 않는다.
    second = approve("naming_table", naming_data(brief_id=brief), deps=deps, title="표 2")

    approve("brief", changed_budget, artifact_id=brief)
    versions.save_draft(acme, AGENT, artifact_type="naming_table", artifact_id=second, data=naming_data(brief_id=brief), deps=deps)

    reason = [f"upstream:{brief}#/budget/amount"]
    assert [(item["version"], item["effective"], item["stale"], item["stale_reason"]) for item in versions.list_versions(acme, first)] == [
        (1, True, True, reason), (2, False, True, reason)]
    assert [(item["version"], item["effective"], item["stale"]) for item in versions.list_versions(acme, second)] == [
        (1, True, True), (2, False, False)]


def test_read_and_archive_are_marks_not_states_and_are_logged_once(acme, loose_types):
    artifact_id = make_research(acme)
    assert versions.get(acme, artifact_id, 1)["read_at"] is None
    first = versions.mark_read(acme, USER, artifact_id, 1)
    assert versions.get(acme, artifact_id, 1)["read_at"] == first["events"][0]["ts"]
    assert versions.mark_read(acme, USER, artifact_id, 1)["events"] == []
    versions.set_archived(acme, USER, artifact_id)
    assert versions.set_archived(acme, USER, artifact_id)["events"] == []
    found = versions.get(acme, artifact_id, 1)
    assert (found["archived"], found["status"]) == (True, "checked")
    versions.set_archived(acme, USER, artifact_id, False)
    assert versions.get(acme, artifact_id, 1)["archived"] is False
    assert log_actions().count("artifact.read") == 1 and log_actions().count("artifact.archived") == 2


def test_verify_finds_a_file_that_no_longer_matches_its_hash(acme):
    saved = versions.save_draft(acme, AGENT, artifact_type="brief", title="가을 브리프", data=brief_data())
    assert versions.verify(acme) == []
    path = layout.version_dir("acme", "brief", saved["artifact_id"], 1) / "data.json"
    path.write_text(path.read_text(encoding="utf-8").replace("30000000", "90000000"), encoding="utf-8")
    assert versions.verify(acme) == [f"{saved['artifact_id']} v1: data.json 이 기록한 content_hash 와 다르다"]


def test_removing_a_vocabulary_a_version_uses_turns_stale_on_and_adding_does_not(acme):
    projects.create("globex", "Globex", USER)
    table = versions.save_draft(acme, AGENT, artifact_type="naming_table", title="네이밍 표",
                                data=naming_data(naming_row(), naming_row(channel="kakao")))["artifact_id"]
    assert versions.get(acme, table, 1)["vocab_refs"] == [
        "naming_rules#/codes/channel/kakao", "naming_rules#/codes/channel/meta", "naming_rules#/codes/objective/conv",
        "naming_rules#/levels/campaign",
    ]

    added = changes.add_vocab("naming_rules", "/codes/channel", "tiktok", USER, label="TikTok")  # 전역에 추가
    assert added["version"] == 2 and versions.get(acme, table, 1)["stale"] is False
    assert [event["action"] for event in added["events"]] == ["contract.changed", "contract.changed"]  # 프로젝트마다 한 줄
    assert added["events"][0]["detail"]["added"] == ["/codes/channel/tiktok"]

    removed = changes.put("naming_rules", {"codes": {"channel": {"kakao": None}}}, USER, project="acme")  # 프로젝트에서 삭제
    assert removed["events"][0]["detail"]["removed"] == ["/codes/channel/kakao"]
    stale = versions.get(acme, table, 1)
    assert (stale["status"], stale["stale"], stale["stale_reason"]) == ("draft", True, ["contract:naming_rules#/codes/channel/kakao"])
    assert store.load("globex").has("naming_rules#/codes/channel/kakao")  # 다른 프로젝트의 계약은 그대로다

    # 새 버전을 만들면 꺼지고, 그 뒤의 계약 저장이 예전 버전을 다시 켜지 않는다.
    versions.save_draft(acme, AGENT, artifact_type="naming_table", artifact_id=table, data=naming_data())
    changes.add_vocab("naming_rules", "/codes/channel", "line", USER, project="acme")
    assert [versions.get(acme, table, version)["stale"] for version in (1, 2)] == [False, False]
    with pytest.raises(artifact_types.ContractViolation):
        versions.save_draft(acme, AGENT, artifact_type="naming_table", artifact_id=table, data=naming_data(naming_row(channel="kakao")))


def test_replaying_the_log_restores_versions_stale_marks_and_reads(acme, loose_types):
    upstream = make_research(acme, summary="가격이 핵심")
    plan = versions.save_draft(acme, AGENT, artifact_type="content_plan", title="기획", data={**COMMON},
                               deps=[f"{upstream}#/summary"])["artifact_id"]
    versions.mark_checked(acme, AGENT, plan, 1)
    versions.mark_read(acme, USER, plan, 1)
    versions.save_draft(acme, AGENT, artifact_type="content_plan", artifact_id=upstream, data=research(summary="배송이 핵심"))
    versions.mark_checked(acme, AGENT, upstream, 2)
    versions.set_archived(acme, USER, upstream)
    live = dump_index()
    delete_index()
    index.reindex()
    assert dump_index() == live


WORKER = """
import sys
from haven_marketing.state import versions
from haven_marketing.state.workspace import Ctx, Workspace
number, artifact_id, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
data = {"schema_version": 1, "playbook_version": "test.1", "brief_id": None, "rows": []}
for step in range(count):
    versions.save_draft(Workspace("acme"), Ctx(actor="agent", agent=f"worker-{number}"),
                        artifact_type="naming_table", artifact_id=artifact_id, data=data)
"""


def test_processes_saving_the_same_artifact_get_consecutive_version_numbers(acme):
    first = versions.save_draft(acme, AGENT, artifact_type="naming_table", title="네이밍 표", data=naming_data())
    workers, steps = 5, 6
    run_workers(WORKER, workers, first["artifact_id"], str(steps))
    found = versions.list_versions(acme, first["artifact_id"])
    assert [item["version"] for item in found] == list(range(1, 2 + workers * steps))  # 늦은 쪽이 다음 번호
    assert versions.verify(acme) == []
    live = dump_index()
    delete_index()
    index.reindex()
    assert dump_index() == live


def _brief_contract_with_ratio(scale: int) -> dict:
    content = {key: value for key, value in store.default("brief").items() if key != "version"}
    content["properties"] = {**content["properties"], "ratio": {"type": "number", "x-haven-scale": scale}}
    return content


@pytest.mark.parametrize("later_scale", [1, 3])
def test_a_stored_version_hashes_the_same_after_its_schema_changes(acme, later_scale):
    """발견 7: 버전의 해시는 저장할 때의 자릿수 선언으로 계산한다. 나중에 스키마의 자릿수가 바뀌어도
    verify 가 통과하고, 내용이 안 바뀐 상위를 읽은 카드가 drifted 가 되지 않는다."""
    from haven_marketing.approvals import cards

    changes.put("brief", _brief_contract_with_ratio(2), USER)
    brief = versions.save_draft(acme, AGENT, artifact_type="brief", title="브리프", data=brief_data(ratio=0.25))["artifact_id"]
    versions.mark_checked(acme, AGENT, brief, 1)
    cards.approve(acme, USER, cards.create(acme, AGENT, brief, 1)["id"])
    table = versions.save_draft(acme, AGENT, artifact_type="naming_table", title="표", data=naming_data(brief_id=brief),
                                deps=[f"{brief}#/ratio"])
    versions.mark_checked(acme, AGENT, table["artifact_id"], 1)
    card = cards.create(acme, AGENT, table["artifact_id"], 1)
    recorded = versions.get(acme, brief, 1)["content_hash"]
    assert recorded == hashing.sha256_hex(hashing.canonical_json(
        artifacts_data(acme, brief), {"properties": {"ratio": {"x-haven-scale": 2}}}))

    changes.put("brief", _brief_contract_with_ratio(later_scale), USER)

    assert versions.verify(acme) == []
    assert cards.approve(acme, USER, card["id"])["status"] == "approved"
    assert versions.get(acme, brief, 1)["content_hash"] == recorded
    delete_index()
    index.reindex()  # 자릿수 선언은 로그 줄에 있어서 재생해도 같다
    assert versions.verify(acme) == []


def artifacts_data(acme, artifact_id: str) -> dict:
    return versions.read_data(acme, artifact_id, 1)


def test_the_scale_skeleton_is_empty_without_scales_and_exact_with_them():
    assert hashing.scale_schema(store.default("brief")) == {}
    schema = {"type": "object", "properties": {"name": {"type": "string"}, "rows": {"type": "array", "items": {
        "type": "object", "properties": {"share": {"type": "number", "x-haven-scale": 2}, "label": {"type": "string"}}}}},
        "additionalProperties": {"type": "number", "x-haven-scale": 1}}
    skeleton = hashing.scale_schema(schema)
    assert skeleton == {"properties": {"name": {}, "rows": {"items": {"properties": {"share": {"x-haven-scale": 2}, "label": {}}}}},
                        "additionalProperties": {"x-haven-scale": 1}}
    value = {"name": "x", "rows": [{"share": 0.5, "label": "a"}], "extra": 1.5}
    assert hashing.canonical_json(value, skeleton) == hashing.canonical_json(value, schema)


def test_text_that_cannot_be_written_as_utf8_is_refused_as_a_hash_error(acme):
    """검증 발견 1: 짝 없는 서로게이트가 든 값은 UnicodeEncodeError 가 아니라 HashError 로 거부되고 아무것도 남지 않는다."""
    for bad in ({"a": "\ud800"}, {"\udfff": 1}):
        with pytest.raises(hashing.HashError, match="UTF-8"):
            hashing.canonical_json(bad)
    log_before = layout.state_log_file("acme").read_bytes()
    with pytest.raises(hashing.HashError):
        versions.save_draft(acme, AGENT, artifact_type="brief", title="브리프",
                            data=brief_data(goal={"statement": "잘린 이모지 \ud83d"}))
    assert layout.state_log_file("acme").read_bytes() == log_before
    assert not (layout.workspace_dir("acme") / "artifacts").exists() or not list((layout.workspace_dir("acme") / "artifacts").glob("*/*/v*"))


def test_declared_attachment_hashes_need_the_files(acme, loose_types):
    """사소 12: data.json 의 attachments 에 해시만 적고 파일을 주지 않으면 저장하지 않는다."""
    with pytest.raises(StateError, match="attachments"):
        versions.save_draft(acme, AGENT, artifact_type="asset", title="배너", data={**COMMON, "attachments": {"a.png": "0" * 64}})


def test_a_brief_contract_that_reshapes_the_period_is_checked_without_crashing(acme):
    """사소 14: 브리프 계약에서 기간의 모양을 바꿔도 저장 검사가 TypeError 로 죽지 않는다."""
    content = {key: value for key, value in store.default("brief").items() if key != "version"}
    content["properties"] = {**content["properties"], "period": {"type": "string", "minLength": 1}}
    changes.put("brief", content, USER)
    saved = versions.save_draft(acme, AGENT, artifact_type="brief", title="브리프", data=brief_data(period="2027년 1분기"))
    assert saved["version"] == 1
    with pytest.raises(artifact_types.ContractViolation):
        versions.save_draft(acme, AGENT, artifact_type="brief", title="브리프", data=brief_data(period=""))


def test_a_project_folder_that_was_removed_can_be_made_again(acme):
    """사소 13: 폴더가 사라진 프로젝트의 인덱스 행은 재색인이 지우고, 같은 이름으로 다시 만들 수 있다."""
    import shutil

    versions.save_draft(acme, AGENT, artifact_type="brief", title="브리프", data=brief_data())
    shutil.rmtree(layout.workspace_dir("acme"))

    again = projects.create("acme", "다시 만든 프로젝트", USER)  # 재색인 없이도 된다

    assert again["name"] == "다시 만든 프로젝트" and versions.list_versions(Workspace("acme")) == []
    shutil.rmtree(layout.workspace_dir("acme"))
    assert index.reindex()["forgotten"] == ["acme"]
    assert dump_index()["project"] == []
