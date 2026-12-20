#!/usr/bin/env bash
# git archive v0.3.2 | HOME=$(scripts/new-home.sh) scripts/e2e-pipeline-upgrade.sh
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
[ "$(node -p 'require(process.argv[1]).version' "$old/desktop/package.json")" = 0.3.2 ] || fail "v0.3.2 사본이 아니다"
plugin_python() {
    PYTHONPATH="$1/plugin" uv run --no-project --python 3.14 --with-requirements plugin/tests/requirements.txt python -
}

say "기존 설치에서 판단을 기다리는 실행을 만들고 색인 10 확인"
plugin_python "$old" <<'PY'
from pathlib import Path
from haven_marketing.runner import engine
from haven_marketing.state import projects
from haven_marketing.state.workspace import Ctx, Workspace

projects.create("before", "기존 프로젝트", Ctx(actor="user"))
opened = engine.start("brief.create", "before", {"request": "기존 요청"}, engine.USER)
assert opened["type"] == "judge"
with Workspace("before").read() as db:
    assert db.execute("pragma user_version").fetchone()[0] == 10
(Path.home() / "run-id").write_text(opened["run_id"])
PY

# v0.3.2에는 지침 저장 기능이 없다. 새 저장기로 미리 쓴 설정이 준비 과정에서 보존되는지 본다.
plugin_python "$PWD" <<'PY'
from haven_marketing import pipelines
pipelines.save("planning", "첫 지침")
pipelines.save("planning", "둘째 지침")
PY
file="$HAVEN_HOME/config/pipelines/planning.json"
cp "$file" "$HOME/before.json"
scripts/haven-bootstrap.sh > "$HOME/current.log"
cmp "$file" "$HOME/before.json"
[ "$(readlink "$HERMES_HOME/plugins/haven-marketing")" = "$PWD/plugin" ] || fail "현재 플러그인 연결 실패"
scripts/hermes-start.sh >/dev/null
run="$(cat "$HOME/run-id")"
api GET "/runs/$run" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
assert run["id"] == sys.argv[1] and run["args"] == {"request": "기존 요청"}
assert run["pipeline_id"] is None and run["instruction_revision"] is None' "$run"
[ "$(api GET /pipelines/planning | pick current.text)" = "둘째 지침" ] || fail "현재 판 손실"
[ "$(api GET /pipelines/planning/instructions/1 | pick text)" = "첫 지침" ] || fail "과거 판 손실"
plugin_python "$PWD" <<'PY'
from pathlib import Path
from haven_marketing.runner import engine
from haven_marketing.state.workspace import Workspace

with Workspace("before").read() as db:
    assert db.execute("pragma user_version").fetchone()[0] == 11
continued = engine.next_step("before", (Path.home() / "run-id").read_text(), engine.USER)
assert "사용자 지침" not in continued["instruction"]
assert engine.start("brief.create", "before", {"request": "새 요청"}, engine.USER)["instruction"].endswith("둘째 지침")
PY
echo "v0.3.2 실행 열기·이어 하기, 색인 11과 두 판 보존, 신규 실행에만 적용 확인"
