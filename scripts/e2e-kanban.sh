#!/usr/bin/env bash
# 실행 결합(PRD §3.2) 검증: Hermes 칸반 작업자가 Haven 실행기를 싣고 달리는지 실제 Hermes에서 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-kanban.sh
#
# 실키 없이 돈다. 모델 자리에는 고정 응답을 주는 scripts/fake-llm.py 를 둔다.
# 게이트가 둘인 가짜 플레이북(poc.two_gates)으로 다음을 확인한다.
#   CMO가 haven_start → 카드가 담당 프로필에 배정 → 디스패처가 작업자를 띄움 → 작업자가 haven_next·haven_submit
#   → 게이트에서 카드 blocked(needs_input) → 승인 → 새 작업자 세션이 이어감
#   → 두 번째 게이트에서 Hermes가 카드를 triage 로 보냄(막힘 반복 차단) → 승인 → 완료
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

log="$HAVEN_HOME/e2e-fake-llm.jsonl"
port_file="$HAVEN_HOME/e2e-fake-llm.port"
project="e2e$(date +%s)"
fake_pid=""
cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    rm -f "${port_file:?}"
}
trap cleanup EXIT

run_file() { ls "$HAVEN_HOME/workspaces/$project/runs"/*/run.json 2>/dev/null | head -1; }
run_field() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$(run_file)" "$1"; }
run_is() { [ "$(run_field status)" = "$1" ] && [ "$(run_field current_step)" = "$2" ]; }

say "준비: Hermes, 플러그인, 프로필 4개, 가짜 모델"
e2e_prepare
hermes haven setup --dispatch-interval 5 >/dev/null
rm -f "${log:?}" "${port_file:?}"
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" &
fake_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port_file"
for profile in haven-cmo haven-producer; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$port_file")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
"$E2E_SCRIPTS/hermes-start.sh" | head -1

say "CMO가 실행을 시작한다 (haven_start)"
require_gateway
hermes -p haven-cmo chat -q "HAVEN_POC_START poc.two_gates $project" --oneshot -Q | head -1
[ -n "$(run_file)" ] || fail "실행 기록이 생기지 않았다"
run_id="$(run_field id)"
card="$(run_field kanban_task_id)"
echo "실행 $run_id · 카드 $card"

say "첫 게이트: 카드 blocked, 실행 waiting_human"
wait_for 60 "카드 blocked" card_is "$card" blocked
run_is waiting_human confirm || fail "실행이 첫 게이트에서 기다리지 않는다: $(run_field status)/$(run_field current_step)"
hermes kanban show "$card" | grep -E "\] blocked " | cut -c1-200

say "승인 → 새 작업자가 이어서 두 번째 게이트까지"
hermes haven poc-approve "$project" "$run_id"
wait_for 60 "두 번째 게이트" run_is waiting_human confirm_again
wait_for 30 "카드 triage" card_is "$card" triage
hermes kanban show "$card" | grep -E "block_loop_detected" | cut -c1-200

say "승인 → 완료"
hermes haven poc-approve "$project" "$run_id"
wait_for 60 "카드 done" card_is "$card" done
[ "$(run_field status)" = succeeded ] || fail "실행이 succeeded 가 아니다: $(run_field status)"
echo "카드 done · 실행 succeeded"

say "작업자 세션과 도구 목록"
hermes kanban show "$card" --json | python3 -c '
import json, sys
events = json.load(sys.stdin)["events"]
kinds = [event["kind"] for event in events]
assert "protocol_violation" not in kinds and "gave_up" not in kinds, kinds
sessions = [event["payload"]["session_id"] for event in events if event["kind"] == "owner_admitted"]
assert len(sessions) == 3 and len(set(sessions)) == 3, sessions
print("작업자 실행 3번, 세션 3개(매번 새 세션), 프로토콜 위반 없음")
'
python3 - "$log" <<'PY'
import json, sys
banned = {"terminal", "process_manage", "execute_code", "read_file", "write_file", "patch", "search_files"}
# Haven이 카드를 막거나 끝낸 뒤에 Hermes가 작업자를 다시 깨워 보내는 재촉 문구
nudge = "A plain-text reply is NOT a terminal state"
seen = {"cmo": None, "worker": None}
for line in open(sys.argv[1], encoding="utf-8"):
    request = json.loads(line)["request"]
    assert nudge not in json.dumps(request["messages"]), "Hermes가 작업자를 재촉했다(모델 호출이 낭비된다)"
    tools = {tool["function"]["name"] for tool in request.get("tools") or []}
    role = "cmo" if "haven_start" in tools else "worker" if "haven_next" in tools else None
    if role:
        assert not (tools & banned), f"{role} 에게 금지 도구가 보였다: {sorted(tools & banned)}"
        seen[role] = tools
assert seen["cmo"] and seen["worker"], "CMO와 작업자의 모델 요청이 기록되지 않았다"
assert not ({"haven_next", "haven_submit"} & seen["cmo"]), "CMO에게 작업자 도구가 보였다"
assert {"haven_next", "haven_submit"} <= seen["worker"] and "haven_start" not in seen["worker"]
print("CMO 도구: haven_start 만 · 작업자 도구: haven_next, haven_submit · 터미널·파일·코드 실행 도구 없음 · 재촉 없음")
print("작업자에게 보인 도구 전체:", ", ".join(sorted(seen["worker"])))
PY

say "정리"
"$E2E_SCRIPTS/hermes-stop.sh"
hermes haven uninstall >/dev/null
echo
echo "e2e-kanban: 통과"
