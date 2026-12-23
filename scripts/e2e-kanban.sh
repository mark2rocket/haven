#!/usr/bin/env bash
# 실행 결합(PRD §3.2, 부록 C.1·C.4) 검증: Hermes 칸반 작업자가 Haven 실행기를 싣고 달리는지 실제 Hermes에서 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-kanban.sh
#
# 실키 없이 돈다. 모델 자리에는 고정 응답을 주는 scripts/fake-llm.py 를 둔다. 확인하는 것:
#   1. brief.create: CMO가 haven_start(CLI 채팅) → CMO 작업자가 judge 초안 → 게이트에서 카드 blocked
#      → 수정 요청 → judge 로 돌아가 새 버전 → 같은 카드의 두 번째 게이트(triage) → 승인 → 완료(카드는 Haven이 닫는다)
#   2. tracking.build: 앱 채팅 경로(/api/ws)로 CMO에게 → 퍼포먼스 작업자가 코드 단계를 돌려 게이트 → 승인 두 장 → 완료.
#      채팅 세션이 프로젝트와 실행에 이어진다(ThreadLink).
#   3. `hermes haven run`(인자만, origin=routine)은 카드도 모델 호출도 없이 게이트에서 멈추고 출처가 routine 인 승인 카드를 만든다(AC 14).
#   4. 답변 형식 섹션이 Haven 프로필의 시스템 프롬프트에 사용자 설정과 함께 들어가고, 없는 증거를 가리킨 칩이 로그에 남는다.
#   5. 작업자가 kanban_complete 를 직접 부르면 거부되고 실행은 그대로 진행된다.
#   6. 모델이 금지 도구를 불러도 실행되지 않는다(앱 채팅 세션에 Hermes가 넣는 데스크톱 도구 포함).
#   7. 작업자가 종료 도구 없이 끝나기를 반복하면 Hermes가 카드를 포기하고(사유 없는 blocked) 실행은 interrupted 가 된다. 재개하면 잇는다.
#   8. 이벤트 스트림(/events)이 실제 게이트웨이에서 로그의 줄을 내보낸다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

# 이미 실행 중인 운영자의 앱은 그대로 있어야 한다. 새 작업·변경·기존 게이트웨이는 허용하지 않는다.
launchd_state() {
    if command -v launchctl >/dev/null; then
        launchctl list | awk 'tolower($0) ~ /hermes|haven/'
    fi
}
launchd_before="$(launchd_state)"
if printf '%s\n' "$launchd_before" | grep -Ev '^[[:space:]]*$|[[:space:]]application[.]com[.]haven[.]desktop[.][0-9]+[.][0-9]+$' >/dev/null; then
    fail "기존 Hermes 또는 Haven 작업을 확인한다"
fi

log="$HAVEN_HOME/e2e-fake-llm.jsonl"
port_file="$HAVEN_HOME/e2e-fake-llm.port"
idle_flag="$HAVEN_HOME/e2e-idle.flag"
skip_flag="$HAVEN_HOME/e2e-skip.flag"
project="e2e$(date +%s)"
link_project="${project}link"
events="$HAVEN_HOME/e2e-events.jsonl"
fake_pid=""
events_pid=""
cleanup() {
    [ -z "$events_pid" ] || kill "$events_pid" 2>/dev/null || true
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    rm -f "${port_file:?}" "${idle_flag:?}" "${skip_flag:?}"
}
trap cleanup EXIT

newest_run() { api GET "/projects/$project/runs" | pick runs.0.id; }
run_card() { api GET "/runs/$1" | pick kanban_task_id; }
approvals() { api GET "/inbox?project=$project" | python3 -c '
import json, sys
print(" ".join(item["ref"]["id"] for item in json.load(sys.stdin)["body"]["items"] if item["tag"] == "approval"))'; }
card_events() { hermes kanban show "$1" --json | python3 -c '
import json, sys
print(" ".join(event["kind"] for event in json.load(sys.stdin)["events"]))'; }
gave_up() { card_events "$1" | grep -qw gave_up; }

say "준비: Hermes, 플러그인, 프로필 4개, 가짜 모델"
e2e_prepare
hermes haven setup --dispatch-interval 5 >/dev/null
rm -f "${log:?}" "${port_file:?}" "${idle_flag:?}" "${skip_flag:?}"
E2E_LINK_PROJECT="$link_project" python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" --idle-flag "$idle_flag" --skip-flag "$skip_flag" &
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
node "$E2E_SCRIPTS/e2e-events.js" >"$events" 2>"$events.err" &
events_pid=$!
wait_for 10 "이벤트 스트림 연결" grep -q "붙었다" "$events.err"
api POST /projects "{\"slug\": \"$project\", \"name\": \"e2e 가을 캠페인\"}" | pick id

say "1. brief.create: CMO가 실행을 시작한다 (CLI 채팅 → haven_start)"
require_gateway
original="$project 프로젝트의 가을 신제품 브리프를 써 주세요. 할인 문구는 빼 주세요.
예산: 30000000원
기간: 2026-12-15~2027-01-15"
hermes -p haven-cmo chat -q "$original" --oneshot -Q | head -1
brief_run="$(newest_run)"
card="$(run_card "$brief_run")"
echo "실행 $brief_run · 카드 $card"

say "첫 게이트: 카드 blocked, 실행 waiting_human, 인박스에 승인 카드"
wait_for 90 "실행 waiting_human" run_is "$brief_run" waiting_human
wait_for 30 "카드 blocked" card_is "$card" blocked
first_approval="$(approvals)"
api GET "/approvals/$first_approval" | python3 -c '
import json, sys
card = json.load(sys.stdin)["body"]
assert (card["status"], card["origin"], card["artifact"]["type"], card["artifact"]["status"]) == ("pending", "user", "brief", "in_review"), card
print("승인 카드", card["id"], "· brief v%d · in_review · origin=user" % card["version"])'

say "수정 요청 → judge 로 돌아가 새 버전 → 같은 카드의 두 번째 게이트(Hermes는 triage 로 보낸다)"
api POST "/approvals/$first_approval/request-changes" '{"comment": "경쟁사 언급 금지"}' | pick run.status
second_gate() { [ "$(run_status "$brief_run")" = waiting_human ] && [ -n "$(approvals)" ] && [ "$(approvals)" != "$first_approval" ]; }
wait_for 90 "두 번째 게이트" second_gate
wait_for 30 "카드 triage" card_is "$card" triage
second_approval="$(approvals)"
api GET "/approvals/$second_approval" | python3 -c '
import json, sys
card = json.load(sys.stdin)["body"]
assert (card["status"], card["version"]) == ("pending", 2), card
print("새 승인 카드", card["id"], "· brief v2")'

say "승인 → 완료. 마지막 단계가 게이트라 작업자를 다시 띄우지 않고 Haven이 카드를 닫는다"
api POST "/approvals/$second_approval/approve" | pick run.status
run_is "$brief_run" succeeded || fail "브리프 실행이 succeeded 가 아니다: $(run_status "$brief_run")"
wait_for 15 "카드 done" card_is "$card" done
api GET "/projects/$project/artifacts" | python3 -c '
import json, sys
(brief,) = json.load(sys.stdin)["body"]["artifacts"]
assert (brief["type"], brief["effective_version"], [v["status"] for v in brief["versions"]]) == ("brief", 2, ["superseded", "approved"]), brief
print("브리프", brief["artifact_id"], "· v1 superseded · v2 approved(유효)")'

say "2. tracking.build: 앱 채팅 경로(/api/ws)로 CMO에게 → 퍼포먼스가 맡는다"
items='[{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"}, "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"}, {"level": "campaign", "tokens": {"brand": "acme", "channel": "google", "objective": "traffic", "date": "261215"}, "landing_url": "https://acme.example/fall?ref=search", "utm_source": "google", "utm_medium": "cpc"}]'
chat="$(node "$E2E_SCRIPTS/e2e-chat.js" haven-cmo "HAVEN_START tracking.build $project {\"items\": $items}" --link "$project")"
session="$(printf '%s' "$chat" | python3 -c 'import json,sys; print(json.load(sys.stdin)["session_id"])')"
tracking_run="$(newest_run)"
[ "$tracking_run" != "$brief_run" ] || fail "앱 채팅 턴이 실행을 만들지 않았다: $chat"
tracking_card="$(run_card "$tracking_run")"
echo "세션 $session · 실행 $tracking_run · 카드 $tracking_card"
wait_for 90 "실행 waiting_human" run_is "$tracking_run" waiting_human
wait_for 30 "카드 blocked" card_is "$tracking_card" blocked
hermes kanban show "$tracking_card" --json | python3 -c '
import json, sys
task = json.load(sys.stdin)["task"]
assert task["assignee"] == "haven-performance", task["assignee"]
print("카드 담당:", task["assignee"])'
api GET "/projects/$project/threads" | python3 -c '
import json, sys
session, run = sys.argv[1:]
links = json.load(sys.stdin)["body"]["threads"]
mine = [link for link in links if link["session_id"] == session]
assert any(link["run_id"] == run and link["agent"] == "haven-cmo" for link in mine), links
print("앱 채팅 세션이 프로젝트와 실행에 이어졌다: agent=haven-cmo (도구가 받은 session_id 와 프로필이 맞다)")' "$session" "$tracking_run"

say "승인 두 장(네이밍 표, UTM 표) → 완료"
for approval in $(approvals); do
    api POST "/approvals/$approval/approve" | pick run.status
done
run_is "$tracking_run" succeeded || fail "추적 표 실행이 succeeded 가 아니다: $(run_status "$tracking_run")"
wait_for 15 "카드 done" card_is "$tracking_card" done
api GET "/projects/$project/artifacts" | python3 -c '
import json, sys
found = {item["type"]: item for item in json.load(sys.stdin)["body"]["artifacts"]}
assert set(found) == {"brief", "naming_table", "utm_table"}, sorted(found)
assert all(found[name]["versions"][-1]["status"] == "approved" for name in ("naming_table", "utm_table"))
print("네이밍 표·UTM 표 승인됨")'

say "팀 흐름: 직접 대화 원문, 작업자 첫 응답, 제출과 승인"
api GET "/projects/$project/team-flow" | pick "" >"$HAVEN_HOME/team-flow.json"
python3 - "$HAVEN_HOME/team-flow.json" "$brief_run" "$tracking_run" "$original" "$session" "$log" <<'PYTHON'
import json, sys
path, brief, tracking, original, session, log = sys.argv[1:]
page = json.load(open(path, encoding="utf-8"))
items = page["items"]
assert page["next_cursor"] is None
assert {i["kind"] for i in items} == {"delegation", "reply", "progress", "review", "result", "inbox"}  # review: CMO 검수(6단계)
assert all(i["ts"] and i["artifacts"] and i.get("cause") != "step_changed" for i in items)
for run, owner in [(brief, "cmo"), (tracking, "performance")]:
    rows = [i for i in items if i["run_id"] == run]
    start = rows[-1]
    assert start["kind"] == "delegation" and start["to"] == owner
    assert start["origin"]["session_id"] == start["session_id"] and start["origin"]["ts"]
    if run == brief:
        assert start["origin"]["text"] == original and start["request"] != original
    else:
        assert start["session_id"] == session and start["origin"]["text"].startswith("HAVEN_START tracking.build")
    replies = [i for i in rows if i["kind"] == "reply"]
    assert len(replies) == (2 if run == brief else 1)
    assert any(i["kind"] == "result" and i["status"] == "approved" for i in rows)
    assert rows[0]["status"] == "succeeded"
calls = [json.loads(line) for line in open(log, encoding="utf-8")]
for reply in [i for i in items if i["kind"] == "reply"]:
    assert any(c["decision"].get("text") == reply["text"] and
               reply["run_id"] in str(c["request"]["messages"][-1]) for c in calls)
assert any(original in str(m.get("content")) and "사용자 원문(바꾸지 말 것)" in str(m.get("content"))
           for c in calls for m in c["request"]["messages"])
print("팀 흐름 여섯 종류(CMO 검수 포함), 작업자에게 전달된 원문과 실제 첫 응답 확인")
PYTHON

say "직접 연결 밖의 위임은 거절하고, 같은 프로젝트에서는 링크의 포트와 조사까지 지킨다"
api POST /projects "{\"slug\":\"$link_project\",\"name\":\"링크 보존\"}" | pick id
message="별개위임, 안내 링크(https://example.org:8443)를 넣어 주세요."
node "$E2E_SCRIPTS/e2e-chat.js" haven-cmo "$message" --link "$project" | python3 -c '
import json, sys
result = json.load(sys.stdin)
assert "직접 연결" in result["text"], result'
[ "$(api GET "/projects/$link_project/runs" | pick runs)" = "[]" ] || fail "다른 프로젝트에 실행이 생겼다"
[ "$(api GET "/projects/$link_project/team-flow" | pick items)" = "[]" ] || fail "다른 프로젝트에 원문이 넘어갔다"
node "$E2E_SCRIPTS/e2e-chat.js" haven-cmo "$message" --link "$link_project" >/dev/null
link_run="$(api GET "/projects/$link_project/runs" | pick runs.0.id)"
wait_for 90 "링크 요청 승인 대기" run_is "$link_run" waiting_human
[ "$(api GET "/runs/$link_run" | pick request_origin.text)" = "$message" ] || fail "실행 원문이 달라졌다"
hermes kanban show "$(run_card "$link_run")" --json | python3 -c '
import json, sys
assert sys.argv[1] in json.load(sys.stdin)["task"]["body"]' "$message"
api GET "/projects/$link_project/team-flow" | python3 -c '
import json, sys
message, log = sys.argv[1:]
start = json.load(sys.stdin)["body"]["items"][-1]
assert start["origin"]["text"] == message and not start["origin"]["truncated"]
requests = (json.loads(line)["request"] for line in open(log, encoding="utf-8"))
first = next(r["messages"][-1] for r in requests if r["messages"][-1]["role"] == "user"
             and start["run_id"] in str(r["messages"][-1]))
assert message in str(first["content"]) and "사용자 원문(바꾸지 말 것)" in str(first["content"])' "$message" "$log"
api POST "/approvals/$(api GET "/runs/$link_run" | pick reason.approval_ids.0)/approve" | pick run.status

say "3. hermes haven run: 인자만으로(origin=routine) 게이트까지. 카드도 모델 호출도 없다 (AC 14)"
calls_before="$(wc -l <"$log")"
routine_items='[{"level": "campaign", "tokens": {"brand": "acme", "channel": "naver", "objective": "conv", "date": "270105"}, "landing_url": "https://acme.example/sale", "utm_source": "naver", "utm_medium": "cpc"}]'
routine="$(hermes haven run tracking.build --project "$project" --args "{\"items\": $routine_items}")"
routine_run="$(printf '%s' "$routine" | python3 -c '
import json, sys
reply = json.loads(sys.stdin.read().strip().splitlines()[-1])
assert (reply["status"], reply["step"], reply["kanban_task_id"], reply["reason"]["kind"]) == ("waiting_human", "approve", None, "approval"), reply
print(reply["run_id"])')"
[ "$(wc -l <"$log")" = "$calls_before" ] || fail "루틴 실행이 모델을 불렀다"
api GET "/inbox?project=$project" | python3 -c '
import json, sys
items = [item for item in json.load(sys.stdin)["body"]["items"] if item["run_id"] == sys.argv[1]]
assert [(item["tag"], item["origin"], item["type"]) for item in items] == [("approval", "routine", "naming_table"), ("approval", "routine", "utm_table")], items
print("실행", sys.argv[1], "· waiting_human · 칸반 카드 없음 · 모델 호출 0번 · 승인 카드 2장 origin=routine")' "$routine_run"
api GET "/runs/$routine_run" | python3 -c '
import json, sys
(review,) = json.load(sys.stdin)["body"]["reviews"]
assert (review["status"], review["close_reason"]["kind"], review["task_id"]) == ("lapsed", "unattended", None), review
print("CMO 검수: 카드 없는 실행이라 검수 작업자를 띄우지 않았다(의견 없음 · unattended)")'
for approval in $(approvals); do
    api POST "/approvals/$approval/approve" | pick run.status
done
run_is "$routine_run" succeeded || fail "루틴 실행이 승인 뒤에 끝나지 않았다: $(run_status "$routine_run")"

say "1인 모드: 앱 채팅으로 다시 위임하면 CMO가 직접 제출하고 승인을 기다린다"
api PUT /settings '{"team_mode":"solo"}' | pick team_mode
node "$E2E_SCRIPTS/e2e-chat.js" haven-cmo "$original" --link "$project" >/dev/null
solo="$(newest_run)"
[ "$solo" != "$routine_run" ] || fail "1인 모드 위임이 실행을 만들지 않았다"
wait_for 90 "1인 모드 승인 대기" run_is "$solo" waiting_human
api GET "/projects/$project/team-flow?run_id=$solo" | python3 -c '
import json, sys
items = json.load(sys.stdin)["body"]["items"]
assert all(i["agent"] == "cmo" for i in items)
assert items[-1]["origin"]["text"] == sys.argv[1]
reply, = [i for i in items if i["kind"] == "reply"]
assert reply["text"] and reply["session_id"] != items[-1]["session_id"]
assert any(i["kind"] == "result" and i["status"] == "in_review" for i in items)
(review,) = [i for i in items if i["kind"] == "review" and i["status"] == "decided"]
assert review["self_review"] is True and review["reviewer"] == "haven-cmo" and review["outcome"] == "forwarded", review
print("1인 모드 검수: CMO가 자기 결과를 다시 읽은 것으로 기록(self_review)")' "$original"
api POST "/approvals/$(approvals)/approve" | pick run.status
run_is "$solo" succeeded || fail "1인 모드 실행이 승인 뒤에 끝나지 않았다"
api PUT /settings '{"team_mode":"team"}' | pick team_mode

say "4. 답변 형식 섹션(사용자 설정 반영)과 답변 칩의 증거 ID 검사"
api PUT /agents/cmo/settings '{"response_format": {"custom_instructions": "숫자에는 단위를 붙인다"}}' | pick effective.custom_instructions
node "$E2E_SCRIPTS/e2e-chat.js" haven-cmo 'HAVEN_SAY 지난주 전환율은 3.2%다 [E:ev_nope]' --link "$project" >/dev/null
python3 - "$HAVEN_HOME/workspaces/$project/state_log.jsonl" "$log" <<'PY'
import json, sys
lines = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
(broken,) = [line for line in lines if line["action"] == "citation.broken"]
assert broken["detail"]["evidence_ids"] == ["ev_nope"] and broken["agent"] == "haven-cmo" and broken["result"] == "failed", broken
print("citation.broken: [E:ev_nope] (없는 증거) · 세션", broken["target"]["id"][:18] + "…")
requests = [json.loads(line)["request"] for line in open(sys.argv[2], encoding="utf-8")]
# 같은 글로 Hermes가 세션 제목을 짓는 보조 호출도 온다. 도구가 실린 요청이 에이전트의 턴이다.
(request,) = [request for request in requests if "HAVEN_SAY" in str(request["messages"][-1].get("content")) and request.get("tools")]
system = " ".join(str(message.get("content")) for message in request["messages"] if message.get("role") == "system")
for part in ("## Haven 답변 형식", "결론을 첫 문단에 먼저 쓴다", "[E:<evidence_id>]", "사용자가 정한 지시:", "숫자에는 단위를 붙인다", "먼저 묻고 답을 기다린다"):
    assert part in system, f"시스템 프롬프트에 없다: {part}"
print("시스템 프롬프트에 답변 형식 섹션과 사용자가 정한 지시가 들어갔다")
PY

say "5. 작업자가 kanban_complete 를 직접 부르면 거부되고, 실행은 건너뛰어지지 않는다"
touch "$skip_flag"
skip_run="$(api POST /runs "{\"project\": \"$project\", \"playbook\": \"brief.create\", \"args\": {\"request\": \"겨울 캠페인\"}}" | pick run_id)"
skip_card="$(run_card "$skip_run")"
wait_for 90 "실행 waiting_human" run_is "$skip_run" waiting_human
rm -f "${skip_flag:?}"
card_is "$skip_card" blocked || fail "카드가 게이트에서 막히지 않았다: $(card_status "$skip_card")"
python3 - "$HAVEN_HOME/workspaces/$project/state_log.jsonl" "$skip_run" <<'PY'
import json, sys
lines = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
denied = [line for line in lines if line["action"] == "tool.denied" and line["run_id"] == sys.argv[2]]
assert [line["target"]["id"] for line in denied] == ["kanban_complete"], denied
assert denied[0]["agent"] == "haven-cmo" and denied[0]["result"] == "refused"
print("tool.denied: kanban_complete (haven-cmo) · 실행은 judge 와 저장을 거쳐 게이트에서 멈췄다")
PY
api POST "/runs/$skip_run/cancel" | pick status
wait_for 15 "취소된 실행의 카드 done" card_is "$skip_card" done

say "6. 모델이 금지 도구를 불러도 실행되지 않는다"
for call in 'skill_manage {"action": "create", "name": "x", "content": "y"}' 'delegate_task {"goal": "x"}' 'terminal {"command": "echo haven"}'; do
    require_gateway
    hermes -p haven-cmo chat -q "HAVEN_CALL $call" --oneshot -Q >/dev/null || true
done
# 앱 채팅 세션에는 Hermes가 데스크톱 도구(desktop_ui)를 프로필 설정과 무관하게 넣는다. 보이지만 호출은 거부된다.
node "$E2E_SCRIPTS/e2e-chat.js" haven-cmo 'HAVEN_CALL read_terminal {}' --link "$project" >/dev/null
python3 - "$HAVEN_HOME/workspaces/$project/state_log.jsonl" <<'PY'
import json, sys
lines = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
denied = [line for line in lines if line["action"] == "tool.denied" and line["target"]["id"] == "read_terminal"]
assert len(denied) == 1 and denied[0]["agent"] == "haven-cmo" and denied[0]["run_id"] is None, denied
print("tool.denied: read_terminal (앱 채팅 세션의 haven-cmo) · 세션이 이어진 프로젝트의 로그에 남았다")
PY

say "7. 작업자가 종료 도구 없이 끝나기를 반복 → Hermes가 카드를 포기 → 실행 interrupted → 재개"
touch "$idle_flag"
idle_run="$(api POST /runs "{\"project\": \"$project\", \"playbook\": \"brief.create\", \"args\": {\"request\": \"봄 캠페인\"}}" | pick run_id)"
idle_card="$(run_card "$idle_run")"
wait_for 240 "Hermes가 카드를 포기(gave_up)" gave_up "$idle_card"
hermes kanban show "$idle_card" --json | python3 -c '
import json, sys
body = json.load(sys.stdin)
kinds = [event["kind"] for event in body["events"]]
task = body["task"]
assert task["status"] == "blocked" and not task.get("block_kind"), (task["status"], task.get("block_kind"))
print("카드: blocked, 사유 없음 · protocol_violation %d번 · gave_up" % kinds.count("protocol_violation"))'
api GET "/inbox?project=$project" | python3 -c '
import json, sys
(item,) = [item for item in json.load(sys.stdin)["body"]["items"] if item["ref"]["id"] == sys.argv[1]]
assert (item["tag"], item["status"], item["reason"]["kind"]) == ("input_needed", "interrupted", "worker_gave_up"), item
print("인박스: input_needed · 실행 interrupted · 사유 worker_gave_up · 버튼", item["actions"])' "$idle_run"
rm -f "${idle_flag:?}"
api POST "/runs/$idle_run/resume" | pick status
wait_for 90 "재개한 실행이 게이트까지" run_is "$idle_run" waiting_human
api POST "/runs/$idle_run/cancel" | pick status

say "작업자 세션과 모델에 보인 도구"
for task in "$card" "$tracking_card"; do
    hermes kanban show "$task" --json | python3 -c '
import json, sys
events = json.load(sys.stdin)["events"]
kinds = [event["kind"] for event in events]
assert "protocol_violation" not in kinds and "gave_up" not in kinds, kinds
sessions = [event["payload"]["session_id"] for event in events if event["kind"] == "owner_admitted"]
assert len(sessions) == len(set(sessions)), sessions
print("카드", sys.argv[1], "· 작업자 실행 %d번(매번 새 세션) · 프로토콜 위반 없음" % len(sessions))' "$task"
done
python3 - "$log" <<'PY'
import json, sys
banned = {"terminal", "process_manage", "execute_code", "read_file", "write_file", "patch", "search_files",
          "delegate_task", "cronjob_manage", "memory", "desktop_project", "manage_catalog"}
# Haven이 카드를 막거나 끝낸 뒤에 Hermes가 작업자를 다시 깨워 보내는 재촉 문구
nudge = "A plain-text reply is NOT a terminal state"
seen = {"cmo": None, "worker": None, "app": None, "review": None}
refused = {}
idle_nudges = 0
for line in open(sys.argv[1], encoding="utf-8"):
    entry = json.loads(line)
    request, decision = entry["request"], entry["decision"]
    tools = {tool["function"]["name"] for tool in request.get("tools") or []}
    role = ("worker" if "haven_next" in tools else "cmo" if "haven_start" in tools
            else "review" if "haven_review_submit" in tools else None)
    if role:
        assert not (tools & banned), f"{role} 에게 금지 도구가 보였다: {sorted(tools & banned)}"
        seen[role] = tools
        if "read_terminal" in tools:
            seen["app"] = tools  # 앱 채팅 세션(source=gui)
    nudged = nudge in json.dumps(request["messages"])
    if nudged and decision.get("text") == "생각해 보겠습니다.":
        idle_nudges += 1  # 7번 시나리오: 일부러 도구를 부르지 않는 작업자
    else:
        assert not nudged, "Haven이 카드를 바꾼 뒤에 Hermes가 작업자를 재촉했다(모델 호출이 낭비된다)"
    last = request["messages"][-1]
    if last.get("role") == "tool":
        previous = [m for m in request["messages"] if m.get("role") == "assistant" and m.get("tool_calls")][-1]
        name = previous["tool_calls"][0]["function"]["name"]
        if name in ("skill_manage", "delegate_task", "terminal", "kanban_complete", "read_terminal"):
            refused[name] = str(last.get("content"))[:160]
assert seen["cmo"] and seen["worker"] and seen["app"] and seen["review"], "CMO 채팅·앱 채팅·작업자·검수 세션의 모델 요청이 기록되지 않았다"
assert {"haven_start", "haven_read"} <= seen["cmo"] and not ({"haven_next", "haven_submit"} & seen["cmo"])
assert {"haven_next", "haven_submit", "haven_read"} <= seen["worker"] and "haven_start" not in seen["worker"]
assert not ({"haven_review_read", "haven_review_submit"} & (seen["cmo"] | seen["worker"] | seen["app"])), "검수 도구가 검수 세션 밖에 보였다"
assert {"haven_review_read", "haven_review_submit"} <= seen["review"] and not ({"haven_start", "haven_next", "haven_submit"} & seen["review"])
assert set(refused) == {"skill_manage", "delegate_task", "terminal", "kanban_complete", "read_terminal"}, sorted(refused)
assert "쓸 수 없다" in refused["skill_manage"] and "쓸 수 없다" in refused["read_terminal"], refused
assert "직접 부를 수 없다" in refused["kanban_complete"], refused
assert idle_nudges >= 1
for name, reply in sorted(refused.items()):
    print(f"거부됨 {name}: {reply}")
print("CMO 도구: haven_start, haven_read · 작업자 도구: haven_next, haven_submit, haven_read · 터미널·파일·코드 실행·위임·크론·메모리 도구 없음")
print("작업자에게 보인 도구 전체:", ", ".join(sorted(seen["worker"])))
print("앱 채팅 세션에 보인 도구 전체:", ", ".join(sorted(seen["app"])))
PY

say "8. 이벤트 스트림: 로그의 줄이 그대로 나갔다"
# 스트림은 로그를 따라 읽어 보낸다(최대 1초 늦다). 마지막 줄까지 받은 뒤에 끊고 전부 대조한다.
stream_caught_up() {
    python3 - "$events" "$HAVEN_HOME/workspaces/$project/state_log.jsonl" "$project" <<'PY'
import json, sys
received = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
mine = [event for event in received if event["type"] != "inbox.changed" and event["project_id"] == sys.argv[3]]
sys.exit(0 if len(mine) >= sum(1 for _ in open(sys.argv[2], encoding="utf-8")) else 1)
PY
}
wait_for 15 "이벤트 스트림이 로그의 마지막 줄까지 보냄" stream_caught_up
kill "$events_pid" 2>/dev/null || true
events_pid=""
python3 - "$events" "$HAVEN_HOME/workspaces/$project/state_log.jsonl" "$project" <<'PY'
import json, sys
received = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
written = [json.loads(line) for line in open(sys.argv[2], encoding="utf-8")]
assert all(set(event) == {"type", "project_id", "ts", "payload"} for event in received)
mine = [event["payload"] for event in received if event["type"] != "inbox.changed" and event["project_id"] == sys.argv[3]]
assert mine == written, (len(mine), len(written))
types = {event["type"] for event in received}
assert {"project.created", "run.updated", "step.updated", "artifact.version_created", "approval.created", "approval.resolved",
        "task.linked", "thread.linked", "tool.denied", "citation.broken", "inbox.changed"} <= types, sorted(types)
print("받은 이벤트 %d개(파생 이벤트와 다른 프로젝트 포함) · 이 프로젝트의 로그 %d줄 전부와 순서·내용이 같다 · 종류 %d가지"
      % (len(received), len(written), len(types)))
PY

say "정리"
"$E2E_SCRIPTS/hermes-stop.sh"
hermes haven uninstall >/dev/null
[ "$(launchd_state)" = "$launchd_before" ] || fail "launchctl의 Hermes·Haven 작업이 바뀌었다"
echo
echo "e2e-kanban: 통과"
