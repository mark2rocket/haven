#!/usr/bin/env bash
# CMO 검수(6단계) 검증: 실제 Hermes 칸반에서 실행이 작업자 → CMO 검수 → 작업자 → CMO 검수 → 사람으로 넘어갔다 돌아오는지 본다.
#
#   git archive HEAD | (펼친 사본에서) HOME=$(scripts/new-home.sh) scripts/e2e-review.sh
#
# 실키를 쓰지 않는다. 모델 자리에는 scripts/fake-llm.py 를 둔다. 검수 세션의 판정 순서는 --review-plan 파일이 정한다.
#   1. brief.create(CMO 작업자, 자기 결과 검수): 검수 "다시 요청" → 작업자에게 나간 요청 본문에 원문과 검수 의견이 구분돼 있다
#      → 다시 만든 판 → 검수 "그대로 올림" → 승인 카드에 의견 → 사람 승인으로 완료.
#   2. strategy.build → 승인. mix.plan(퍼포먼스 작업자 → CMO 검수, 서로 다른 프로필): 다시 요청 → 다시 만든 판 →
#      두 번째 다시 요청은 엔진이 거절하고 의견과 함께 올라간다 → 승인.
#   3. tracking.build(판단 단계 없음): 검수 세션은 다시 요청 불가를 받고, 다시 요청을 내도 "다시 요청함"으로 기록되지 않는다.
#   4. 검수가 끝나지 못함: 응답 없는 검수 세션 → 화면이 평소 하는 읽기(작업 보드)만으로 한도 뒤 "의견 없음"으로 올라가고,
#      한도 뒤에 도착한 판정은 거절되어 검수 기록·실행·승인 카드가 그대로다.
#   5. 1인 모드 한 번: 작업자도 CMO 프로필, 같은 왕복.
#   6. 채팅 CMO 세션에는 검수 도구가 보이지 않고, 검수 세션에는 haven_next·haven_submit 이 보이지 않는다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

log="$HAVEN_HOME/e2e-review-llm.jsonl"
port_file="$HAVEN_HOME/e2e-review-llm.port"
plan_file="$HAVEN_HOME/e2e-review.plan"
project="e2e$(date +%s)"
fake_pid=""
events_pid=""
save_config "$HAVEN_HOME/config/settings.json"
cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    [ -z "$events_pid" ] || kill "$events_pid" 2>/dev/null || true
    restore_config
    rm -f "${port_file:?}" "${plan_file:?}"
}
trap cleanup EXIT

ask() { require_gateway; hermes -p "$1" chat -q "$2" --oneshot -Q; }
start_run() { api POST /runs "{\"project\": \"$project\", \"playbook\": \"$1\", \"args\": $2}" | pick run_id; }
newest_run() { api GET "/projects/$project/runs" | pick runs.0.id; }
approvals() { api GET "/inbox?project=$project" | python3 -c '
import json, sys
print(" ".join(item["ref"]["id"] for item in json.load(sys.stdin)["body"]["items"] if item["tag"] == "approval"))'; }
approve_all() { for approval in $(approvals); do api POST "/approvals/$approval/approve" | pick run.status; done; }
plan() { printf '%s\n' "$1" >"$plan_file"; }
# 실행의 검수 기록: reviews <실행> → [[round, status, verdict, outcome, refusal 있음, self_review, reviewer], …]
reviews() { api GET "/runs/$1" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
print(json.dumps([[r["round"], r["status"], r["verdict"], r["outcome"], bool(r["refusal"]), r["self_review"], r["reviewer"]]
                  for r in run["reviews"]], ensure_ascii=False))'; }
# 실행의 단계 이력에 그 상태들이 순서대로 있었는가(로그의 run.updated 원인)
causes() { api GET "/projects/$project/team-flow?run_id=$1&limit=100" | python3 -c '
import json, sys
print(" ".join(item["cause"] for item in reversed(json.load(sys.stdin)["body"]["items"]) if item["kind"] == "progress"))'; }

say "준비: Hermes, 플러그인, 프로필, 가짜 모델(검수 판정 순서 파일 포함)"
e2e_prepare
hermes haven setup --dispatch-interval 5 >/dev/null
rm -f "${log:?}" "${port_file:?}"
plan "pass"
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" --review-plan "$plan_file" &
fake_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port_file"
for profile in haven-cmo haven-performance; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$port_file")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
"$E2E_SCRIPTS/hermes-start.sh" | head -1
hermes haven doctor
HAVEN_E2E_TEAM_MODE=team set_team_mode
api POST /projects "{\"slug\": \"$project\", \"name\": \"e2e 검수\"}" | pick id

say "1. brief.create: 검수 다시 요청 → 다시 만든 판 → 검수 그대로 올림 → 승인 카드에 의견 → 승인"
plan "redo pass"
original="$project 프로젝트의 가을 신제품 브리프를 써 주세요. 할인 문구는 빼 주세요.
예산: 30000000원
기간: 2026-12-15~2027-01-15"
ask haven-cmo "$original" | head -1
brief_run="$(newest_run)"
worker_card="$(api GET "/runs/$brief_run" | pick kanban_task_id)"
wait_for 240 "브리프 승인 대기" run_is "$brief_run" waiting_human
[ "$(reviews "$brief_run")" = '[[1, "decided", "redo", "returned", false, true, "haven-cmo"], [2, "decided", "pass", "forwarded", false, true, "haven-cmo"]]' ] \
    || fail "브리프 검수 기록이 다르다: $(reviews "$brief_run")"
causes "$brief_run" | grep -q "review_opened review_returned .*review_opened review_forwarded gate_reached" \
    || fail "브리프 실행이 검수를 두 번 거치지 않았다: $(causes "$brief_run")"
[ "$(api GET "/runs/$brief_run" | pick kanban_task_id)" = "$worker_card" ] || fail "실행 카드가 검수 카드로 바뀌었다"
python3 - "$log" "$original" <<'PYTHON'
import json, sys
log, original = sys.argv[1:]
calls = [json.loads(line) for line in open(log, encoding="utf-8")]
redo = "핵심 메시지가 원문의 '할인 문구 금지'를 지키는지"
# 다시 요청 뒤 작업자에게 나간 judge 지시: 원문(request_origin)이 그대로 있고, 의견은 고정 지시 아래의 구분된 구획에 있다.
sent = [m for c in calls for m in c["request"]["messages"] if m.get("role") == "tool" and redo in str(m.get("content"))
        and '"type": "judge"' in str(m.get("content"))]
assert sent, "다시 요청의 의견이 작업자에게 나가지 않았다"
body = json.loads(sent[0]["content"])
assert body["request_origin"]["text"] == original, body["request_origin"]
head, _, tail = body["instruction"].partition("## CMO 검수 의견 (다시 요청)")
assert tail and redo not in head and "사용자 원문(request_origin)이 우선한다" in tail.splitlines()[1], body["instruction"][-400:]
assert body["feedback"]["review_comment"].startswith("핵심 메시지가") and body["schema"]
# 검수 세션에 보인 도구와 채팅 CMO 세션에 보인 도구
def tools(call):
    return {t["function"]["name"] for t in call["request"].get("tools") or []}
reviewers = [c for c in calls if "haven_review_read" in tools(c)]
assert reviewers and all({"haven_next", "haven_submit", "haven_start"}.isdisjoint(tools(c)) for c in reviewers)
assert not any({"haven_review_read", "haven_review_submit"} & tools(c) for c in calls if "haven_start" in tools(c))
assert not any({"haven_review_read", "haven_review_submit"} & tools(c) for c in calls if "haven_next" in tools(c))
print("작업자 요청 본문: 원문 그대로 + 고정 지시 아래 'CMO 검수 의견' 구획 · 검수 도구는 검수 세션에만")
PYTHON
approval="$(approvals)"
api GET "/approvals/$approval" | python3 -c '
import json, sys
card = json.load(sys.stdin)["body"]
review = card["review"]
assert review["recorded"] and review["current"]["verdict"] == "pass" and review["current"]["versions"] == [{"artifact_id": card["artifact_id"], "version": card["version"]}], review
assert review["redo"]["outcome"] == "returned" and review["redo_used"] == 1 and review["redo_left"] == 0, review
assert card["status"] == "pending" and card["artifact"]["status"] == "in_review", card["status"]
print("승인 카드 v%d: 검수 의견(그대로 올림) · 다시 요청 1회와 그 의견 · 카드는 사람 결정 대기(pending)" % card["version"])'
approve_all
run_is "$brief_run" succeeded || fail "브리프 실행이 끝나지 않았다: $(run_status "$brief_run")"

say "2. strategy.build → 승인, mix.plan: 퍼포먼스 작업자 → CMO 검수(다른 프로필), 두 번째 다시 요청은 거절"
plan "pass"
ask haven-cmo "HAVEN_START strategy.build $project {}" | head -1
strategy_run="$(newest_run)"
wait_for 240 "전략 승인 대기" run_is "$strategy_run" waiting_human
approve_all
plan "redo redo"
mix_run="$(start_run mix.plan '{}')"
wait_for 300 "미디어 플랜 승인 대기" run_is "$mix_run" waiting_human
check_run_owner "$mix_run" performance
[ "$(reviews "$mix_run")" = '[[1, "decided", "redo", "returned", false, false, "haven-cmo"], [2, "decided", "redo", "forwarded", true, false, "haven-cmo"]]' ] \
    || fail "미디어 플랜 검수 기록이 다르다: $(reviews "$mix_run")"
api GET "/approvals/$(approvals)" | python3 -c '
import json, sys
review = json.load(sys.stdin)["body"]["review"]
assert review["current"]["refusal"] and review["current"]["comment"] and review["redo_used"] == 1, review
print("두 번째 다시 요청: 거절(", review["current"]["refusal"], ") · 의견과 함께 승인 카드에")'
approve_all
run_is "$mix_run" succeeded || fail "미디어 플랜 실행이 끝나지 않았다"

say "3. tracking.build(판단 단계 없음): 다시 요청 불가를 알리고, 다시 요청을 내도 '다시 요청함'으로 남지 않는다"
plan "redo"
items='[{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"}, "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"}]'
tracking_run="$(start_run tracking.build "{\"items\": $items}")"
wait_for 240 "추적 표 승인 대기" run_is "$tracking_run" waiting_human
[ "$(reviews "$tracking_run")" = '[[1, "decided", "redo", "forwarded", true, false, "haven-cmo"]]' ] \
    || fail "추적 표 검수 기록이 다르다: $(reviews "$tracking_run")"
api GET "/runs/$tracking_run" | python3 -c '
import json, sys
review = json.load(sys.stdin)["body"]["review"]
assert review["redo"] is None and review["redo_used"] == 0, review
print("다시 요청 없음(redo=None) · 거절 사유:", review["current"]["refusal"])'
python3 - "$log" <<'PYTHON'
import json, sys
calls = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
read = [json.loads(m["content"]) for c in calls for m in c["request"]["messages"]
        if m.get("role") == "tool" and '"review_id"' in str(m.get("content")) and '"tracking.build"' in str(m.get("content"))
        and '"instruction"' in str(m.get("content"))]
assert read and read[0]["redo_left"] == 0 and "판단 단계가 없는" in read[0]["redo_unavailable"], read[:1]
print("검수 세션이 받은 자료: redo_left=0,", read[0]["redo_unavailable"])
PYTHON
approve_all

say "4. 검수가 끝나지 못함: 응답 없는 검수 세션 → 앱의 이벤트 연결만으로(REST 조회 없이) 한도(60초) 뒤 의견 없이 올라간다 → 늦은 판정은 거절"
python3 - "$HAVEN_HOME/config/settings.json" <<'PYTHON'
import json, sys, pathlib
path = pathlib.Path(sys.argv[1])
stored = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
stored["review_seconds"] = 60  # 설정 파일에만 있는 조정값. 하한이 60초라 검수를 끄는 값은 없다
path.write_text(json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PYTHON
state_log="$HAVEN_HOME/workspaces/$project/state_log.jsonl"
# 로그 파일만 본다(REST 를 부르면 그 읽기가 한도를 재 버린다): logged <action> <run> [<그 밖에 들어 있어야 할 글>]
logged() { grep "\"action\":\"$1\"" "$state_log" | grep "$2" | grep -q "${3:-}"; }
plan "hang"
lapse_items="${items//261215/261216}"  # 앞의 표와 다른 판이어야 사람에게 새로 올라간다(이미 승인된 판은 검수하지 않는다)
lapse_run="$(start_run tracking.build "{\"items\": $lapse_items}")"
wait_for 120 "검수 열림(로그)" logged review.opened "$lapse_run"
events="$HAVEN_HOME/e2e-review-events.jsonl"
node "$E2E_SCRIPTS/e2e-events.js" >"$events" 2>"$events.err" &  # 열린 앱처럼 이벤트 연결만 붙인다
events_pid=$!
wait_for 150 "이벤트 연결만으로 한도 뒤 의견 없음(timeout)" logged review.closed "$lapse_run" '"kind":"timeout"'
wait_for 10 "그 줄이 이벤트로 나감" grep -q '"review.closed"' "$events"
kill "$events_pid" 2>/dev/null || true
wait "$events_pid" 2>/dev/null || true
echo "REST 조회 없이 이벤트 연결만으로 한도 뒤 닫힘 · 이벤트 review.closed 수신"
lapsed="$(api GET "/runs/$lapse_run" | pick reviews)"
python3 -c '
import json, sys
(review,) = json.loads(sys.argv[1])
assert review["status"] == "lapsed" and review["verdict"] is None and review["comment"] is None, review
assert review["close_reason"]["kind"] == "timeout", review
print("의견 없음 · 까닭:", review["close_reason"]["message"])' "$lapsed"
run_is "$lapse_run" waiting_human || fail "한도 뒤 승인 대기가 아니다: $(run_status "$lapse_run")"
late_approval="$(approvals)"
plan "pass"   # 붙잡았던 검수 모델이 이제 그대로 올림을 낸다(한도 뒤 도착)
late_refused() { grep -q "이 검수는 이미 끝났다" "$log"; }
wait_for 120 "늦은 판정이 거절됨" late_refused
[ "$(api GET "/runs/$lapse_run" | pick reviews)" = "$lapsed" ] || fail "늦은 판정이 검수 기록을 바꿨다"
run_is "$lapse_run" waiting_human || fail "늦은 판정이 실행을 움직였다"
[ -n "$late_approval" ] && [ "$(approvals)" = "$late_approval" ] || fail "늦은 판정이 승인 카드를 바꿨다"
for approval in $late_approval; do  # 표 두 장: 카드마다 대기 그대로이고 의견 없음과 까닭이 붙어 있다
    api GET "/approvals/$approval" | python3 -c '
import json, sys
card = json.load(sys.stdin)["body"]
assert card["status"] == "pending" and card["review"]["current"]["status"] == "lapsed", card.get("review")' \
        || fail "늦은 판정이 승인 카드를 바꿨다"
done
echo "늦은 판정: 거절 · 검수 기록·실행·승인 카드 그대로"
approve_all

say "4b. 아무도 읽지 않는 사이 한도가 지난 뒤 도착한 판정(다시 요청)도 받지 않는다"
plan "hang"
silent_items="${items//261215/261217}"
silent_run="$(start_run tracking.build "{\"items\": $silent_items}")"
wait_for 120 "검수 열림(로그)" logged review.opened "$silent_run"
sleep 65  # REST·이벤트 연결 없이 한도를 넘긴다
logged review.closed "$silent_run" && fail "읽는 쪽이 없는데 검수가 닫혔다(시험 조건이 아니다)"
plan "redo"
wait_for 120 "늦은 판정이 판정 시각에 거절됨" logged review.closed "$silent_run" '"kind":"timeout"'
logged review.decided "$silent_run" && fail "한도 뒤 도착한 판정이 기록됐다"
run_is "$silent_run" waiting_human || fail "늦은 판정 뒤 승인 대기가 아니다: $(run_status "$silent_run")"
[ "$(api GET "/runs/$silent_run" | pick review.redo_used)" = 0 ] || fail "늦은 다시 요청이 횟수를 썼다"

approve_all
python3 - "$HAVEN_HOME/config/settings.json" <<'PYTHON'
import json, sys, pathlib
path = pathlib.Path(sys.argv[1])
stored = json.loads(path.read_text(encoding="utf-8"))
del stored["review_seconds"]
path.write_text(json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PYTHON

say "5. 1인 모드: 작업자도 CMO 프로필 — 다시 요청 → 다시 만든 판 → 그대로 올림 → 승인"
HAVEN_E2E_TEAM_MODE=solo set_team_mode
plan "redo pass"
solo_run="$(start_run mix.plan '{}')"
wait_for 300 "1인 모드 미디어 플랜 승인 대기" run_is "$solo_run" waiting_human
HAVEN_E2E_TEAM_MODE=solo check_run_owner "$solo_run" performance
[ "$(reviews "$solo_run")" = '[[1, "decided", "redo", "returned", false, true, "haven-cmo"], [2, "decided", "pass", "forwarded", false, true, "haven-cmo"]]' ] \
    || fail "1인 모드 검수 기록이 다르다: $(reviews "$solo_run")"
approve_all
run_is "$solo_run" succeeded || fail "1인 모드 실행이 끝나지 않았다"
HAVEN_E2E_TEAM_MODE=team set_team_mode

say "검수 카드와 실행 카드: 검수 카드는 CMO 프로필에 걸리고 Haven이 닫는다"
for run in "$brief_run" "$mix_run" "$solo_run"; do
    for task in $(api GET "/runs/$run" | python3 -c '
import json, sys
print(" ".join(r["task_id"] for r in json.load(sys.stdin)["body"]["reviews"] if r["task_id"]))'); do
        hermes kanban show "$task" --json | python3 -c '
import json, sys
body = json.load(sys.stdin)
task = body["task"]
assert task["assignee"] == "haven-cmo" and task["status"] == "done", task
assert "protocol_violation" not in [event["kind"] for event in body["events"]]
print("검수 카드", task["id"], "담당 haven-cmo · done")'
    done
done
echo "e2e-review: 통과"
