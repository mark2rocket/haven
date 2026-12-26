"""부록 잠금: 부록의 Enum·경로·이벤트·계약 범위와 코드가 같다. 한쪽만 바뀌면 여기서 실패한다."""
from __future__ import annotations

import json
import re

import pytest
from appendix import APPENDIX, DOCS, section, table_rows, values

from haven_marketing import enums
from haven_marketing.contracts import store
from haven_marketing.state import index, layout

# Enum 이름 → 부록에서 그 값들이 적힌 자리(괄호 하나가 나열을 잡는다).
ANCHORS = {
    "project_status": r"- \*\*Project\*\*:[^\n]*`status\(([^)]*)\)`",
    "artifact_type": r"- `type`: `([^`]+)`",
    "gate_artifact_type": r"\*\*게이트 유형\*\*: ((?:`\w+`, )*`\w+`)\.",
    "non_gate_artifact_type": r"\*\*비게이트 유형\*\*: ((?:`\w+`, )*`\w+`)\.",
    "origin_kind": r"`origin_kind\(([^)]*)\)`",
    "version_status": r"\*\*상태 Enum \(전부\)\*\*: `([^`]+)`",
    "approval_status": r"### C\.3 승인\n\n\*\*Enum\*\*: `([^`]+)`",
    "approval_status_reserved": r"Phase 2 예약: `([^`]+)`",
    "run_status": r"### C\.4 실행 \(Run\)\n\n\*\*Enum\*\*: `([^`]+)`",
    "step_type": r"- \*\*StepResult\*\*:[^\n]*`type\(([^)]*)\)`",
    "step_status": r"- \*\*StepResult\*\*:[^\n]*`status\(([^)]*)\)`",
    "origin": r"- \*\*Run\*\*:[^\n]*`origin\(([^)]*)\)`",
    "actor": r'"actor"\(([^)]*)\)',
    "claim_kind": r"- \*\*Claim\*\*:[^\n]*`kind\(([^)]*)\)`",
    "evidence_source_type": r"`source_type\(([^)]*)\)`",
    "evidence_via": r"`via\(([^)]*)\)`",
    "evidence_level": r"- \*\*Evidence\*\*:[^\n]*`level\(([^)]*)\)`",
    "evidence_event": r"\*\*증거 사건 Enum \(전부\)\*\*: `([^`]+)`",
    "assumption_source": r"- \*\*Assumption\*\*[^\n]*`source\(([^)]*)\)`",
    "inbox_tag": r"`tag\(([^)]*)\)`",
    "connector_kind": r"- \*\*Connector\*\*:[^\n]*`kind\(([^)]*)\)`",
    "connector_provider": r"`provider\(([^)]*)\)`",
    "connector_status": r"- \*\*Connector\*\*:[^\n]*`status\(([^)]*)\)`",
    "access_level": r"- \*\*AgentAccess\*\*:[^\n]*`level\(([^)]*)\)`",
    "suggestion_status": r"- \*\*Suggestion\*\*[^\n]*`status\(([^)]*)\)`",
    "kanban_status": r"Hermes 칸반 상태는 `([^`]+)`이고",
    "kanban_block_reason": r"`blocked`의 사유는 `([^`]+)`다",
    "board_lane": r"\*\*작업 보드 열 Enum \(전부\)\*\*: `([^`]+)`",
    "board_flag": r"\*\*보드 표시 Enum \(전부\)\*\*: `([^`]+)`",
    "contract_name": r"\*\*계약 이름 Enum \(전부\)\*\*: `([^`]+)`",
    "contract_scope": r"\*\*범위 Enum \(전부\)\*\*: `([^`]+)`",
    "event_type": r"이벤트 봉투:[^\n]*\n`type`: ([^\n]+)\.",
    "log_action": r"\*\*`action` Enum \(전부\)\*\*: `([^`]+)`",
    "log_result": r"`result` Enum \(전부\): `([^`]+)`",
    "version_cause": r"\*\*원인 키 Enum \(전부\)\*\*: `([^`]+)`",
    "approval_event": r"\*\*사건 키 Enum \(전부\)\*\*: `([^`]+)`",
    "run_cause": r"\*\*실행 원인 키 Enum \(전부\)\*\*: `([^`]+)`",
    "run_reason": r"\*\*사유 Enum \(전부\)\*\*: `([^`]+)`",
    "review_status": r"\*\*검수 상태 Enum \(전부\)\*\*: `([^`]+)`",
    "review_verdict": r"\*\*판정 Enum \(전부\)\*\*: `([^`]+)`",
    "review_outcome": r"\*\*결과 Enum \(전부\)\*\*: `([^`]+)`",
    "review_close_reason": r"\*\*의견 없음 까닭 Enum \(전부\)\*\*: `([^`]+)`",
}


def test_every_enum_in_the_source_file_is_anchored_to_the_appendix():
    assert set(ANCHORS) == set(enums.ENUMS)


@pytest.mark.parametrize("name", sorted(ANCHORS))
def test_enum_values_equal_the_appendix(name):
    found = re.findall(ANCHORS[name], APPENDIX)
    assert len(found) == 1, f"부록에서 {name} 의 자리를 하나로 찾지 못했다: {found}"
    assert values(found[0]) == list(enums.values(name))


def test_gate_and_non_gate_types_split_all_artifact_types():
    gate, other = set(enums.values("gate_artifact_type")), set(enums.values("non_gate_artifact_type"))
    assert not gate & other and gate | other == set(enums.values("artifact_type"))
    assert enums.is_gate_type("brief") and not enums.is_gate_type("research")


def test_screen_labels_equal_the_design_glossary():
    glossary = section("## 7. 용어표 (화면에 쓰는 말)", (DOCS / "design.md").read_text(encoding="utf-8"))
    expected = {}
    for names, labels in table_rows(glossary):
        keys = [name.strip() for name in names.replace("`", "").removeprefix("origin: ").split("/")]
        expected.update(zip(keys, (label.strip() for label in labels.split("/")), strict=True))
    assert enums.LABELS == expected


def test_paths_equal_the_appendix_tree(home):
    """A절의 트리와 layout.py 가 만드는 경로가 같다."""
    tree = section("## A. 파일 구조와 원본 규칙").split("```text\n")[1].split("```")[0]
    documented, stack = set(), []
    for line in tree.splitlines()[1:]:
        marker = re.search(r"[├└]── ", line)
        depth, name = marker.start() // 4, line[marker.end():].split()[0]
        stack = [*stack[:depth], name.rstrip("/")]
        documented.add("/".join(stack))
    slug = "<project_slug>"
    built = {
        layout.runtime_dir(), layout.state_file(), layout.config_dir(), layout.roster_file(), layout.settings_file(),
        layout.connectors_file(), layout.access_file(), layout.global_contracts_dir(), layout.db_file(), layout.app_dir(), layout.plugin_copy_dir(),
        layout.seed_dir(), layout.sample_mark(), layout.folder_records_dir(),
        layout.pipeline_file("research").with_name("<pipeline_id>.json"),
        layout.custom_tasks_dir() / "<task_id>.json",
        layout.custom_pipelines_dir() / "<pipeline_id>.json",
        layout.agent_instructions_file("cmo").with_name("<agent_id>.json"),
        layout.agent_delivery_file("cmo").with_name("<agent_id>.json"),
        layout.workspace_dir(slug), layout.project_file(slug), layout.project_contracts_dir(slug),
        layout.version_dir(slug, "<type>", "<artifact_id>", "<n>"), layout.evidence_dir(slug, "<evidence_id>"),
        layout.source_file(slug, "<source_id>"), layout.run_dir(slug, "<run_id>"), layout.exports_dir(slug), layout.state_log_file(slug),
    }
    assert layout.pipeline_file("research").name == "research.json"
    assert documented == {str(path.relative_to(layout.haven_home())) for path in built}
    assert layout.haven_home() == home / ".haven"


def test_contract_files_and_scopes_equal_the_appendix_table():
    rows = table_rows(section("## E. 계약과 고정 목록").split("\n\n")[1])
    scope_names = {"전역": ("global",), "전역 + 프로젝트": ("global", "project"), "프로젝트": ("project",)}
    documented = {file.strip("`"): scope_names[scope] for file, _, scope in rows}
    assert documented == {store.file_name(name): store.SCOPES[name] for name in enums.values("contract_name")}


def test_log_line_fields_and_reducers_equal_the_appendix():
    fields = re.search(r"`state_log\.jsonl` 한 줄[^\n]*: `\{ ([^}]*) \}`", APPENDIX).group(1)
    documented = [re.match(r'"(\w+)"', part.strip()).group(1) for part in fields.split(", ")]
    from haven_marketing.state import log

    line = log.build_line(seq=1, ts=log.now(), actor="system", origin="user", action="project.created", target={})
    assert documented == ["seq", "txn", "txn_len", *[key for key in line if key != "seq"]]
    # 표의 action 은 전부 Enum 에 있고, 인덱스에 반영되는 action 은 표에 인덱스 칸이 채워져 있다.
    rows = table_rows(section("## J. 상태 로그"))
    indexed = set()
    for row in rows:
        actions = values(row[0])
        assert set(actions) <= set(enums.values("log_action"))
        if not row[4].startswith("—"):
            indexed.update(actions)
    assert {action for row in rows for action in values(row[0])} == set(enums.values("log_action"))
    assert indexed == set(index.REDUCERS)


def test_index_tables_carry_the_appendix_fields(home):
    """B절의 필드가 인덱스 표의 열로 있다(이 노드가 만드는 표)."""
    model = section("## B. 데이터 모델 (SQLite 인덱스)")
    connection = index.connect()
    try:
        for entity, table in (("Project", "project"), ("Artifact", "artifact"), ("ArtifactVersion", "artifact_version"),
                              ("Approval", "approval"), ("ThreadLink", "thread_link"), ("Run", "run"),
                              ("StepResult", "step_result"), ("TaskExtra", "task_extra"), ("Evidence", "evidence"),
                              ("Review", "review")):
            line = re.search(rf"- \*\*{entity}\*\*: ([^\n]*)", model).group(1)
            documented = {re.match(r"\w+", item).group(0) for item in re.findall(r"`([^`]+)`", line) if "→" not in item}
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            assert documented <= columns | {"project_id"}, (entity, documented - columns)
    finally:
        connection.close()


def test_the_enum_source_is_one_plain_json_file_the_ui_can_read():
    source = json.loads((layout.Path(enums.__file__).with_name("enums.json")).read_text(encoding="utf-8"))
    assert set(source) == {"$comment", "enums", "labels"}
    assert all(isinstance(item, list) and all(isinstance(value, str) for value in item) for item in source["enums"].values())


# ---- C.4: 실행 전이 표와 재시도 예산 ----

BUDGET_HEADING = "\n재시도 예산 (실행기가 소유한다"


def test_run_transitions_are_the_c4_table():
    from appendix import transition

    from haven_marketing.state.transitions import ENDED_RUN, RUN_TRANSITIONS

    rows = table_rows(section("### C.4 실행 (Run)").split(BUDGET_HEADING)[0])
    documented = {}
    for cell, _when, cause in rows:
        sources, target = transition(cell)
        documented[cause.strip("`")] = (frozenset(None if source == "(없음)" else source for source in sources), target)
    assert documented == RUN_TRANSITIONS
    assert [cause.strip("`") for _, _, cause in rows] == list(enums.values("run_cause"))  # 표의 순서가 Enum 의 순서다
    statuses = {status for sources, target in RUN_TRANSITIONS.values() for status in (*sources, target)} - {None}
    assert statuses == set(enums.values("run_status"))
    assert ENDED_RUN == {status for status in statuses if not any(status in sources for sources, _ in RUN_TRANSITIONS.values())}


def test_the_retry_budget_is_the_c4_budget_table():
    from haven_marketing.state.transitions import RETRY_BUDGET

    counts = {"없음": 0}
    rows = table_rows(section("### C.4 실행 (Run)").split(BUDGET_HEADING)[1])
    documented = {}
    for step, _kind, retries, _after in rows:
        if step == "모든 단계":  # 정체 재시도는 M2(운영 화면)에서 만든다
            continue
        found = re.search(r"(\d+)회", retries)
        documented[step.strip("`")] = int(found.group(1)) if found else counts[retries]
    assert documented == RETRY_BUDGET
    assert set(RETRY_BUDGET) | {"gate"} == set(enums.values("step_type"))
