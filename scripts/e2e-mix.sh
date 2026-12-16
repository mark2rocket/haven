#!/usr/bin/env bash
# 전략 → 미디어믹스 → 증분(PRD §6.4, flow 6, 부록 C.5·F·L) 검증: 실제 Hermes에서 담당자가 플레이북을 돌리고,
# 미디어 플랜의 수가 계산기 재실행과 같은지, 표 편집과 증분 반영이 모델 없이 새 버전을 만드는지 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-mix.sh
#
# 실키를 쓰지 않는다. 모델 자리에는 scripts/fake-llm.py 를 둔다(고정 결과는 evals/judge-fixtures.json). 확인하는 것:
#   1. strategy.build: CMO가 시작 → CMO 작업자가 초안을 낸다 → 승인 카드 → 승인.
#   2. 가져오기: 성과 CSV 를 올리면 증거(local_file)가 된다. 형식이 틀린 CSV 는 줄 번호와 사유로 거부된다.
#   3. mix.plan(AC 6): 담당자가 비중과 추정값을 낸다 → 가져온 값은 imported, 모델의 값은 llm_guess 로 표시되고 카드에 경고가 실린다.
#      채팅의 CMO 가 인자로 넣은 가정치와 제목은 거부된다(수와 제목은 사용자만 넣는다).
#      저장된 배분·예측은 REST 의 계산기(/calc/mix.allocate, /calc/mix.forecast)를 다시 돌린 값과 완전히 같다.
#   4. 표 편집: 비중을 고치면 모델 호출 없이 새 버전과 새 카드가 생긴다.
#   5. lift.design → 증분 CSV 가져오기 → lift.analyze: 게이트 없이 끝나 "완료·안 읽음"에 나타난다.
#   6. 증분 반영: 그 채널의 증분 계수가 측정값(measured)인 미디어 플랜 새 버전이 생기고, 미측정·추정 건수가 줄어든다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

log="$HAVEN_HOME/e2e-mix-llm.jsonl"
port_file="$HAVEN_HOME/e2e-mix-llm.port"
project="e2em$(date +%s)"
fake_pid=""

save_config "$HAVEN_HOME/config/settings.json"
cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    restore_config
    rm -f "${port_file:?}"
}
trap cleanup EXIT

approvals() { api GET "/inbox?project=$project" | python3 -c '
import json, sys
print(" ".join(item["ref"]["id"] for item in json.load(sys.stdin)["body"]["items"] if item["tag"] == "approval"))'; }
# 그 유형의 산출물 가운데 가장 나중에 만든 것의 ID
latest() { api GET "/projects/$project/artifacts" | python3 -c '
import json, sys
found = [item for item in json.load(sys.stdin)["body"]["artifacts"] if item["type"] == sys.argv[1]]
print(max(found, key=lambda item: item["versions"][0]["created_at"])["artifact_id"])' "$1"; }
# 실행을 REST 로 시작하고(화면이 하는 일) 실행 ID 를 낸다: start_run <플레이북> <인자 JSON>
start_run() { api POST /runs "{\"project\": \"$project\", \"playbook\": \"$1\", \"args\": $2}" | pick run_id; }
# 거부될 요청을 보낸다: `api` 는 2xx 가 아니면 실패로 끝나므로(파이프 실패로 검증이 멈춘다) 응답만 받아 낸다.
refused() { "$@" || true; }
# CSV 를 올린다: import_csv <종류> <CSV 글> → {"status", "body"}
import_csv() {
    api POST "/projects/$project/imports" "$(python3 -c '
import base64, json, sys
print(json.dumps({"kind": sys.argv[1], "file_name": "e2e.csv", "currency": "KRW",
                  "content_base64": base64.b64encode(sys.argv[2].encode()).decode()}))' "$1" "$2")"
}
model_calls() { [ -s "$log" ] && wc -l <"$log" | tr -d ' ' || echo 0; }
ask() { require_gateway; hermes -p "$1" chat -q "$2" --oneshot -Q; }

say "준비: Hermes, 플러그인, 프로필, 가짜 모델"
e2e_prepare
hermes haven setup --dispatch-interval 5 >/dev/null
rm -f "${log:?}" "${port_file:?}"
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" &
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
set_team_mode
api POST /projects "{\"slug\": \"$project\", \"name\": \"e2e 미디어믹스\"}" | pick id

say "브리프를 승인해 둔다(전략의 선행 조건)"
ask haven-cmo "HAVEN_START brief.create $project {\"request\": \"가을 신제품 전환 캠페인. 12/15~1/15, 3천만 원, 할인 문구 금지\"}" | head -1
brief_run="$(api GET "/projects/$project/runs" | pick runs.0.id)"
wait_for 90 "브리프 실행 waiting_human" run_is "$brief_run" waiting_human
api POST "/approvals/$(approvals)/approve" | pick run.status

say "1. strategy.build: CMO가 시작한다 → CMO 작업자가 초안을 낸다 → 승인"
ask haven-cmo "HAVEN_START strategy.build $project {}" | head -1
strategy_run="$(api GET "/projects/$project/runs" | pick runs.0.id)"
[ "$strategy_run" != "$brief_run" ] || fail "전략 실행이 만들어지지 않았다"
wait_for 180 "전략 실행 waiting_human" run_is "$strategy_run" waiting_human
check_run_owner "$strategy_run" cmo
strategy_card="$(api GET "/runs/$strategy_run" | pick kanban_task_id)"
hermes kanban show "$strategy_card" --json | python3 -c '
import json, sys
body = json.load(sys.stdin)
kinds = [event["kind"] for event in body["events"]]
assert body["task"]["assignee"] == "haven-cmo" and "protocol_violation" not in kinds and "gave_up" not in kinds, kinds
print("카드 담당:", body["task"]["assignee"], "· 프로토콜 위반 없음")'
strategy="$(latest strategy)"
api GET "/artifacts/$strategy/versions/1" | python3 -c '
import json, sys
data = json.load(sys.stdin)["body"]["data"]
sections = {"positioning", "kpis", "segments", "messages", "hypotheses", "not_doing"}
assert sections <= set(data) and data["playbook_version"].startswith("strategy.build@"), sorted(data)
print("전략 v1: 고정 섹션", len(sections), "개 · 채널", sorted({message["channel"] for message in data["messages"]}))'
api POST "/approvals/$(approvals)/approve" | pick run.status

say "2. 가져오기: 성과 CSV 는 증거가 되고, 형식이 틀린 CSV 는 줄 번호와 사유로 거부된다"
refused import_csv performance $'date,channel,spend,conversions\n2026-11-01,meta,=1+1,3\n' | python3 -c '
import json, sys
reply = json.load(sys.stdin)
(found,) = reply["body"]["violations"]
assert reply["status"] == 422 and (found["line"], found["column"], found["kind"]) == (2, "spend", "format"), reply
print("거부(422):", found["line"], "번째 줄", found["column"], "·", found["message"])'
performance="$(import_csv performance $'date,channel,spend,impressions,clicks,conversions,revenue\n2026-11-01,meta,1000000,200000,4000,100,5000000\n2026-11-02,meta,1000000.129,200000,4000,60,3000000\n' | python3 -c '
import json, sys
body = json.load(sys.stdin)["body"]
assert (body["level"], body["rows"], body["rounded"]) == ("L1", 2, 1), body
print(body["evidence_id"])')"
echo "성과 CSV 증거 $performance (L1, 긴 소수 1칸은 반올림해 읽고 원본은 그대로 둔다)"

say "3. mix.plan: 담당자가 비중과 추정값을 낸다 → 수는 계산기가 낸다 → 승인 카드에 경고 (AC 6)"
plan_run="$(start_run mix.plan '{}')"
wait_for 180 "미디어 플랜 실행 waiting_human" run_is "$plan_run" waiting_human
check_run_owner "$plan_run" performance
plan="$(latest media_plan)"
plan_card="$(approvals)"
verify_plan() {
    # 저장된 배분·예측이 REST 의 계산기를 다시 돌린 값과 완전히 같은지 본다: verify_plan <버전>
    local stored inputs allocation forecast
    stored="$(api GET "/artifacts/$plan/versions/$1")"
    inputs="$(echo "$stored" | python3 -c '
import json, sys
data = json.load(sys.stdin)["body"]["data"]
print(json.dumps({"input": {"currency": data["currency"], "total_budget": data["total_budget"], "channels": [
    {key: item[key] for key in ("channel", "share", "min_share", "max_share")} for item in data["channels"]]}}))')"
    allocation="$(api POST /calc/mix.allocate "$inputs")"
    inputs="$(python3 -c '
import json, sys
data, allocation = json.loads(sys.argv[1])["body"]["data"], json.loads(sys.argv[2])["body"]["output"]
budgets = {row["channel"]: row["budget"] for row in allocation["rows"]}
print(json.dumps({"input": {"currency": data["currency"], "channels": [
    {"channel": item["channel"], "budget": budgets[item["channel"]], "assumptions": {
        key: given and {"value": given["value"], "source": given["source"]} for key, given in item["assumptions"].items()}}
    for item in data["channels"]]}}))' "$stored" "$allocation")"
    forecast="$(api POST /calc/mix.forecast "$inputs")"
    python3 -c '
import json, sys
data = json.loads(sys.argv[1])["body"]["data"]
allocation, forecast = (json.loads(text)["body"]["output"] for text in sys.argv[2:4])
assert data["allocation"] == allocation and data["forecast"] == forecast, "저장된 수가 계산기 재실행과 다르다"
numbers = sum(1 for row in [*forecast["rows"], forecast["total"]] for value in row.values() if isinstance(value, (int, float)))
print("v%s: 배분 %d줄과 예측의 수 %d개가 계산기 재실행과 같다 · 총 전환 %s · CPA %s" % (
    sys.argv[4], len(allocation["rows"]), numbers, forecast["total"]["conversions"], forecast["total"]["cpa"]))' "$stored" "$allocation" "$forecast" "$1"
}
verify_plan 1
api GET "/artifacts/$plan/versions/1" | python3 -c '
import json, sys
data = json.load(sys.stdin)["body"]["data"]
found = {item["channel"]: {key: given and given["source"] for key, given in item["assumptions"].items()} for item in data["channels"]}
assert found["meta"] == {"cpm": "imported", "ctr": "imported", "cvr": "imported", "aov": "imported", "incrementality": "llm_guess"}, found
assert set(found["google"].values()) == {"llm_guess"}, found
assert data["channels"][0]["assumptions"]["cpm"]["evidence_id"] == sys.argv[1]
print("출처: meta 의 CPM·CTR·CVR·객단가는 가져온 값(imported), 나머지는 추정(llm_guess)")' "$performance"
api GET "/projects/$project/artifacts" | python3 -c '
import json, sys
(found,) = [item for item in json.load(sys.stdin)["body"]["artifacts"] if item["type"] == "media_plan"]
assert found["title"] == "미디어 플랜 · 2026-12-15~2027-01-15", found["title"]
print("제목은 코드가 브리프의 기간으로 만든다:", found["title"])'
say "채팅의 CMO 는 수와 제목을 인자로 넣지 못한다 (사용자만 넣는다)"
ask haven-cmo "HAVEN_START mix.plan $project {\"title\": \"CPA 999999원 확정\", \"assumptions\": [{\"channel\": \"meta\", \"key\": \"cpm\", \"value\": 1}]}" | grep -o "mix.plan 의 assumptions, title 는 사용자가 화면에서 직접 넣는 값이다" \
    || fail "에이전트가 넣은 가정치와 제목이 거부되지 않았다"
[ "$(api GET "/projects/$project/runs" | python3 -c 'import json, sys; print(sum(1 for run in json.load(sys.stdin)["body"]["runs"] if run["playbook_id"] == "mix.plan"))')" = 1 ] \
    || fail "거부된 시작이 실행을 만들었다"
api GET "/approvals/$plan_card" | python3 -c '
import json, sys
kinds = [item["kind"] for item in json.load(sys.stdin)["body"]["warnings"]]
# 추정: google 의 다섯 칸과 meta 의 증분 계수. 증분 계수 둘은 측정값도 아니다(추정 경고와 따로 붙는다).
assert kinds.count("llm_guess") == 6 and kinds.count("unmeasured") == 2, kinds
print("승인 카드의 경고: 추정 %d건(증분 계수 포함), 미측정 증분 계수 %d건" % (kinds.count("llm_guess"), kinds.count("unmeasured")))'
api GET "/evidence/$performance" | python3 -c '
import json, sys
assert json.load(sys.stdin)["body"]["level"] == "L2"
print("가져온 파일의 증거: L2 (참조한 값이 다시 구한 값과 같았다)")'

say "4. 표 편집: 비중을 고치면 모델 호출 없이 새 버전과 새 카드가 생긴다"
calls_before="$(model_calls)"
edited="$(api POST "/artifacts/$plan/revisions" '{"base_version": 1, "channels": [{"channel": "meta", "share": 0.5}, {"channel": "google", "share": 0.5}]}')"
echo "$edited" | python3 -c '
import json, sys
reply = json.load(sys.stdin)
assert reply["status"] == 200 and (reply["body"]["version"], reply["body"]["status"]) == (2, "pending"), reply
print("새 버전 v2 · 새 승인 카드", reply["body"]["approval_id"])'
[ "$(model_calls)" = "$calls_before" ] || fail "표 편집이 모델을 불렀다"
verify_plan 2
refused api POST "/artifacts/$plan/revisions" '{"base_version": 2, "channels": [{"channel": "meta", "share": 0.9}]}' | python3 -c '
import json, sys
reply = json.load(sys.stdin)
assert reply["status"] == 422 and reply["body"]["violations"][0]["kind"] == "share_sum_mismatch", reply
print("합이 1이 아닌 비중은 저장되지 않는다(422 share_sum_mismatch)")'
api POST "/approvals/$(approvals)/approve" | pick status
wait_for 30 "앞 카드를 기다리던 실행 정리" run_is "$plan_run" cancelled

say "5. lift.design → 증분 CSV 가져오기 → lift.analyze (게이트 없음)"
design_run="$(start_run lift.design '{"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2, "daily_users": 2000}')"
wait_for 180 "설계 실행 succeeded" run_is "$design_run" succeeded
check_run_owner "$design_run" performance
api GET "/artifacts/$(latest incrementality)/versions/1" | python3 -c '
import json, sys
body = json.load(sys.stdin)["body"]
design = body["data"]["design"]
assert (body["status"], design["sample_per_group"], design["days"]) == ("checked", 8155, 9), body
print("설계: 집단당 표본 %d · 기간 %d일" % (design["sample_per_group"], design["days"]))'
lift_file="$(import_csv lift_two_group $'group,users,conversions,revenue,spend\ntest,10000,1200,12000000,600000\ncontrol,10000,1000,10000000,\n' | pick evidence_id)"
analyze_run="$(start_run lift.analyze "{\"import_evidence_id\": \"$lift_file\", \"channel\": \"meta\", \"media_plan_id\": \"$plan\"}")"
wait_for 180 "증분 분석 실행 succeeded" run_is "$analyze_run" succeeded
check_run_owner "$analyze_run" performance
lift="$(latest incrementality)"
api GET "/artifacts/$lift/versions/1" | python3 -c '
import json, sys
body = json.load(sys.stdin)["body"]
result = body["data"]["two_group"]
assert (body["status"], body["effective"]) == ("checked", True), body
assert (result["incremental_conversions"], result["icpa"], result["incrementality_factor"]) == (200, 3000, 0.166667), result
assert body["data"]["interpretation"]["summary"] and not any(char.isnumeric() for char in body["data"]["interpretation"]["summary"])
print("분석: 증분 전환 %s · iCPA %s · 증분 계수 %s · 해석에 숫자 글자 없음" % (
    result["incremental_conversions"], result["icpa"], result["incrementality_factor"]))'
api GET "/inbox?project=$project" | python3 -c '
import json, sys
inbox = json.load(sys.stdin)["body"]
assert sorted(item["type"] for item in inbox["unread"]) == ["incrementality", "incrementality"], inbox["unread"]
print("인박스: 완료·안 읽음에 증분 산출물 2건(설계, 분석)")'

say "6. 증분 반영: 그 채널의 증분 계수가 측정값인 미디어 플랜 새 버전"
api GET "/projects/$project/trust" | pick unmeasured
calls_before="$(model_calls)"
api POST "/artifacts/$plan/revisions" "{\"base_version\": 2, \"apply_lift\": {\"artifact_id\": \"$lift\"}}" | python3 -c '
import json, sys
reply = json.load(sys.stdin)
assert reply["status"] == 200 and reply["body"]["version"] == 3, reply
print("새 버전 v3 · 남은 미측정 경고", [item["field"] for item in reply["body"]["warnings"] if item["kind"] == "unmeasured"])'
[ "$(model_calls)" = "$calls_before" ] || fail "증분 반영이 모델을 불렀다"
verify_plan 3
api GET "/artifacts/$plan/versions/3" | python3 -c '
import json, sys
factor = json.load(sys.stdin)["body"]["data"]["channels"][0]["assumptions"]["incrementality"]
assert (factor["value"], factor["source"]) == (0.166667, "measured") and factor["evidence_id"], factor
print("meta 의 증분 계수:", factor["value"], "(measured, 계산 기록", factor["evidence_id"] + ")")'
api POST "/approvals/$(approvals)/approve" | pick status
api GET "/projects/$project/trust" | python3 -c '
import json, sys
found = json.load(sys.stdin)["body"]["unmeasured"]
assert found == {"count": 5, "llm_guess": 4, "not_measured": 1, "plans": 1}, found
print("신뢰 지표: 미측정·추정", found["count"], "건 (추정 가정치", found["llm_guess"], "· 측정값이 아닌 증분 계수", str(found["not_measured"]) + ")")'

say "작업자에게 보인 도구"
python3 - "$log" <<'PY'
import json, sys
banned = {"terminal", "process_manage", "execute_code", "read_file", "write_file", "patch", "search_files", "delegate_task",
          "browser_navigate", "browser_click", "browser_type", "web_search", "web_extract"}
submitted = []
for raw in open(sys.argv[1], encoding="utf-8"):
    entry = json.loads(raw)
    tools = {tool["function"]["name"] for tool in entry["request"].get("tools") or []}
    if "haven_next" in tools:
        assert not (tools & banned), f"작업자에게 금지 도구가 보였다: {sorted(tools & banned)}"
        if entry["decision"].get("tool", ("",))[0] == "haven_submit":
            submitted.append(sorted(entry["decision"]["tool"][1]["result"]))
assert len(submitted) == 4, submitted  # 브리프, 전략, 미디어 플랜의 가정, 증분 분석의 해석
print("모델이 낸 결과 %d건(브리프, 전략, 가정, 해석). Hermes의 브라우저·웹·터미널·파일 도구는 보이지 않았다" % len(submitted))
PY

say "정리"
"$E2E_SCRIPTS/hermes-stop.sh"
hermes haven uninstall >/dev/null
if launchctl list 2>/dev/null | grep -i -E "hermes|haven"; then fail "launchctl 에 hermes·haven 작업이 남았다"; fi
echo
echo "e2e-mix: 통과"
