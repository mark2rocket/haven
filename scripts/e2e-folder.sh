#!/usr/bin/env bash
# 새 격리 HOME과 git archive 사본에서 실제 칸반·CMO 검수·사람 승인 뒤의 사본을 확인한다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
launchd_guard
[ ! -e "$HAVEN_HOME" ] || fail "새 격리 HOME이 필요하다"
fake_pid=""
cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    if [ -n "$fake_pid" ]; then
        kill "$fake_pid" 2>/dev/null || true
        wait "$fake_pid" 2>/dev/null || true
    fi
    launchd_unchanged
}
trap cleanup EXIT

say "실제 플러그인과 고정 응답 모델 준비"
e2e_prepare
[ "$HERMES_HOME/plugins/haven-marketing" -ef "$HAVEN_REPO_ROOT/plugin" ] || fail "플러그인 연결 확인"
hermes haven setup --dispatch-interval 3 >/dev/null
plan="$HOME/검수"
port="$HOME/port"
echo pass > "$plan"
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port" --log "$HOME/model.jsonl" --review-plan "$plan" &
fake_pid=$!
wait_for 10 "고정 응답 모델" test -s "$port"
hermes -p haven-cmo config set model.provider custom >/dev/null
hermes -p haven-cmo config set model.base_url "http://127.0.0.1:$(cat "$port")/v1" >/dev/null
hermes -p haven-cmo config set model.default haven-fake >/dev/null
hermes -p haven-cmo config set model.api_key not-a-real-key >/dev/null
"$E2E_SCRIPTS/hermes-start.sh" >/dev/null
api POST /projects '{"slug":"fall","name":"가을"}' | pick id
root="$HOME/Haven"
dir="$root/가을/1 기획"

delegate() {
    require_gateway
    hermes -p haven-cmo chat -q "HAVEN_START brief.create fall $1" --oneshot -Q >/dev/null
    run="$(api GET /projects/fall/runs | pick runs.0.id)"
    wait_for 240 "승인 대기" run_is "$run" waiting_human
    card="$(api GET "/runs/$run" | pick reason.approval_ids.0)"
    [ "$(api GET "/approvals/$card" | pick version)" = "$2" ] || fail "승인할 판이 다르다"
}
approve() {
    [ "$(api POST "/approvals/$card/approve" | pick run.status)" = succeeded ] || fail "승인 뒤 실행이 끝나지 않았다"
}
folder_state() {
    api GET /folders | python3 -c '
import json, sys
state = json.load(sys.stdin)["body"]
assert state["root"] == sys.argv[1]
item, = [v for v in state["projects"] if v["project"] == "fall"]
if sys.argv[2] == "failed":
    assert item["path"] is None and item["last_error"]["message"]
else:
    assert item["path"] == sys.argv[1] + "/가을"
    assert item["last_error"] is None and "1 기획/브리프 v1.md" in item["preserved"]' "$1" "$2"
}

say "첫 위임과 승인, 같은 결과를 고쳐 두 판 보존"
delegate '{"request":"가을 캠페인"}' 1
[ ! -e "$dir" ] || fail "승인 전에 사본을 만들었다"
aid="$(api GET "/approvals/$card" | pick artifact_id)"
approve
wait_for 30 "첫 판 사본" test -s "$dir/브리프 v1.md"
grep -q '가을 신제품 구매 전환을 늘린다' "$dir/브리프 v1.md"
grep -q '그대로 올림' "$dir/브리프 v1.md"
grep -q '30,000,000 KRW' "$dir/브리프 v1.md"
delegate "{\"request\":\"기간 다시 확인\",\"artifact_id\":\"$aid\"}" 2
approve
wait_for 30 "두 번째 판 사본" test -s "$dir/브리프 v2.md"
test -f "$dir/브리프 v1.md"
test -f "$dir/브리프 v2.md"
echo "직접 고친 파일" > "$dir/브리프 v1.md"
api POST /folders/refill '{"project":"fall"}' | pick root
folder_state "$root" ok
grep -qx '직접 고친 파일' "$dir/브리프 v1.md"

say "별도 위임의 CMO 다시 요청, 쓸 수 없는 위치에서 두 번째 판 승인과 복구"
echo "redo pass" > "$plan"
bad="$HOME/일반파일"
echo "내 파일" > "$bad"
api PUT /folders "{\"root\":\"$bad\"}" | pick previous_kept
delegate '{"request":"다른 캠페인"}' 2
[ "$(api GET "/runs/$run" | pick reviews.0.outcome)" = returned ] || fail "다시 요청 누락"
approve
wait_for 30 "위치 오류 기록" folder_state "$bad" failed
api PUT /folders "{\"root\":\"$root\"}" | pick previous_kept
folder_state "$root" ok
grep -qx '내 파일' "$bad"
grep -qx '직접 고친 파일' "$dir/브리프 v1.md"
[ ! -e "$dir/브리프 (2) v1.md" ] || fail "검수에서 돌아간 판이 있다"
grep -q '문장마다 분명히' "$dir/브리프 (2) v2.md"
cleanup
trap - EXIT
echo "e2e-folder: 통과"
