"""계약 바꾸기의 잠금과 전역 변경 저널(부록 E·G): 동시에 더한 어휘가 남고, 전역 변경이 프로젝트 하나 때문에 반쯤 남지 않는다."""
from __future__ import annotations

import json

from conftest import naming_data, naming_row, run_workers

from haven_marketing.contracts import changes, store
from haven_marketing.state import layout, projects, versions
from haven_marketing.state.workspace import Ctx, Workspace

USER = Ctx(actor="user")
AGENT = Ctx(actor="agent", agent="haven-producer", run_id="run_1")

ADD_VOCAB_WORKER = """
import sys
from haven_marketing.contracts import changes
from haven_marketing.state.workspace import Ctx
number, project = sys.argv[1], sys.argv[2] or None
for index in range(6):
    code = f"{'p' if project else 'g'}{number}x{index}"
    changes.add_vocab("naming_rules", "/codes/channel", code, Ctx(actor="user"), project=project)
"""


def test_vocabulary_added_at_the_same_time_is_all_kept(acme):
    """발견 3: 읽고-고치고-쓰기가 한 잠금 안이다. 여러 프로세스가 동시에 더한 값이 서로를 지우지 않는다."""
    for project, scope, prefix in (("", "global", "g"), ("acme", "project", "p")):
        expected = {f"{prefix}{number}x{index}" for number in range(6) for index in range(6)}
        run_workers(ADD_VOCAB_WORKER, 6, project)
        layer = store.read_layer("naming_rules", scope, project or None)
        assert expected <= set(layer["codes"]["channel"]), sorted(expected - set(layer["codes"]["channel"]))
        assert layer["version"] == (1 if scope == "global" else 0) + 36  # 저장 한 번에 1씩, 하나도 겹쳐 쓰지 않았다
    assert len(store.load("acme").codes("naming_rules", "/codes/channel")) == 4 + 72


def _kakao_table(slug: str) -> str:
    projects.create(slug, slug, USER)
    saved = versions.save_draft(Workspace(slug), AGENT, artifact_type="naming_table", title="표",
                                data=naming_data(naming_row(channel="kakao")))
    return saved["artifact_id"]


def _without_kakao() -> dict:
    content = {key: value for key, value in store.default("naming_rules").items() if key != "version"}
    content["codes"] = {**content["codes"], "channel": {code: entry for code, entry in content["codes"]["channel"].items()
                                                         if code != "kakao"}}
    return content


def _contract_lines(slug: str) -> list[dict]:
    lines = [json.loads(line) for line in layout.state_log_file(slug).read_text(encoding="utf-8").splitlines()]
    return [line for line in lines if line["action"] == "contract.changed"]


def test_a_global_change_is_not_left_half_done_by_one_unreadable_project():
    """발견 6: 로그가 깨진 프로젝트가 있어도 전역 변경은 나머지 프로젝트에 반영되고, 깨진 프로젝트는 저널에 남았다가
    읽을 수 있게 되면 이어서 끝난다."""
    table_a, table_b = _kakao_table("r6a"), _kakao_table("r6b")
    good_log = layout.state_log_file("r6a").read_bytes()
    layout.state_log_file("r6a").write_bytes(b"{broken\n" + good_log)

    result = changes.put("naming_rules", _without_kakao(), USER)

    assert result["pending_projects"] == ["r6a"]
    assert "kakao" not in store.read_layer("naming_rules", "global")["codes"]["channel"]
    stale = versions.get(Workspace("r6b"), table_b, 1)
    assert stale["stale"] and stale["stale_reason"] == ["contract:naming_rules#/codes/channel/kakao"]
    assert [line["detail"]["to_version"] for line in _contract_lines("r6b")] == [2]
    assert changes.finish_pending()["pending"] == {"naming_rules v2": ["r6a"]}  # 아직 읽을 수 없다. 다른 일은 막지 않는다

    layout.state_log_file("r6a").write_bytes(good_log)
    from haven_marketing.state import index
    index.reindex()
    finished = changes.finish_pending()

    assert finished["pending"] == {} and [line["action"] for line in finished["events"]] == ["contract.changed", "artifact.stale"]
    assert versions.get(Workspace("r6a"), table_a, 1)["stale"] is True
    assert [(line["detail"]["from_version"], line["detail"]["to_version"], line["detail"]["removed"])
            for line in _contract_lines("r6a")] == [(1, 2, ["/codes/channel/kakao"])]
    assert changes.finish_pending() == {"events": [], "pending": {}}  # 다시 불러도 줄이 늘지 않는다
    assert len(_contract_lines("r6a")) == len(_contract_lines("r6b")) == 1


def test_a_global_change_cut_off_at_any_point_is_finished_by_the_next_access():
    """발견 6: 저널을 쓴 뒤 어디서 끊겨도(전역 파일 쓰기 전, 프로젝트 줄 사이, 줄을 붙이고 저널을 고치기 전) 다음 접근이 끝낸다."""
    table_a, table_b = _kakao_table("r6a"), _kakao_table("r6b")
    new = {**_without_kakao(), "version": 2}
    entry = {"id": "chg_cut", "name": "naming_rules", "from_version": 1, "content": new,
             "summary": {"added": [], "removed": ["/codes/channel/kakao"], "changed": []}, "remaining": ["r6a", "r6b", "gone"],
             "ctx": {"actor": "user", "origin": "user", "agent": None, "run_id": None}}
    # (1) 저널만 쓰고 끊겼다: 전역 파일도 프로젝트 줄도 없다.
    layout.global_contracts_dir().mkdir(parents=True)
    changes._write_journal([entry])
    assert store.read_layer("naming_rules", "global") is None

    changes.finish_pending()

    assert store.read_layer("naming_rules", "global") == new
    assert versions.get(Workspace("r6a"), table_a, 1)["stale"] and versions.get(Workspace("r6b"), table_b, 1)["stale"]
    assert not changes._journal_file().exists()
    # (2) r6a 에 줄을 붙인 뒤 저널을 고치기 전에 끊겼다: 저널에는 r6a 가 아직 남아 있다. 줄은 한 번만 남는다.
    changes._write_journal([entry])
    before = {slug: layout.state_log_file(slug).read_bytes() for slug in ("r6a", "r6b")}
    assert changes.finish_pending() == {"events": [], "pending": {}}
    assert {slug: layout.state_log_file(slug).read_bytes() for slug in ("r6a", "r6b")} == before
    # 다음 전역 계약 쓰기도 남은 저널을 먼저 끝낸다.
    changes._write_journal([{**entry, "id": "chg_again"}])
    assert changes.add_vocab("naming_rules", "/codes/channel", "tiktok", USER)["version"] == 3
    assert not changes._journal_file().exists()
