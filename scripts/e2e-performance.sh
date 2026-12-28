#!/usr/bin/env bash
# HOME=$(scripts/new-home.sh) scripts/e2e-performance.sh   (새 git archive 사본)
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
launchd_guard
[ ! -e "$HAVEN_HOME" ] && [ ! -e "$HAVEN_REPO_ROOT/.git" ] || fail "새 격리 HOME과 저장소 사본이 필요합니다."
fake_pid=""
created=""
active_runs() {
    api GET /projects/winter/runs | python3 -c '
import json, sys
print(" ".join(r["id"] for r in json.load(sys.stdin)["body"]["runs"]
               if r["status"] not in ("succeeded", "failed", "cancelled")))'
}

cleanup() {
    local pending rid
    if [ -n "$created" ]; then
        pending="$(active_runs)" || fail "실행 상태를 확인할 수 없습니다."
        for rid in $pending; do api POST "/runs/$rid/cancel" >/dev/null; done
        pending="$(active_runs)" || fail "취소한 실행을 확인할 수 없습니다."
        [ -z "$pending" ] || fail "끝나지 않은 실행이 있습니다."
    fi
    "$E2E_SCRIPTS/hermes-stop.sh"
    if [ -n "$fake_pid" ]; then
        kill "$fake_pid" 2>/dev/null || true
        wait "$fake_pid" 2>/dev/null || true
    fi
    launchd_unchanged
    if pgrep -f "$HERMES_HOME/" >/dev/null; then fail "격리 게이트웨이 프로세스가 남았습니다"; fi
}
trap cleanup EXIT

say "실제 플러그인과 고정 응답 모델 준비"
e2e_prepare
[ "$HERMES_HOME/plugins/haven-marketing" -ef "$HAVEN_REPO_ROOT/plugin" ] || fail "플러그인 연결 확인"
hermes haven setup --dispatch-interval 3 >/dev/null
port="$HOME/port"
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port" --log "$HOME/model.jsonl" &
fake_pid=$!
wait_for 10 "고정 응답 모델" test -s "$port"
for profile in haven-cmo haven-performance; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$port")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
"$E2E_SCRIPTS/hermes-start.sh" >/dev/null
set_team_mode
api POST /projects '{"slug":"winter","name":"겨울"}' | pick id
created=1
upload() {
    api POST /projects/winter/imports "$(python3 -c '
import base64, json, sys
csv = """date,channel,campaign,spend,impressions,clicks,conversions,revenue
2026-12-06,meta,캠페인비공개표식,100,1000,20,2,200
2026-12-07,meta,캠페인비공개표식,200,1500,30,3,400
"""
print(json.dumps({"kind":"performance", "currency":"KRW", "file_name":sys.argv[1],
                  "content_base64":base64.b64encode(csv.encode()).decode()}))' "$1")" | pick evidence_id
}
delegate() {
    require_gateway
    hermes -p haven-cmo chat -q 'HAVEN_START perf.summarize winter {}' --oneshot -Q >/dev/null
}

say "겹친 성과 파일 두 개로는 시작 거절"
first=$(upload first.csv)
second=$(upload second.csv)
delegate
[ "$(api GET /projects/winter/runs | pick runs)" = "[]" ] || fail "겹치는 자료로 실행이 생겼습니다."
grep -q '가져오기 목록에서 한쪽을 빼 주세요' "$HOME/model.jsonl"
api POST "/projects/winter/imports/$second/exclude" '{}' | pick excluded

say "채팅에서 다시 위임하고 숫자 반려와 재작성, 검수 뒤 완료 확인"
delegate
run=$(api GET /projects/winter/runs | pick runs.0.id)
wait_for 180 "성과 요약 완료" run_is "$run" succeeded
check_run_owner "$run" performance
api GET "/runs/$run" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
assert [(s["step_key"],s["status"]) for s in run["steps"]] == [(k,"succeeded") for k in ("load","compute","interpret","save")]
assert run["steps"][2]["attempt"] == 2
review, = run["reviews"]
assert review["verdict"] == "pass" and review["comment"] and not review["self_review"]'
aid=$(api GET '/inbox?project=winter' | python3 -c '
import json, sys
inbox = json.load(sys.stdin)["body"]
assert not inbox["items"]
item, = inbox["unread"]
assert item["type"] == "performance_summary"
print(item["artifact_id"])')
api GET /projects/winter/performance > "$HOME/dashboard.json"
api GET "/artifacts/$aid/versions/1" | python3 -c '
import json, sys
data = json.load(sys.stdin)["body"]["data"]
assert [s["evidence_id"] for s in data["files"]] == [sys.argv[1]]
assert data["unused_files"] == [{"file_name": "second.csv", "reason": "excluded"}]
assert data["output"] == json.load(open(sys.argv[2]))["body"]["output"]
assert data["output"]["total"]["spend"] == 300 and data["output"]["campaigns"][0]["campaign"] == "캠페인비공개표식"
assert "증분 효과가 아닙니다" in data["interpretation"]["cautions"][0]' "$first" "$HOME/dashboard.json"
doc="$HOME/Haven/겨울/5 분석/성과 요약 v1.md"
wait_for 30 "분석 폴더 사본" test -s "$doc"
grep -q '성과 요약 · 2026-12-06 ~ 2026-12-07' "$doc"
grep -q '매체가 보고한 수치이며 광고의 증분 효과를 뜻하지 않습니다.' "$doc"
grep -q 'second.csv · 사용자가 뺌' "$doc"
grep -q '그대로 올림' "$doc"
grep -q '캠페인비공개표식' "$doc"
python3 - "$HOME/model.jsonl" "$HAVEN_HOME/workspaces/winter/state_log.jsonl" <<'PY'
import json, sys
from pathlib import Path

calls, audit = [Path(path).read_text() for path in sys.argv[1:]]
assert "캠페인비공개표식" not in calls + audit
assert "persisted-output" not in calls
tools = [json.loads(line)["decision"].get("tool", [""])[0] for line in calls.splitlines()]
assert tools.count("haven_submit") == 2 and "haven_review_read" in tools and "haven_review_submit" in tools
PY
trap - EXIT
cleanup
echo "e2e-performance: 통과"
