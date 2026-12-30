#!/usr/bin/env bash
# git archive v0.3.2 | HOME=$(scripts/new-home.sh) scripts/e2e-pipeline-upgrade.sh
# v0.3.3·v0.3.4·v0.3.5·v0.3.6·v0.3.7·v0.3.8·v0.3.9도 같은 방식으로 별도 HOME에서 확인한다.
# v0.3.4(색인 12)에서는 CMO 검수(6단계)가 생기기 전의 실행도 본다: 승인을 기다리던 실행은 검수로 돌아가지 않고 그대로 승인되며,
# 판단 중이던 실행은 멈추지 않고 이어 가고, 끝난 실행은 "검수 기록 없음"으로 읽힌다.
# 현재 작업 사본도 git archive에서 펼쳐 실행한다. 이전 설치는 표준 입력으로 받는다.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/e2e-lib.sh
[ ! -e "$HAVEN_HOME/state.json" ] || fail "새 격리 HOME이 필요하다"
old="$HOME/previous"
mkdir "$old"
tar -xf - -C "$old"
"$old/scripts/haven-bootstrap.sh" > "$HOME/previous.log"
trap 'scripts/hermes-stop.sh >/dev/null' EXIT
# 앱 배포 버전은 desktop/package.json이 소유한다. 플러그인 버전과 다르다.
previous="$(node -p 'require(process.argv[1]).version' "$old/desktop/package.json")"
export OLD_VERSION="$previous"
case "$previous" in
    0.3.2) export OLD_SCHEMA=10 ;;
    0.3.3) export OLD_SCHEMA=11 ;;
    0.3.4) export OLD_SCHEMA=12 ;;
    0.3.5|0.3.6|0.3.7|0.3.8|0.3.9) export OLD_SCHEMA=14 ;;
    *) fail "v0.3.2~v0.3.9 사본이 아니다" ;;
esac
plugin_python() {
    PYTHONPATH="$1/plugin" uv run --no-project --python 3.14 --with-requirements plugin/tests/requirements.txt python -
}

say "기존 설치에서 판단을 기다리는 실행을 만들고 색인 $OLD_SCHEMA 확인"
plugin_python "$old" <<'PY'
import os
from pathlib import Path
from haven_marketing.runner import engine
from haven_marketing.state import projects
from haven_marketing.state.workspace import Ctx, Workspace

projects.create("before", "기존 프로젝트", Ctx(actor="user"))
schema = int(os.environ["OLD_SCHEMA"])
if schema >= 11:
    from haven_marketing import pipelines
    pipelines.save("planning", "첫 지침")
opened = engine.start("brief.create", "before", {"request": "기존 요청"}, engine.USER)
assert opened["type"] == "judge"
with Workspace("before").read() as db:
    assert db.execute("pragma user_version").fetchone()[0] == schema
if schema >= 11:
    assert opened["instruction"].endswith("첫 지침")
if schema == 14:
    import json
    from haven_marketing.approvals import cards
    from haven_marketing.runner import controls
    draft = json.loads(Path("evals/judge-fixtures.json").read_text(encoding="utf-8"))["brief.create/draft"]
    saved = engine.start("brief.create", "before", {"request": "기존 확정본"}, engine.USER)
    pending = engine.submit("before", saved["run_id"], draft, engine.USER)
    approval, = pending["reason"]["approval_ids"]
    cards.approve(Workspace("before"), Ctx(actor="user"), approval)
    assert controls.after_decision("before", approval)["status"] == "succeeded"
    # 프로젝트 폴더는 v0.3.6에서 생겼다: v0.3.5 설치에는 없고 v0.3.6부터는 승인 때 이미 채운다.
    assert (Path.home() / "Haven").exists() == (os.environ["OLD_VERSION"] in ("0.3.6", "0.3.7", "0.3.8", "0.3.9"))
if schema == 12:  # 승인을 기다리는 실행과 끝난 실행(검수가 없던 판)
    import json
    draft = json.loads(Path("evals/judge-fixtures.json").read_text(encoding="utf-8"))["brief.create/draft"]
    gated = engine.start("brief.create", "before", {"request": "승인 대기"}, engine.USER)
    waiting = engine.submit("before", gated["run_id"], draft, engine.USER)
    assert waiting["status"] == "waiting_human" and waiting["reason"]["kind"] == "approval", waiting
    (Path.home() / "gated-id").write_text(gated["run_id"])
    (Path.home() / "approval-id").write_text(waiting["reason"]["approval_ids"][0])
if schema >= 11:
    pipelines.save("planning", "둘째 지침")
(Path.home() / "run-id").write_text(opened["run_id"])
PY

# v0.3.2에는 지침 저장 기능이 없다. 새 저장기로 미리 쓴 설정이 준비 과정에서 보존되는지 본다.
if [ "$OLD_SCHEMA" = 10 ]; then
    plugin_python "$PWD" <<'PY'
from haven_marketing import pipelines
pipelines.save("planning", "첫 지침")
pipelines.save("planning", "둘째 지침")
PY
fi
file="$HAVEN_HOME/config/pipelines/planning.json"
cp "$file" "$HOME/before.json"
scripts/haven-bootstrap.sh > "$HOME/current.log"
cmp "$file" "$HOME/before.json"
[ "$(readlink "$HERMES_HOME/plugins/haven-marketing")" = "$PWD/plugin" ] || fail "현재 플러그인 연결 실패"
scripts/hermes-start.sh >/dev/null
if [ "$OLD_SCHEMA" = 14 ]; then
    folder="$HOME/Haven/기존 프로젝트"
    # 목차가 확정본 파일보다 먼저 있을 수 있다(v0.3.6 설치). 확정본 파일과 목차의 그 줄을 함께 기다린다.
    filled() { [ -f "$folder/1 기획/브리프 v1.md" ] && grep -q "브리프 v1.md" "$folder/목차.md"; }
    wait_for 60 "기동 시 기존 확정본 채우기" filled
    grep -q '가을 신제품 구매 전환을 늘린다' "$folder/1 기획/브리프 v1.md"
    grep -q '의견 없음' "$folder/1 기획/브리프 v1.md"
    grep -q '브리프 v1.md' "$folder/목차.md"
    echo "v${previous}에서 승인한 판이 폴더에 있음 확인"
fi
run="$(cat "$HOME/run-id")"
api GET "/runs/$run" | python3 -c '
import json, os, sys
run = json.load(sys.stdin)["body"]
assert run["id"] == sys.argv[1] and run["args"] == {"request": "기존 요청"}
assert run["definition_revision"] == (1 if os.environ["OLD_SCHEMA"] in ("12", "14") else None)
assert run["review"] == {"recorded": False, "current": None, "redo": None, "redo_used": 0, "redo_left": 1}, run["review"]
if os.environ["OLD_SCHEMA"] == "10":
    assert run["pipeline_id"] is None and run["instruction_revision"] is None
else:
    assert (run["pipeline_id"], run["pipeline_name"], run["instruction_revision"]) == ("planning", "기획", 1)' "$run"
[ "$(api GET /pipelines/planning | pick current.text)" = "둘째 지침" ] || fail "현재 판 손실"
[ "$(api GET /pipelines/planning/instructions/1 | pick text)" = "첫 지침" ] || fail "과거 판 손실"
plugin_python "$PWD" <<'PY'
import os
from pathlib import Path
from haven_marketing.runner import engine
from haven_marketing.state.workspace import Workspace

with Workspace("before").read() as db:
    assert db.execute("pragma user_version").fetchone()[0] == 14
    import json
    from haven_marketing.state import layout
    history = [json.loads(line) for line in layout.state_log_file("before").read_text().splitlines()]
    for row in db.execute("SELECT id, attempt_seq FROM run WHERE project_id='before'"):
        assert row["attempt_seq"] == max(line["seq"] for line in history if line["run_id"] == row["id"]
                                         and line["action"] in ("run.updated", "step.updated", "task.linked"))
continued = engine.next_step("before", (Path.home() / "run-id").read_text(), engine.USER)
if os.environ["OLD_SCHEMA"] == "10":
    assert "사용자 지침" not in continued["instruction"]
else:
    assert continued["instruction"].endswith("첫 지침")
new = engine.start("brief.create", "before", {"request": "새 요청"}, engine.USER)
assert new["instruction"].endswith("둘째 지침")
# 이어 하기와 새 지침을 확인한 두 실행은 더 이상 판단을 기다릴 필요가 없다.
from haven_marketing.runner import controls
for reply in (continued, new):
    assert controls.cancel("before", reply["run_id"])["status"] == "cancelled"
PY
if [ "$OLD_SCHEMA" = 12 ]; then
    gated="$(cat "$HOME/gated-id")"
    approval="$(cat "$HOME/approval-id")"
    api GET "/approvals/$approval" | python3 -c '
import json, sys
card = json.load(sys.stdin)["body"]
assert card["status"] == "pending" and card["review"]["recorded"] is False and card["review"]["current"] is None, card["review"]
print("업데이트 전 승인 카드: pending 그대로 · 검수 기록 없음")'
    run_is "$gated" waiting_human || fail "승인을 기다리던 실행이 그대로가 아니다: $(run_status "$gated")"
    api GET "/projects/before/board" | python3 -c '
import json, sys
(card,) = [c for c in json.load(sys.stdin)["body"]["cards"] if c["run_id"] == sys.argv[1]]
assert (card["status"], card["lane"], card["turn"], card["review"]["recorded"]) == ("waiting_human", "review", True, False), card
print("작업 보드: 검수 열·내 차례 그대로, 검수 기록 없음")' "$gated"
    [ "$(api POST "/approvals/$approval/approve" | pick run.status)" = succeeded ] || fail "업데이트 전 승인 대기 실행이 끝나지 않았다"
    api GET "/runs/$gated" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
assert run["reviews"] == [] and "review_opened" not in json.dumps(run), run["reviews"]
print("승인 대기 실행: 검수로 돌아가지 않고 사람 승인으로 완료")'
fi
api GET /projects/before/runs | python3 -c '
import json, sys
assert all(run["status"] in ("succeeded", "cancelled", "failed") for run in json.load(sys.stdin)["body"]["runs"])'
echo "v$previous 실행 열기·이어 하기, 시도 순번 재생과 두 판 보존, 신규 실행에만 새 지침 적용, 옛 실행은 검수 기록 없음 확인"
