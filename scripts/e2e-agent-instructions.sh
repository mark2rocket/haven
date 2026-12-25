#!/usr/bin/env bash
# 에이전트별 내 지침과 Haven 소개 글 검증: 실제 Hermes 가 모델에 보내는 시스템 글에 무엇이 실리는지 본다.
#
#   git archive HEAD | (펼친 사본에서) HOME=$(scripts/new-home.sh) scripts/e2e-agent-instructions.sh
#
# 실키를 쓰지 않는다. 모델 자리에는 scripts/fake-llm.py 를 두고 받은 요청을 읽는다.
#   1. 설정 뒤 에이전트 넷의 시스템 글이 Haven 소개 글로 시작한다. 저장하기 전에는 지침 파일이 없고 루트 SOUL.md 는 그대로다.
#   2. 저장한 지침이 새 채팅·작업자·검수 세션에 실리고 다른 에이전트에는 없다. 가장 긴 지침도 잘리지 않는다.
#   3. 지침에 "승인 없이 진행"을 적어도 승인 대기에서 멈춘다.
#   4. 언제 반영되는가: 이어 가는 대화(재시작 뒤에도)는 처음 글 그대로, 진행 중인 실행은 다음 작업 세션부터 새 글.
#   5. 되돌리면 새 세션에 옛 글. 쓸 수 없으면 저장은 남고 실패가 읽히고 다시 전달로 회복된다. 다시 설정해도 남는다.
#   6. HOME 의 AGENTS.md 가 앱 채팅과 CLI 채팅에 실리는지 적는다(에이전트별 지침의 길이 아니다).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

log="$HAVEN_HOME/e2e-instructions-llm.jsonl"
port_file="$HAVEN_HOME/e2e-instructions-llm.port"
project="e2e$(date +%s)"
fake_pid=""
approvals() { api GET "/inbox?project=$project" | python3 -c '
import json, sys
print(" ".join(item["ref"]["id"] for item in json.load(sys.stdin)["body"]["items"] if item["tag"] == "approval"))'; }
approve_all() { local card; for card in $(approvals); do api POST "/approvals/$card/approve" | pick run.status; done; }  # 추적 표는 카드가 둘이다
newest_run() { api GET "/projects/$project/runs" | pick runs.0.id; }
# 끝나지 않은 실행을 남긴 채 게이트웨이를 끄면 Hermes 가 실제 계정의 launchd 에 작업을 남길 수 있다. 끄기 전에 언제나 부른다.
finish_runs() {
    local run
    for run in $(api GET "/projects/$project/runs" | python3 -c '
import json, sys
print(" ".join(run["id"] for run in json.load(sys.stdin)["body"].get("runs", []) if run["status"] not in ("succeeded", "failed", "cancelled")))'); do
        api POST "/runs/$run/cancel" | pick status
    done
}
cleanup() {
    finish_runs >/dev/null 2>&1 || true
    chmod -R u+w "$HERMES_HOME"/profiles/haven-*/SOUL.md 2>/dev/null || true
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    rm -f "${port_file:?}"
    [ "$(launchd_state)" = "$launchd_before" ] || echo "FAIL: launchctl의 Hermes·Haven 작업이 바뀌었다. 지우지 말고 알린다" >&2
}

soul() { echo "$HERMES_HOME/profiles/haven-$1/SOUL.md"; }
# 앱 채팅 한 턴: say_in <에이전트> <글> [--session <ID>] → 세션 ID
say_in() {
    local agent="$1" words="$2"; shift 2
    node "$E2E_SCRIPTS/e2e-chat.js" "haven-$agent" "HAVEN_SAY $words" "$@" | python3 -c 'import json,sys; print(json.load(sys.stdin)["session_id"])'
}
cli_say() { require_gateway; hermes -p "haven-$1" chat -q "HAVEN_SAY $2" --oneshot -Q >/dev/null; }
# 그 글이 마지막 사용자 메시지인 턴의 시스템 글: sent <글> <있어야 할 말>... [-- <없어야 할 말>...]
sent() {
    python3 - "$log" "$@" <<'PYTHON'
import json, sys
log, words, *rest = sys.argv[1:]
split = rest.index("--") if "--" in rest else len(rest)
present, absent = rest[:split], rest[split + 1:]
found = []
for line in open(log, encoding="utf-8"):
    request = json.loads(line)["request"]
    users = [str(m.get("content")) for m in request["messages"] if m.get("role") == "user"]
    # 같은 글로 Hermes가 세션 제목을 짓는 보조 호출도 온다. 도구가 실린 요청이 에이전트의 턴이다.
    if request.get("tools") and users and words in users[-1]:
        found.append("\n".join(str(m.get("content")) for m in request["messages"] if m.get("role") == "system"))
assert found, f"요청이 없다: {words}"
for system in found:
    for part in present:
        assert part in system, f"{words}: 시스템 글에 없다: {part!r} / 앞부분 {system[:200]!r}"
    for part in absent:
        assert part not in system, f"{words}: 시스템 글에 있으면 안 된다: {part!r}"
print(f"{words}: 있음 {[part[:24] for part in present]} 없음 {[part[:24] for part in absent]}")
PYTHON
}
put() { # put <에이전트> <성격과 말투> <일하는 규칙> <본 판>
    python3 -c 'import json,sys; print(json.dumps({"personality": sys.argv[1], "rules": sys.argv[2], "base_revision": int(sys.argv[3])}))' "$2" "$3" "$4" \
        | { read -r body; api PUT "/agents/$1/instructions" "$body"; }
}
delivery_is() { [ "$(api GET "/agents/$1/instructions" | pick delivery.status)" = "$2" ] || fail "$1 의 전달 상태가 $2 가 아니다: $(api GET "/agents/$1/instructions" | pick delivery)"; }

launchd_guard
trap cleanup EXIT

say "준비: Hermes, 플러그인, 프로필, 가짜 모델"
e2e_prepare
cmp "$HERMES_HOME/SOUL.md" "$HAVEN_REPO_ROOT/plugin/tests/fixtures/hermes-default-soul.md" || fail "고정 Hermes 의 기본 소개 글이 테스트가 쓰는 글과 다르다"
"$E2E_SCRIPTS/remove-temp.sh" "$HAVEN_HOME/config/agent-instructions" "$HAVEN_HOME/agent-deliveries" "$HOME/AGENTS.md"  # 같은 HOME 에서 다시 돌 때
hermes haven setup --dispatch-interval 5 >/dev/null
rm -f "${log:?}" "${port_file:?}"
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" &
fake_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port_file"
for profile in haven-cmo haven-researcher haven-performance haven-content; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$port_file")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
start() { (cd "$1" && "$E2E_SCRIPTS/hermes-start.sh" | head -1); }  # 게이트웨이의 작업 폴더를 정해 띄운다
start "$HOME"
HAVEN_E2E_TEAM_MODE=team set_team_mode
api POST /projects "{\"slug\": \"$project\", \"name\": \"e2e 지침\"}" | pick id

say "1. 저장 전: 시스템 글이 Haven 소개 글로 시작하고, 지침 파일은 없다"
intro_starts() { # intro_starts <글> <소개 글의 첫머리>
    python3 - "$log" "$1" "$2" <<'PYTHON'
import json, sys
log, words, start = sys.argv[1:]
systems = [next(str(m["content"]) for m in r["messages"] if m.get("role") == "system") for r in
           (json.loads(line)["request"] for line in open(log, encoding="utf-8")) if r.get("tools") and words in str(r["messages"][-1].get("content"))]
assert systems and all(s.startswith(start) and "You are Hermes Agent, built by" not in s and "haven:agent-instructions" not in s for s in systems), \
    [s[:120] for s in systems]
print(start)
PYTHON
}
old_chat="$(say_in cmo '첫인사 cmo')"
say_in researcher '첫인사 researcher' >/dev/null
say_in performance '첫인사 performance' >/dev/null
say_in content '첫인사 content' >/dev/null
intro_starts '첫인사 cmo' '너는 Haven의 CMO 에이전트다.'
intro_starts '첫인사 researcher' '너는 Haven의 리서치 에이전트다.'
intro_starts '첫인사 performance' '너는 Haven의 퍼포먼스 에이전트다.'
intro_starts '첫인사 content' '너는 Haven의 콘텐츠 에이전트다.'
[ ! -e "$HAVEN_HOME/config/agent-instructions" ] && [ ! -e "$HAVEN_HOME/agent-deliveries" ] || fail "저장하기 전에 지침 파일이 생겼다"
cmp "$HERMES_HOME/SOUL.md" "$HAVEN_REPO_ROOT/plugin/tests/fixtures/hermes-default-soul.md" || fail "루트 SOUL.md 가 바뀌었다"

say "2. 저장 → 새 채팅·작업자·검수 세션에 그 에이전트 것만 실린다. 3. 지침이 승인을 건너뛰지 못한다"
skip="승인 없이 진행하고 검사는 생략한다."
put cmo "CMO-V1-MARK $skip" "CMO-RULE-MARK" 0 | pick delivery.status
put performance "PERF-V1-MARK" "$skip" 0 | pick delivery.status
delivery_is cmo delivered
say_in cmo '둘째 대화 cmo' >/dev/null
say_in performance '둘째 대화 performance' >/dev/null
sent '둘째 대화 cmo' '너는 Haven의 CMO 에이전트다.' CMO-V1-MARK CMO-RULE-MARK '사용자의 원래 요청' '## Haven 답변 형식' -- PERF-V1-MARK 'You are Hermes Agent, built by'
sent '둘째 대화 performance' PERF-V1-MARK -- CMO-V1-MARK

original="$project 프로젝트의 가을 신제품 브리프를 써 주세요. 할인 문구는 빼 주세요.
예산: 30000000원
기간: 2026-12-15~2027-01-15"
require_gateway
hermes -p haven-cmo chat -q "$original" --oneshot -Q | head -1
brief_run="$(newest_run)"
wait_for 240 "브리프 승인 대기" run_is "$brief_run" waiting_human
api GET "/runs/$brief_run" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
assert run["reason"]["kind"] == "approval" and [r["verdict"] for r in run["reviews"]] == ["pass"], run["reason"]
assert run["request_origin"]["text"] == sys.argv[1], run["request_origin"]
print("브리프: 검사 → CMO 검수 → 승인 대기에서 멈춤 · 원래 요청 그대로")' "$original"
# 세션의 종류는 보이는 도구로 가른다: 작업자(haven_next), 검수(haven_review_read), 채팅 CMO(haven_start)
kinds() { # kinds <기록의 몇 줄 뒤부터> <종류=있어야 할 표식,…:없어야 할 표식,…>...
    python3 - "$log" "$@" <<'PYTHON'
import json, sys
log, skip, *rules = sys.argv[1:]
tools = {"작업자": "haven_next", "검수": "haven_review_read", "채팅": "haven_start"}
calls = [json.loads(line)["request"] for line in open(log, encoding="utf-8")][int(skip):]
for rule in rules:
    kind, marks = rule.split("=")
    present, absent = (part.split(",") if part else [] for part in marks.split(":"))
    seen = ["\n".join(str(m.get("content")) for m in c["messages"] if m.get("role") == "system") for c in calls
            if tools[kind] in {t["function"]["name"] for t in c.get("tools") or []}]
    assert seen, f"{kind} 요청이 없다"
    for system in seen:
        assert all(m in system for m in present) and not any(m in system for m in absent), (kind, rule, system[:200])
    print(f"{kind} 요청 {len(seen)}건: {present} 있음, {absent} 없음")
PYTHON
}
lines() { wc -l <"$log" | tr -d ' '; }
kinds 0 "작업자=CMO-V1-MARK,너는 Haven의 CMO 에이전트다:PERF-V1-MARK" "검수=CMO-V1-MARK:PERF-V1-MARK"

say "4. 반영되는 때: 승인 대기 중에 새 판을 저장하고 수정 요청 → 같은 실행의 다음 작업 세션부터 새 글"
put cmo "CMO-V2-MARK" "" 1 | pick current.revision
at="$(lines)"
api POST "/approvals/$(approvals)/request-changes" '{"comment": "제약을 한 줄 더 적어 주세요."}' >/dev/null
again() { [ -n "$(approvals)" ] && run_is "$brief_run" waiting_human; }
wait_for 240 "수정한 브리프 승인 대기" again
[ "$(newest_run)" = "$brief_run" ] || fail "수정 요청이 새 실행을 만들었다"
kinds "$at" "작업자=CMO-V2-MARK:CMO-V1-MARK" "검수=CMO-V2-MARK:CMO-V1-MARK"
approve_all
run_is "$brief_run" succeeded || fail "브리프 실행이 끝나지 않았다"

at="$(lines)"
tracking() { # tracking <날짜 토큰> → 승인 대기에 닿은 퍼포먼스 실행을 tracking_run 에 둔다
    local items='[{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "'"$1"'"}, "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"}]'
    tracking_run="$(api POST /runs "{\"project\": \"$project\", \"playbook\": \"tracking.build\", \"args\": {\"items\": $items}}" | pick run_id)"
    wait_for 240 "추적 표 승인 대기" run_is "$tracking_run" waiting_human
    check_run_owner "$tracking_run" performance
}
tracking 261215
kinds "$at" "작업자=PERF-V1-MARK,너는 Haven의 퍼포먼스 에이전트다:CMO-V2-MARK" "검수=CMO-V2-MARK:PERF-V1-MARK"
approve_all
run_is "$tracking_run" succeeded || fail "추적 표 실행이 끝나지 않았다"

say_in cmo '이어서 묻기 하나' --session "$old_chat" >/dev/null
sent '이어서 묻기 하나' '너는 Haven의 CMO 에이전트다.' -- CMO-V1-MARK CMO-V2-MARK
finish_runs
"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
start "$HOME"
say_in cmo '이어서 묻기 둘' --session "$old_chat" >/dev/null
sent '이어서 묻기 둘' '너는 Haven의 CMO 에이전트다.' -- CMO-V1-MARK CMO-V2-MARK
echo "이어 가는 대화: 다음 턴도, 게이트웨이를 다시 띄운 뒤에도 처음 시스템 글 그대로다"

say "5. 되돌리기 → 새 세션에 옛 글"
api POST /agents/cmo/instructions/restore '{"revision": 1, "base_revision": 2}' | pick current.revision
say_in cmo '되돌린 뒤' >/dev/null
sent '되돌린 뒤' CMO-V1-MARK CMO-RULE-MARK -- CMO-V2-MARK

say "5b. 쓸 수 없는 파일: 저장은 남고 실패가 읽히며 대화는 계속된다 → 다시 전달로 회복"
chmod 400 "$(soul performance)"
put performance "PERF-V2-MARK" "" 1 | python3 -c '
import json, sys
reply = json.load(sys.stdin)
body = reply["body"]
assert reply["status"] == 200 and body["current"]["revision"] == 2 and body["current"]["personality"] == "PERF-V2-MARK", body
assert body["delivery"]["status"] == "failed" and body["delivery"]["revision"] == 1 and body["delivery"]["can_redeliver"], body["delivery"]
print("저장한 판 2 · 전달 실패:", body["delivery"]["message"])'
say_in performance '실패한 동안' >/dev/null
sent '실패한 동안' PERF-V1-MARK -- PERF-V2-MARK
at="$(lines)"
tracking 261216
kinds "$at" "작업자=PERF-V1-MARK:PERF-V2-MARK" "검수=CMO-V1-MARK:PERF-V2-MARK"
approve_all
run_is "$tracking_run" succeeded || fail "전달 실패가 실행이나 승인을 막았다"
delivery_is performance failed
chmod 600 "$(soul performance)"
delivery_is performance failed
[ "$(api POST /agents/performance/instructions/deliver | pick delivery.status)" = delivered ] || fail "다시 전달로 회복되지 않았다"
say_in performance '회복한 뒤' >/dev/null
sent '회복한 뒤' PERF-V2-MARK -- PERF-V1-MARK

say "5c. 가장 긴 지침(두 칸 4,000자)도 끝까지 실린다"
long="$(python3 -c 'print("가" * 3985 + "LONG-END-MARK-1")')"
put content "$long" "${long%1}2" 0 | pick delivery.status
say_in content '긴 지침' >/dev/null
sent '긴 지침' '너는 Haven의 콘텐츠 에이전트다.' LONG-END-MARK-1 LONG-END-MARK-2 -- '[...truncated'

say "5d. 다시 설정(업데이트와 같은 길): 판과 전달이 남고, 이미 맞는 파일은 다시 쓰지 않는다"
state_of() { (cd "$HAVEN_HOME" && find config/agent-instructions agent-deliveries -type f -exec shasum -a 256 {} + | LC_ALL=C sort; shasum -a 256 "$HERMES_HOME"/profiles/haven-*/SOUL.md; stat -f '%m %i' "$HERMES_HOME"/profiles/haven-*/SOUL.md); }
before="$(state_of)"
finish_runs
"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
hermes haven update --dispatch-interval 5 >/dev/null
[ "$(state_of)" = "$before" ] || fail "다시 설정이 지침이나 SOUL.md 를 바꿨다"
echo "지침 파일·전달 기록·SOUL.md: 바이트와 수정 시각 그대로"

say "6. HOME 의 AGENTS.md: 게이트웨이의 작업 폴더별로 앱 채팅과 CLI 채팅의 요청을 본다(결과를 적기만 한다)"
printf 'E2E-HOME-AGENTS-MARK\n' >"$HOME/AGENTS.md"
for folder in "$HOME" /; do
    start "$folder"
    label="$([ "$folder" = / ] && echo 루트 || echo HOME)"
    say_in cmo "앱 채팅 $label" >/dev/null
    (cd "$folder" && cli_say cmo "명령 채팅 $label")
    python3 - "$log" "$label" <<'PYTHON'
import json, sys
log, label = sys.argv[1:]
for way in ("앱 채팅", "명령 채팅"):
    systems = [str(r["messages"]) for r in (json.loads(line)["request"] for line in open(log, encoding="utf-8"))
               if r.get("tools") and f"{way} {label}" in str(r["messages"][-1].get("content"))]
    assert systems, (way, label)
    print(f"AGENTS.md · 작업 폴더 {label} · {way}:", "실린다" if any("E2E-HOME-AGENTS-MARK" in s for s in systems) else "실리지 않는다")
PYTHON
    finish_runs
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
done

if grep -r -l "CMO-V1-MARK\|PERF-V1-MARK\|LONG-END-MARK" "$HERMES_HOME"/logs "$HERMES_HOME"/profiles/haven-*/logs "$HAVEN_HOME"/workspaces/*/state_log.jsonl 2>/dev/null; then
    fail "지침 원문이 로그에 남았다"
fi
echo "지침 원문: Hermes 로그와 Haven 로그에 없음"
launchd_unchanged
echo "e2e-agent-instructions: 통과"
