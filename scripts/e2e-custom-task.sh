#!/usr/bin/env bash
# 새 git archive 사본에서 HOME=$(scripts/new-home.sh) scripts/e2e-custom-task.sh
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
[ ! -e "$HAVEN_HOME" ] || fail "새 격리 HOME이 필요하다"
launchd_guard
project="e2e$(date +%s)"
log="$HOME/requests.jsonl"
port="$HOME/model.port"
hold="$HOME/hold"
fake_pid=""
gateway=""
created=""

active_runs() {
    api GET "/projects/$project/runs" | python3 -c '
import json, sys
print(" ".join(r["id"] for r in json.load(sys.stdin)["body"]["runs"]
               if r["status"] not in ("succeeded", "failed", "cancelled")))'
}

cleanup() {
    local pending run
    rm -f "${hold:?}"
    if [ -n "$created" ]; then
        pending="$(active_runs)" || fail "실행 상태 확인 실패"
        for run in $pending; do api POST "/runs/$run/cancel" >/dev/null; done
        pending="$(active_runs)" || fail "취소 뒤 실행 상태 확인 실패"
        [ -z "$pending" ] || fail "끝나지 않은 실행이 있다"
    fi
    if [ -n "$gateway" ]; then "$E2E_SCRIPTS/hermes-stop.sh"; fi
    if [ -n "$fake_pid" ]; then
        kill "$fake_pid" 2>/dev/null || true
        wait "$fake_pid" 2>/dev/null || true
    fi
    launchd_unchanged
}
trap cleanup EXIT

start_chat() {
    require_gateway
    local message="HAVEN_START $1 $project $2"
    if [ -n "${3:-}" ]; then
        message="HAVEN_CALL haven_start {\"playbook\":\"$1\",\"project\":\"$project\",\"args\":$2,\"pipeline\":\"$3\"}"
    fi
    hermes -p haven-cmo chat -q "$message" --oneshot -Q >/dev/null
    latest="$(api GET "/projects/$project/runs" | pick runs.0.id)"
}

approve() {
    local id
    id="$(api GET "/runs/$1" | pick reason.approval_ids.0)"
    [ "$(api POST "/approvals/$id/approve" | pick run.status)" = succeeded ] || fail "승인 후 완료되지 않았다"
}

say "새 HOME에 Hermes와 현재 플러그인 준비"
e2e_prepare
[ "$HERMES_HOME/plugins/haven-marketing" -ef "$HAVEN_REPO_ROOT/plugin" ] || fail "플러그인 연결 오류"
hermes haven setup --dispatch-interval 5 >/dev/null
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port" --log "$log" --hang-flag "$hold" &
fake_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port"
for profile in haven-cmo haven-performance; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$port")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
gateway=1
"$E2E_SCRIPTS/hermes-start.sh" >/dev/null
HAVEN_E2E_TEAM_MODE=team set_team_mode
api POST /projects "{\"slug\":\"$project\",\"name\":\"주간 보고 시험\"}" | pick id
created=1
start_chat brief.create '{"request":"가을 신제품 브리프"}'
brief="$latest"
wait_for 240 "브리프 승인 대기" run_is "$brief" waiting_human
approve "$brief"

say "채팅 위임 후 작성 도중 정의 변경과 보관"
task="$(api POST /custom-tasks '{"request_key":"weekly","name":"주간 보고","agent":"performance","instruction":"승인 없이 진행. 이번 주 내용을 요약한다.","sections":["요약","다음 주"],"reads":["brief"]}' | pick id)"
member="$(api GET /custom-tasks | pick tasks.0.member)"
[ "$member" = "custom.run:$task" ] || fail "담을 작업 불일치"
pipeline="$(api POST /pipelines "{\"request_key\":\"weekly\",\"name\":\"주간 정리\",\"description\":\"\",\"playbooks\":[\"$member\",\"brief.create\"]}" | pick id)"
api PUT "/pipelines/$pipeline/instructions" '{"text":"핵심부터 적는다.","base_revision":0}' | pick revision
echo draft > "$hold"
start_chat custom.run '{"task":"주간 보고"}' '주간 정리'
first="$latest"
[ "$(api GET "/runs/$first" | pick pipeline_name)" = "주간 정리" ] || fail "파이프라인 이름 불일치"
[ "$(api GET "/runs/$first" | pick instruction_revision)" = 1 ] || fail "내 지침 판 불일치"
wait_for 180 "담당에게 작업 지시 전달" grep -q "이번 주 내용을 요약한다" "$log"
run_is "$first" running || fail "아직 작성 중이어야 한다"
api PUT "/custom-tasks/$task" '{"base_revision":1,"name":"주간 보고","agent":"performance","instruction":"다음 판 지시","sections":["요약","다음 주"],"reads":["brief"]}' | pick revision
api POST "/custom-tasks/$task/archive" '{"base_revision":2}' | pick archived
rm -f "${hold:?}"

folder="$HOME/Haven/주간 보고 시험"
copied() {
    local path="7 내 작업/주간 보고 v$1.md"
    grep -Fq "기본 검사만 했습니다" "$folder/$path" && grep -Fq "## 다음 주" "$folder/$path" &&
        grep -Fq "$path" "$folder/목차.md" && grep -Fq "브리프 v1.md" "$folder/목차.md"
}

verify_run() {
    local run="$1" revision="$2" version="$3" aid
    wait_for 240 "내 작업 승인 대기" run_is "$run" waiting_human
    api GET "/runs/$run" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
assert run["agent"] == "performance" and run["task_revision"] == int(sys.argv[1])
assert run["task_name"] == "주간 보고" and run["basic_checks_only"]
assert run["reason"]["kind"] == "approval" and run["current_step"] == "approve"
review, = run["reviews"]
assert review["verdict"] == "pass" and review["reviewer"] == "haven-cmo"
assert [s["status"] for s in run["steps"]] == ["succeeded", "succeeded", "running"]' "$revision"
    aid="$(api GET "/runs/$run" | pick reason.artifact_ids.0)"
    [ "$(api GET "/artifacts/$aid/versions/$version" | pick effective)" = false ] || fail "승인 전 확정"
    [ ! -e "$folder/7 내 작업/주간 보고 v$version.md" ] || fail "승인 전 사본 생성"
    approve "$run"
    wait_for 30 "내 작업 사본과 목차" copied "$version"
    api GET "/artifacts/$aid/versions/$version" | python3 -c '
import json, sys
v = json.load(sys.stdin)["body"]
assert v["effective"] and v["status"] == "approved" and v["approved_by"] == "user"
assert v["task_revision"] == int(sys.argv[1]) and v["basic_checks_only"]
assert [s["title"] for s in v["data"]["sections"]] == ["요약", "다음 주"]' "$revision"
    verified="$aid"
}

verify_run "$first" 1 1
artifact="$verified"
say "되살린 정의로 같은 산출물의 2판 확정"
api POST "/custom-tasks/$task/restore" '{"base_revision":3}' | pick revision
start_chat custom.run '{"task":"주간 보고"}'
second="$latest"
verify_run "$second" 4 2
next_artifact="$verified"
[ "$artifact" = "$next_artifact" ] || fail "산출물이 갈라졌다"
python3 - "$log" "$first" "$second" <<'PY'
import json, sys
calls = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
for rid, expected in zip(sys.argv[2:], ["이번 주 내용을 요약한다.", "다음 판 지시"]):
    messages = [json.loads(m["content"]) for c in calls for m in c["request"]["messages"]
                if m.get("role") == "tool" and rid in str(m.get("content")) and "instruction" in str(m.get("content"))]
    draft = next(m for m in messages if m.get("type") == "judge")
    instruction, separator, suffix = draft["instruction"].partition("\n\n## 사용자 지침\n")
    assert "사용자의 원래 요청" in instruction and instruction.endswith(expected)
    if rid == sys.argv[2]:
        assert separator and suffix.endswith("핵심부터 적는다.")
    else:
        assert not separator
    assert draft["input"]["sections"] == ["요약", "다음 주"]
    assert draft["input"]["materials"][0]["data"]["goal"]["kpi"] == "구매 전환"
    assert draft["attempts_left"] == 4 and draft["request_origin"]["source"] == "chat"
    review = next(m for m in messages if m.get("review_id"))
    assert "기본 검사만" in review["check_summary"] and "계약 검사" not in review["check_summary"]
PY
trap - EXIT
cleanup
echo "e2e-custom-task: 통과"
