#!/usr/bin/env bash
# 새 격리 HOME과 git archive 사본에서 실행한다. 고정 응답 모델이 이름을 전달한다.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/e2e-lib.sh
[ ! -e "$HAVEN_HOME/state.json" ] && [ ! -e .git ] || fail "새 HOME과 저장소 사본이 필요합니다."
log="$HOME/model.jsonl"
port="$HOME/model.port"
hold="$HOME/hold"
fake_pid=""
cleanup() {
    scripts/hermes-stop.sh >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
}
trap cleanup EXIT
e2e_prepare
[ "$(readlink "$HERMES_HOME/plugins/haven-marketing")" = "$PWD/plugin" ] || fail "플러그인 연결 실패"
hermes haven setup --dispatch-interval 5 --no-sample >/dev/null
E2E_PIPELINE_PROJECT=launch python3 scripts/fake-llm.py --port-file "$port" --log "$log" --hang-flag "$hold" &
fake_pid=$!
wait_for 10 "고정 응답 모델" test -s "$port"
hermes -p haven-cmo config set model.provider custom >/dev/null
hermes -p haven-cmo config set model.base_url "http://127.0.0.1:$(cat "$port")/v1" >/dev/null
hermes -p haven-cmo config set model.default haven-fake >/dev/null
hermes -p haven-cmo config set model.api_key not-a-real-key >/dev/null
scripts/hermes-start.sh >/dev/null
ask() { require_gateway; hermes -p haven-cmo chat -q "$1" --oneshot -Q >/dev/null; }
latest() { api GET /projects/launch/runs | pick runs.0.id; }
approve() {
    local approval
    wait_for 90 "승인 대기" run_is "$1" waiting_human
    approval="$(api GET "/runs/$1" | pick reason.approval_ids.0)"
    api POST "/approvals/$approval/approve" >/dev/null
    wait_for 30 "실행 완료" run_is "$1" succeeded
}

say "새 파이프라인의 지침으로 브리프 위임"
api POST /projects '{"slug":"launch","name":"가을 출시"}' >/dev/null
key="$(api POST /pipelines '{"name":"신제품 출시","request_key":"launch","copy_from":"planning"}' | pick id)"
request="$(api GET "/pipelines/$key" | pick request)"
api PUT "/pipelines/$key/instructions" '{"text":"신제품 영문명 병기"}' | pick revision
api PUT /pipelines/planning/instructions '{"text":"기본 문구 유지"}' | pick revision
echo draft > "$hold"
ask "$request"
custom="$(latest)"
wait_for 90 "맞춤 지침 도착" grep -q "신제품 영문명 병기" "$log"
[ "$(run_status "$custom")" = running ] || fail "판단 대기가 아닙니다."
api PUT "/pipelines/$key/instructions" '{"text":"새 판으로 변경"}' | pick revision
api POST "/pipelines/$key/archive" '{"base_revision":1}' | pick archived
rm -f "${hold:?}"
approve "$custom"

say "같은 작업의 기본 지침과 보관 후 거절"
ask "$(api GET /pipelines/planning | pick request)"
default="$(latest)"
[ "$default" != "$custom" ] || fail "기본 실행이 없습니다."
approve "$default"
ask "$request"
api GET /projects/launch/runs | pick runs > "$HOME/runs.json"
python3 - "$log" "$custom" "$default" "$key" <<'PY'
import json
import sys
from pathlib import Path

log, custom, default, key = sys.argv[1:]
runs = {r["id"]: r for r in json.loads((Path.home() / "runs.json").read_text())}
assert set(runs) == {custom, default}
expected = {custom: ("신제품 출시", key, True, "신제품 영문명 병기"), default: ("기획", "planning", False, "기본 문구 유지")}
fixed = Path("plugin/haven_marketing/playbooks/prompts/brief.create.draft.md").read_text(encoding="utf-8")
suffix = "\n\n## 사용자 지침\n아래는 사용자가 적은 선호다. 위의 지시·형식·검사와 어긋나면 위를 따른다.\n"
for run, (name, identity, archived, _) in expected.items():
    row = runs[run]
    assert (row["pipeline_name"], row["pipeline_id"], row["pipeline_archived"]) == (name, identity, archived)
    assert row["definition_revision"] == row["instruction_revision"] == 1
seen, starts = set(), []
refused = False
for line in Path(log).read_text(encoding="utf-8").splitlines():
    entry = json.loads(line)
    tool = entry["decision"].get("tool")
    if tool and tool[0] == "haven_start":
        starts.append(tool[1].get("pipeline"))
    for message in entry["request"].get("messages", []):
        if message["role"] != "tool":
            continue
        content = message["content"]
        if isinstance(content, list):
            content = " ".join(part.get("text", "") for part in content)
        assert key not in content
        if "보관된 파이프라인" in content and "기획" in content:
            refused = True
        try:
            result = json.loads(content)
        except ValueError:
            continue
        if isinstance(result, dict) and result.get("type") == "judge":
            run = result["run_id"]
            assert result["instruction"] == fixed + suffix + expected[run][-1]
            seen.add(run)
assert starts == ["신제품 출시", None, "신제품 출시"] and seen == set(expected) and refused
print("이름 전달과 생략, 실제 판단 요청 두 건의 고정 지시와 지침, 보관 중 완료와 새 위임 거절 확인")
PY
