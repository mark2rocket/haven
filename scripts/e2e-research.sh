#!/usr/bin/env bash
# 리서치(PRD §4.4·§7.1, 부록 C.1·C.5·K) 검증: 실제 Hermes에서 담당자가 research.run 을 끝까지 돌리고, 권한과 정체 판정이 통하는지 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-research.sh
#
# 실키도 실제 브라우저도 쓰지 않는다. 모델 자리에는 scripts/fake-llm.py, 브라우저 자리에는 evals/pages 의 고정 HTML 을 내는
# 가짜 CDP 끝점(scripts/fake-cdp.py)을 둔다. 그 끝점은 ego 연동의 끝점 설정으로 Haven 에 알려 준다: 운영자의 Aside·ego 에는
# 붙지 않는다. 필요한 것: uv(가짜 CDP 의 websockets). 확인하는 것:
#   1. 권한(AC 11): 권한 없는 에이전트(CMO)의 haven_research_open 은 거부되고 로그에 남는다. 차단 도메인도 그렇다.
#      회수는 바로 통하고, 다시 주면 새 세션부터 읽힌다(전부터 있던 세션은 도구를 부른 적이 없어도 이어 부르면 not_yet 이다).
#   2. research.run(AC 4·5): CMO가 시작 → 리서치 작업자가 질문을 정하고, 출처를 읽고, 페이지를 하나 더 열고, 사실을 낸다
#      → 인용구가 스냅샷에 없는 사실과 거기 기댄 추론은 미확인으로 내려간다 → 게이트 없이 끝나 "완료·안 읽음"에 나타난다.
#   3. 정체(AC 12): 모델이 응답하지 않으면 한 번 다시 시키고(Hermes 카드 reclaim), 그래도 그대로면 인박스에 stalled 카드가 생긴다.
#      사용자가 재시도하면 새 작업자가 이어서 끝낸다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

log="$HAVEN_HOME/e2e-research-llm.jsonl"
port_file="$HAVEN_HOME/e2e-research-llm.port"
hang_flag="$HAVEN_HOME/e2e-research-hang.flag"
cdp_log="$HAVEN_HOME/e2e-research-cdp.jsonl"
cdp_port_file="$HAVEN_HOME/e2e-research-cdp.port"
settings_file="$HAVEN_HOME/config/settings.json"
connectors_file="$HAVEN_HOME/config/connectors.json"
access_file="$HAVEN_HOME/config/access.json"
origin="http://research.haven-evals.example"
project="e2er$(date +%s)"
state_log="$HAVEN_HOME/workspaces/$project/state_log.jsonl"
fake_pid=""
cdp_pid=""
# 이 검증이 바꾸는 연동·권한 설정은 끝나면 검증 전 상태로 되돌린다.
instructions="$HAVEN_HOME/config/pipelines/research.json"
save_config "$settings_file" "$connectors_file" "$access_file" "$instructions"

# 정체 임계치(부록 C.1의 stall_seconds)를 적거나(초) 지운다(인자 없음). 다른 설정은 그대로 둔다.
stall_seconds() {
    python3 - "$settings_file" "${1:-}" <<'PY'
import json, os, sys
path, seconds = sys.argv[1], sys.argv[2]
stored = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
stored.pop("stall_seconds", None)
if seconds:
    stored["stall_seconds"] = {"code": int(seconds), "call": int(seconds), "judge": int(seconds)}
os.makedirs(os.path.dirname(path), exist_ok=True)
with open(path, "w", encoding="utf-8") as out:
    json.dump(stored, out, ensure_ascii=False, indent=2)
    out.write("\n")
PY
}

cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    [ -z "$cdp_pid" ] || kill "$cdp_pid" 2>/dev/null || true
    stall_seconds || true
    rm -f "${port_file:?}" "${hang_flag:?}" "${cdp_port_file:?}"
    restore_config
}
trap cleanup EXIT

run_card() { api GET "/runs/$1" | pick kanban_task_id; }
approvals() { api GET "/inbox?project=$project" | python3 -c '
import json, sys
print(" ".join(item["ref"]["id"] for item in json.load(sys.stdin)["body"]["items"] if item["tag"] == "approval"))'; }
card_events() { hermes kanban show "$1" --json | python3 -c '
import json, sys
print(" ".join(event["kind"] for event in json.load(sys.stdin)["events"]))'; }
# 로그에서 조건에 맞는 줄 수: log_count <action> [<파이썬 식: line 을 본다>]
log_count() {
    python3 - "$state_log" "$1" "${2:-True}" <<'PY'
import json, os, sys
path, action, condition = sys.argv[1:]
lines = [json.loads(raw) for raw in open(path, encoding="utf-8")] if os.path.exists(path) else []
print(sum(1 for line in lines if line["action"] == action and eval(condition, {"line": line})))
PY
}
# 인박스를 읽으면 실행기가 정체를 판정한다(화면이 주기적으로 하는 일). 그 뒤 그 실행의 task.stalled 줄 수를 센다.
stalled_lines() {
    api GET "/inbox?project=$project" >/dev/null
    [ "$(log_count task.stalled "line['run_id'] == '$1'")" -ge "$2" ]
}
# 에이전트에게 한 턴을 시킨다. 게이트웨이가 떠 있을 때만 한다(docs/m0-findings.md §5).
ask() { require_gateway; hermes -p "$1" chat -q "$2" --oneshot -Q; }

say "준비: Hermes, 플러그인, 프로필, 가짜 모델, 가짜 CDP 끝점(고정 페이지)"
e2e_prepare
hermes haven setup --dispatch-interval 5 >/dev/null
rm -f "${log:?}" "${port_file:?}" "${hang_flag:?}" "${cdp_log:?}" "${cdp_port_file:?}"
stall_seconds
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" --hang-flag "$hang_flag" &
fake_pid=$!
uv run --quiet --no-project --with "$(grep '^websockets' "$HAVEN_REPO_ROOT/plugin/tests/requirements.txt")" \
    python "$E2E_SCRIPTS/fake-cdp.py" --port-file "$cdp_port_file" --html-dir "$HAVEN_REPO_ROOT/evals/pages" --origin "$origin" --log "$cdp_log" &
cdp_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port_file"
wait_for 120 "가짜 CDP 끝점 기동" test -s "$cdp_port_file"
for profile in haven-cmo haven-researcher; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$port_file")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
"$E2E_SCRIPTS/hermes-start.sh" | head -1
hermes haven doctor
set_team_mode
api POST /projects "{\"slug\": \"$project\", \"name\": \"e2e 리서치\"}" | pick id
api POST /connectors/ego_browser/connect "{\"endpoint\": \"ws://127.0.0.1:$(cat "$cdp_port_file")/devtools/browser/fake\"}" | python3 -c '
import json, sys
found = json.load(sys.stdin)["body"]
assert (found["status"], found["readers"]) == ("connected", ["researcher"]), found
print("ego 연동: 가짜 CDP 끝점에 연결됨 · 읽을 수 있는 에이전트", found["readers"])'
api PATCH "/projects/$project" '{"settings": {"research_browser": "ego_browser"}}' | pick settings.research_browser
api GET /agents | python3 -c '
import json, sys
agents = {agent["id"]: agent for agent in json.load(sys.stdin)["body"]["agents"]}
assert all(agent["installed"] for agent in agents.values()) and agents["researcher"]["model"] == "haven-fake", agents
print("에이전트:", ", ".join("%s(%s)" % (agent["profile"], agent["model"]) for agent in agents.values()))'

say "브리프를 승인해 둔다(리서치의 선행 조건)"
ask haven-cmo "HAVEN_START brief.create $project {\"request\": \"가을 신제품 전환 캠페인. 12/15~1/15, 3천만 원, 할인 문구 금지\"}" | head -1
brief_run="$(api GET "/projects/$project/runs" | pick runs.0.id)"
wait_for 90 "브리프 실행 waiting_human" run_is "$brief_run" waiting_human
api POST "/approvals/$(approvals)/approve" | pick run.status

say "1. 권한: 권한 없는 에이전트의 리서치 도구 호출과 차단 도메인은 거부되고 로그에 남는다 (AC 11)"
ask haven-cmo "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"$origin/acme-report.html\"}" | head -2
[ "$(log_count tool.denied "line['agent'] == 'haven-cmo' and line['detail'].get('reason') == 'no_access'")" = 1 ] \
    || fail "권한 없는 CMO의 호출이 no_access 로 남지 않았다"
ask haven-researcher "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"https://mail.google.com/mail/u/0/\"}" | head -2
ask haven-researcher "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"http://127.0.0.1:8642/api/status\"}" | head -2
[ "$(log_count tool.denied "line['agent'] == 'haven-researcher' and line['detail'].get('reason') == 'blocked_domain'")" = 1 ] \
    || fail "차단 도메인이 blocked_domain 으로 남지 않았다"
[ "$(log_count tool.denied "line['agent'] == 'haven-researcher' and line['detail'].get('reason') == 'internal'")" = 1 ] \
    || fail "내부 주소가 internal 로 남지 않았다"
[ ! -s "$cdp_log" ] || ! grep -q '"Page.navigate"' "$cdp_log" || fail "거부된 주소인데 브라우저가 페이지를 열었다"
echo "거부 3건이 로그에 남았고 브라우저는 아무 페이지도 열지 않았다"

say "회수는 바로 통한다. 다시 주면 새 세션부터 읽힌다"
first_turn="$(ask haven-researcher "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"$origin/rival-pricing.html\"}" 2>&1)"
echo "$first_turn" | head -2
earlier_session="$(echo "$first_turn" | sed -n 's/^session_id: //p' | head -1)"
[ -n "$earlier_session" ] || fail "첫 읽기의 세션 ID 를 알 수 없다"
[ "$(log_count evidence.saved "line['agent'] == 'haven-researcher'")" = 1 ] || fail "권한 있는 리서처가 페이지를 읽지 못했다"
api PUT /access '{"agent": "researcher", "connector_id": "ego_browser", "level": "none"}' | pick level
ask haven-researcher "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"$origin/rival-pricing.html\"}" | head -2
[ "$(log_count tool.denied "line['agent'] == 'haven-researcher' and line['detail'].get('reason') == 'no_access'")" = 1 ] \
    || fail "회수한 뒤의 호출이 거부되지 않았다"
[ "$(log_count evidence.saved)" = 1 ] || fail "회수한 뒤에 페이지가 읽혔다"
# 권한이 없는 동안 세션 하나를 더 시작해 둔다: 도구를 부르지 않아 이 프로젝트에 이어진 적이 없는 세션이다.
quiet_session="$(ask haven-researcher "HAVEN_SAY 준비됐습니다." 2>&1 | sed -n 's/^session_id: //p' | head -1)"
[ -n "$quiet_session" ] || fail "도구를 부르지 않은 세션의 ID 를 알 수 없다"
api PUT /access '{"agent": "researcher", "connector_id": "ego_browser", "level": "read"}' | pick level
# 권한을 받기 전에 시작한 두 세션을 이어서 부른다: 이 프로젝트를 읽은 적 있는 세션, 도구를 부른 적 없는 세션.
resume() {
    require_gateway
    hermes -p haven-researcher chat --resume "$1" -q "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"$origin/rival-pricing.html\"}" --oneshot -Q
}
resume "$earlier_session" | head -3
[ "$(log_count tool.denied "line['agent'] == 'haven-researcher' and line['detail'].get('reason') == 'not_yet'")" = 1 ] \
    || fail "권한을 받기 전에 이 프로젝트를 읽은 세션의 호출이 not_yet 으로 거부되지 않았다"
resume "$quiet_session" | head -3
[ "$(log_count tool.denied "line['agent'] == 'haven-researcher' and line['detail'].get('reason') == 'not_yet'")" = 2 ] \
    || fail "권한을 받기 전에 시작한(도구를 부른 적 없는) 세션의 호출이 not_yet 으로 거부되지 않았다"
[ "$(log_count evidence.saved)" = 1 ] || fail "권한을 받기 전에 시작한 세션이 페이지를 읽었다"
ask haven-researcher "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"$origin/rival-pricing.html\"}" | head -2
[ "$(log_count evidence.saved)" = 2 ] || fail "다시 준 뒤의 새 세션이 페이지를 읽지 못했다"
echo "access.changed $(log_count access.changed)줄 · 회수 직후 거부 · 다시 준 뒤: 전부터 있던 세션 둘(읽은 적 있음, 도구를 부른 적 없음)은 not_yet, 새 세션은 읽음"

owner=researcher
if [ "${HAVEN_E2E_TEAM_MODE:-team}" = solo ]; then
    owner=cmo
    refusal="$(api POST /runs "{\"project\":\"$project\",\"playbook\":\"research.run\",\"args\":{\"request\":\"권한 검사\"}}" || true)"
    echo "$refusal" | pick error | grep -q "1인 모드에서는 CMO 에이전트에게 웹 읽기 권한" || fail "권한 없이 리서치 시작"
    api PUT /access '{"agent":"cmo","connector_id":"ego_browser","level":"read"}' | pick level
    api PUT /access '{"agent":"researcher","connector_id":"ego_browser","level":"none"}' | pick level
fi

say "2. research.run: CMO가 시작한다 → 리서치 작업자가 끝까지 돈다 (게이트 없음)"
instruction_api=/pipelines/research/instructions
first_revision="$(api PUT "$instruction_api" '{"text":"국내 브랜드 위주로 조사해 주세요."}' | pick revision)"
touch "$hang_flag"
ask haven-cmo "HAVEN_START research.run $project {\"request\": \"Acme 의 시장 위치와 구매층을 조사해 줘\"}" | head -1
research_run="$(api GET "/projects/$project/runs" | pick runs.0.id)"
[ "$research_run" != "$brief_run" ] || fail "리서치 실행이 만들어지지 않았다"
research_card="$(run_card "$research_run")"
echo "실행 $research_run · 카드 $research_card"
# scope의 실제 모델 요청을 받은 뒤에만 판을 바꾼다. extract는 그 뒤 처음 열린다.
wait_for 90 "첫 판단 지시 도착" grep -q '국내 브랜드 위주로' "$log"
[ "$(api GET "/runs/$research_run" | pick current_step)" = scope ] || fail "조사 질문 확정 단계가 아니다"
second_revision="$(api PUT "$instruction_api" '{"text":"가격 변화를 중심으로 조사해 주세요."}' | pick revision)"
[ "$second_revision" = "$((first_revision + 1))" ] || fail "새 판이 생기지 않았다"
rm -f "${hang_flag:?}"
wait_for 180 "리서치 실행 succeeded" run_is "$research_run" succeeded
check_run_owner "$research_run" researcher
wait_for 30 "카드 done" card_is "$research_card" done
hermes kanban show "$research_card" --json | python3 -c '
import json, sys
body = json.load(sys.stdin)
kinds = [event["kind"] for event in body["events"]]
assert body["task"]["assignee"] == "haven-" + sys.argv[1] and "protocol_violation" not in kinds and "gave_up" not in kinds, kinds
print("카드 담당:", body["task"]["assignee"], "· 프로토콜 위반 없음")' "$owner"
api GET "/runs/$research_run" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
steps = [(step["step_key"], step["type"], step["status"]) for step in run["steps"]]
assert steps == [("load", "code", "succeeded"), ("scope", "judge", "succeeded"), ("fetch", "call", "succeeded"),
                 ("extract", "judge", "succeeded"), ("verify", "code", "succeeded"), ("save", "code", "succeeded")], steps
print("단계:", " → ".join("%s(%s)" % (key, kind) for key, kind, _ in steps))'

say "저장된 리서치: 사실은 전부 L2 이상, 지어낸 사실과 거기 기댄 추론은 미확인 (AC 5)"
research_artifact="$(api GET "/projects/$project/artifacts" | python3 -c '
import json, sys
(found,) = [item for item in json.load(sys.stdin)["body"]["artifacts"] if item["type"] == "research"]
(version,) = found["versions"]
# 완료·안 읽음: 비게이트 유형의 checked 버전이고 아직 읽지 않았다(화면이 이 조건으로 뽑는다).
assert (version["status"], version["effective"], version["read_at"], found["effective_version"]) == ("checked", True, None, 1), found
print(found["artifact_id"])')"
api GET "/artifacts/$research_artifact/versions/1" | python3 -c '
import json, sys
data = json.load(sys.stdin)["body"]["data"]
assert [fact["id"] for fact in data["facts"]] == ["f1", "f2"], data["facts"]
assert [item["id"] for item in data["inferences"]] == ["i1"], data["inferences"]
demoted = {item["id"]: item["demoted"]["from"] for item in data["open_questions"] if item.get("demoted")}
assert demoted == {"x1": "fact", "i2": "inference"}, demoted
assert len({evidence_id for fact in data["facts"] for evidence_id in fact["evidence_ids"]}) == 2
print("확인된 사실 2건(f1, f2) · 추론 1건 · 미확인으로 내려간 것: x1(지어낸 인용구), i2(그 사실에 기댄 추론)")'
api GET "/projects/$project/evidence" | python3 -c '
import json, sys
origin = sys.argv[1]
found = {item["source_uri"]: item for item in json.load(sys.stdin)["body"]["evidence"]}
for page in ("acme-report.html", "acme-buyers.html"):
    item = found[f"{origin}/{page}"]
    assert (item["level"], item["via"], item["sensitive"]) == ("L2", "ego", True), item
assert found[f"{origin}/rival-pricing.html"]["level"] == "L1"  # 읽기만 하고 사실에 쓰지 않은 페이지
print("증거: 보고·구매자 조사 L2(대조 통과), 가격표 L1(읽기만)")' "$origin"
api GET "/projects/$project/board" | python3 -c '
import json, sys
(card,) = [card for card in json.load(sys.stdin)["body"]["cards"] if card["run_id"] == sys.argv[1]]
assert (card["status"], card["tag"], card["agent"], [made["type"] for made in card["artifacts"]]) == ("succeeded", None, sys.argv[2], ["research"]), card
print("칸반 뷰: 완료 · 산출물 research v1")' "$research_run" "$owner"
api GET "/inbox?project=$project" | python3 -c '
import json, sys
inbox = json.load(sys.stdin)["body"]
assert inbox["items"] == [], inbox["items"]
(unread,) = inbox["unread"]
assert (unread["artifact_id"], unread["version"], unread["type"], unread["run_id"]) == (sys.argv[1], 1, "research", sys.argv[2]), unread
print("인박스: 내 차례는 비어 있고(승인 카드 없음) 완료·안 읽음에 research v1 한 건")' "$research_artifact" "$research_run"
api POST "/artifacts/$research_artifact/versions/1/read" | pick read_at >/dev/null
api GET "/inbox?project=$project" | python3 -c '
import json, sys
assert json.load(sys.stdin)["body"]["unread"] == []
print("열어 읽음 처리하면 완료·안 읽음에서 빠진다")'
api GET "/projects/$project/trust" | python3 -c '
import json, sys
trust = json.load(sys.stdin)["body"]
assert trust["evidence_ratio"] == {"count": 2, "total": 2, "rate": 1.0}, trust
print("신뢰 지표: 증거 비율 2/2 · 계약 통과율 %d/%d" % (trust["contract_pass_rate"]["count"], trust["contract_pass_rate"]["total"]))'

say "작업자에게 보인 도구와 브라우저가 한 일"
python3 - "$log" "$cdp_log" "$origin" <<'PY'
import json, sys
banned = {"terminal", "process_manage", "execute_code", "read_file", "write_file", "patch", "search_files", "delegate_task",
          "browser_navigate", "browser_click", "browser_type", "web_search", "web_extract"}
worker_tools, opened = None, []
for raw in open(sys.argv[1], encoding="utf-8"):
    entry = json.loads(raw)
    tools = {tool["function"]["name"] for tool in entry["request"].get("tools") or []}
    if "haven_next" in tools:
        assert not (tools & banned), f"작업자에게 금지 도구가 보였다: {sorted(tools & banned)}"
        worker_tools = tools
        if entry["decision"].get("tool", ("",))[0] == "haven_research_open":
            opened.append(entry["decision"]["tool"][1]["url"])
assert worker_tools and "haven_research_open" in worker_tools, "리서치 작업자의 모델 요청이 기록되지 않았다"
assert opened == [f"{sys.argv[3]}/acme-buyers.html"], opened
print("리서치 작업자가 직접 연 페이지:", opened[0], "· Hermes의 브라우저·웹·터미널·파일 도구는 보이지 않았다")
entries = [json.loads(raw) for raw in open(sys.argv[2], encoding="utf-8")]
decisions = [(entry["url"], entry["decision"]) for entry in entries if entry["kind"] == "decision"]
assert decisions and all(url.startswith(sys.argv[3] + "/") and decision == "continue" for url, decision in decisions), decisions
methods = {entry["method"] for entry in entries if entry["kind"] == "call"}
assert not {method for method in methods if method.startswith(("Input.", "DOM.set", "Page.print", "Browser.setDownload"))}, sorted(methods)
print("브라우저 요청 %d건 전부 고정 페이지의 문서 요청 · 입력·클릭 계열 CDP 호출 없음" % len(decisions))
PY

say "3. 정체: 모델이 응답하지 않는다 → 한 번 다시 시킨다 → 그래도 그대로면 인박스 stalled (AC 12)"
stall_seconds 25
touch "$hang_flag"
stall_run="$(api POST /runs "{\"project\": \"$project\", \"playbook\": \"research.run\", \"args\": {\"request\": \"경쟁사 가격을 조사해 줘\"}}" | pick run_id)"
stall_card="$(run_card "$stall_run")"
echo "실행 $stall_run · 카드 $stall_card"
wait_for 90 "작업자가 첫 단계를 받음" run_is "$stall_run" running
wait_for 120 "첫 정체 판정(한 번 다시 시킨다)" stalled_lines "$stall_run" 1
card_events "$stall_card" | grep -qw reclaimed || fail "Hermes 카드가 reclaim 되지 않았다: $(card_events "$stall_card")"
api GET "/inbox?project=$project" | python3 -c '
import json, sys
assert json.load(sys.stdin)["body"]["items"] == [], "다시 시키는 동안은 사람의 차례가 아니다"
print("첫 정체: task.stalled(stall_retry_done=false) · 카드 reclaim · 인박스는 비어 있다")'
wait_for 180 "두 번째 정체 판정(사람에게 넘긴다)" stalled_lines "$stall_run" 2
api GET "/inbox?project=$project" | python3 -c '
import json, sys
(item,) = json.load(sys.stdin)["body"]["items"]
assert (item["tag"], item["ref"]["id"], item["status"], item["step"], item["actions"]) == (
    "stalled", sys.argv[1], "running", "scope", ["retry-step", "cancel"]), item
assert item["stall"] == {"step_type": "judge", "threshold_seconds": 25}, item
print("인박스: stalled · 실행 running · 단계 scope(judge, 임계치 25초) · 버튼", item["actions"])' "$stall_run"
python3 - "$state_log" "$stall_run" <<'PY'
import json, sys
lines = [json.loads(raw) for raw in open(sys.argv[1], encoding="utf-8")]
stalls = [line["detail"]["stall_retry_done"] for line in lines if line["action"] == "task.stalled" and line["run_id"] == sys.argv[2]]
assert stalls == [False, True], stalls
print("task.stalled 2줄: 재시도 전(false), 재시도 뒤(true). 자동 재시도는 한 번뿐이다")
PY
api GET "/projects/$project/board" | python3 -c '
import json, sys
(card,) = [card for card in json.load(sys.stdin)["body"]["cards"] if card["run_id"] == sys.argv[1]]
assert (card["status"], card["tag"]) == ("running", "stalled"), card
print("칸반 뷰: 내 차례(stalled)")' "$stall_run"

say "사용자가 재시도한다 → 응답 없는 작업자를 끝내고 새 작업자가 이어서 끝낸다"
api POST "/runs/$stall_run/retry-step" | pick status
stall_seconds
rm -f "${hang_flag:?}"
wait_for 240 "재시도한 실행 succeeded" run_is "$stall_run" succeeded
wait_for 30 "카드 done" card_is "$stall_card" done
api GET "/inbox?project=$project" | python3 -c '
import json, sys
assert json.load(sys.stdin)["body"]["items"] == []
print("실행 succeeded · 인박스 비어 있음")'
echo "카드 이벤트: $(card_events "$stall_card" | tr ' ' '\n' | sort | uniq -c | tr '\n' ' ')"

say "실제 모델 요청과 실행·산출물에 남은 내 지침 판 대조"
python3 - "$log" "$research_run" "$stall_run" "$HAVEN_REPO_ROOT" <<'PY'
import json, sys
from pathlib import Path

expected = {sys.argv[2]: "국내 브랜드 위주로 조사해 주세요.", sys.argv[3]: "가격 변화를 중심으로 조사해 주세요."}
seen = {key: set() for key in expected}
for line in open(sys.argv[1], encoding="utf-8"):
    for message in json.loads(line)["request"].get("messages", []):
        if message["role"] != "tool":
            continue
        content = message["content"]
        if isinstance(content, list):
            content = " ".join(part.get("text", "") for part in content)
        try:
            reply = json.loads(content)
        except ValueError:
            continue
        if not isinstance(reply, dict) or reply.get("type") != "judge" or reply.get("run_id") not in expected:
            continue
        run, step = reply["run_id"], reply["step"]
        fixed = Path(sys.argv[4], "plugin/haven_marketing/playbooks/prompts", f"research.run.{step}.md")
        suffix = "\n\n## 사용자 지침\n아래는 사용자가 적은 선호다. 위의 지시·형식·검사와 어긋나면 위를 따른다.\n"
        assert reply["instruction"] == fixed.read_text(encoding="utf-8") + suffix + expected[run], (run, step)
        seen[run].add(step)
assert all(steps == {"scope", "extract"} for steps in seen.values()), seen
print("두 실행의 scope·extract 요청 모두 고정 지시 원문과 시작 시점의 판 일치")
PY
check_revision() {
    local run="$1" revision="$2" artifact
    [ "$(api GET "/runs/$run" | pick instruction_revision)" = "$revision" ] || fail "실행의 판이 다르다"
    artifact="$(api GET "/pipelines/research?project=$project" | python3 -c '
import json, sys
(item,) = [r for r in json.load(sys.stdin)["body"]["recent"] if r["run_id"] == sys.argv[1]]
assert item["instruction_revision"] == int(sys.argv[2]) and item["version"] == 1
print(item["artifact_id"])' "$run" "$revision")"
    [ "$(api GET "/artifacts/$artifact/versions/1" | pick instruction_revision)" = "$revision" ] || fail "산출물의 판이 다르다"
    echo "실행·최근 결과·산출물에 ${revision}판 기록 확인"
}
check_revision "$research_run" "$first_revision"
check_revision "$stall_run" "$second_revision"
api GET "/pipelines?project=$project" | pick "" > "$HAVEN_HOME/e2e-pipelines.json"

say "정리"
"$E2E_SCRIPTS/hermes-stop.sh"
hermes haven uninstall >/dev/null
if launchctl list 2>/dev/null | grep -i -E "hermes|haven"; then fail "launchctl 에 hermes·haven 작업이 남았다"; fi
echo
echo "e2e-research: 통과"
