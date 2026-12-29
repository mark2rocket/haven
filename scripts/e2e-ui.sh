#!/usr/bin/env bash
# HOME=$(scripts/new-home.sh) bash scripts/e2e-ui.sh --team-video /absolute/output/directory
# 팀원별 모델(--model, --model-video <폴더>)은 OpenAI 키 프리셋을 고정 응답 주소로 바꾸므로 저장소 사본에서만 돈다.
# 작업 보드와 파이프라인(--pipeline, --pipeline-video <폴더>)은 실행 중에 플레이북 판을 바꿔 실제 실패를 만들므로 저장소 사본에서만 돈다.
# 내 파이프라인(--custom, --custom-video <폴더>)은 캡처를 사본의 docs/captures/custom 에 쓰고 정의 파일을 망가뜨리므로 저장소 사본에서만 돈다.
# CMO 검수(--review, --review-video <폴더>)는 사본의 docs/captures/review 에 캡처를 남긴다.
# 에이전트 내 지침(--agent, --agent-video <폴더>)은 격리 프로필에서 전달 실패와 외부 변경을 재현한다.
# 성과 대시보드(--dashboard, --dashboard-video <폴더>)는 사본의 docs/captures/dashboard에 캡처를 남긴다.
# 내 작업(--task, --task-video <폴더>)은 사본의 docs/captures/task에 캡처를 남긴다.
# 프로젝트 폴더(--folder, --folder-video <폴더>)는 사본의 docs/captures/folder 에 캡처를 남긴다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

# 격리 Python의 -c 인자에 줄바꿈이 있어도 실행 경로로 같은 설치를 식별한다.
if pgrep -fl hermes | awk -v runtime="$HERMES_HOME/" '
    /^[0-9]+ / && (index($2, runtime) == 1 || ($2 ~ /(^|\/)(python[.0-9]*|hermes|node)$/ && /hermes/)) { busy = 1 }
    END { exit !busy }
'; then
    fail "다른 Hermes 실행을 확인한다"
fi
# 운영자가 이미 설치해 열어 둔 데스크톱 앱(자동 시작 항목 포함)만 전후 동일할 수 있다. 새 작업이나 기존 작업의 변경은 실패한다.
launchd_guard
dashboard_ui=""
if [[ "${1:-}" = --dashboard* ]]; then
    dashboard_ui=1
    [ ! -e "$HAVEN_REPO_ROOT/.git" ] || fail "성과 화면 검증은 저장소 사본에서 돌린다"
    [ ! -e "$HAVEN_HOME" ] || fail "새 격리 HOME이 필요하다"
fi
task_ui=""
if [[ "${1:-}" = --task* ]]; then
    task_ui=1
    [ ! -e "$HAVEN_REPO_ROOT/.git" ] || fail "내 작업 화면 검증은 저장소 사본에서 돌린다"
    [ ! -e "$HAVEN_HOME" ] || fail "새 격리 HOME이 필요하다"
fi
link="$HERMES_HOME/plugins/haven-marketing"
prior="$(readlink "$link" || true)"
scratch="$(mktemp -d "$HOME/ui-XXXXXX")"
fake_pid=""
cdp_pid=""
prepared=""
save_config "$HAVEN_HOME/config/roster.yaml" "$HAVEN_HOME/config/access.json" "$HAVEN_HOME/config/connectors.json" "$HAVEN_HOME/config/settings.json"
dashboard_pid=""
cleanup() {
    if [ -n "$dashboard_pid" ]; then kill "$dashboard_pid" 2>/dev/null || true; wait "$dashboard_pid" 2>/dev/null || true; fi
    if [ -n "$task_ui$dashboard_ui" ]; then
        "$E2E_SCRIPTS/hermes-stop.sh"
        launchd_unchanged
        if pgrep -f "$HERMES_HOME/" >/dev/null; then fail "격리 게이트웨이 프로세스가 남았습니다"; fi
    else
        "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    fi
    if [ -n "$fake_pid" ]; then kill "$fake_pid" 2>/dev/null || true; wait "$fake_pid" 2>/dev/null || true; fi
    if [ -n "$cdp_pid" ]; then kill "$cdp_pid" 2>/dev/null || true; wait "$cdp_pid" 2>/dev/null || true; fi
    if [ -n "$prepared" ]; then hermes haven uninstall >/dev/null; fi
    restore_config
    if [ -n "$prior" ] && [ "$(readlink "$link")" = "$HAVEN_REPO_ROOT/plugin" ]; then
        ln -sfn "$prior" "$link"
    fi
    "$E2E_SCRIPTS/remove-temp.sh" "$scratch"
}
trap cleanup EXIT
if [[ "${1:-}" = --model* ]] && [ -e "$HAVEN_REPO_ROOT/.git" ]; then
    fail "팀원별 모델 검증은 .git 이 없는 저장소 사본에서 돌린다"
fi
if [[ "${1:-}" = --pipeline* ]] && [ -e "$HAVEN_REPO_ROOT/.git" ]; then
    fail "작업 보드와 파이프라인 검증은 .git 이 없는 저장소 사본에서 돌린다"
fi
if [[ "${1:-}" = --custom* ]] && [ -e "$HAVEN_REPO_ROOT/.git" ]; then
    fail "내 파이프라인 검증은 .git 이 없는 저장소 사본에서 돌린다"
fi
if [[ "${1:-}" = --review* ]] && [ -e "$HAVEN_REPO_ROOT/.git" ]; then
    fail "CMO 검수 화면 검증은 .git 이 없는 저장소 사본에서 돌린다"
fi
if [[ "${1:-}" = --folder* ]]; then
    [ ! -e "$HAVEN_REPO_ROOT/.git" ] || fail "프로젝트 폴더 화면 검증은 저장소 사본에서 돌린다"
    [ ! -e "$HAVEN_HOME" ] || fail "새 격리 HOME이 필요하다"
fi
if [[ "${1:-}" = --agent* ]]; then
    [ ! -e "$HAVEN_REPO_ROOT/.git" ] || fail "에이전트 지침 화면 검증은 저장소 사본에서 돌린다"
    [ ! -e "$HAVEN_HOME" ] || fail "새 격리 HOME이 필요하다"
fi
case "${1:-}" in
    --team-video) [[ "${2:-}" = /* ]] || fail "녹화 폴더의 절대 경로가 필요합니다" ;;
    --model-video) [[ "${2:-}" = /* ]] || fail "녹화 폴더의 절대 경로가 필요합니다" ;;
    --pipeline-video) [[ "${2:-}" = /* ]] || fail "녹화 폴더의 절대 경로가 필요합니다" ;;
    --review-video|--custom-video|--folder-video|--agent-video|--task-video|--dashboard-video) [[ "${2:-}" = /* ]] || fail "녹화 폴더의 절대 경로가 필요합니다" ;;
    --team|--model|--pipeline|--custom|--review|--folder|--agent|--task|--dashboard|"") ;;
    *) fail "지원하지 않는 인자입니다" ;;
esac
export PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/haven-ui"
cd "$HAVEN_REPO_ROOT/ui"
npm ci --no-fund --no-audit
npm run build
node_modules/.bin/playwright install chromium --only-shell

e2e_prepare
prepared=1
[ "$HERMES_HOME/plugins/haven-marketing" -ef "$HAVEN_REPO_ROOT/plugin" ] || fail "다른 작업 트리의 플러그인입니다"
hermes haven setup --dispatch-interval 3 >/dev/null
runner=(env)
if [ "$(uname -s)" = Darwin ]; then
    real_home="$(cd "$(eval echo "~$(id -un)")" && pwd -P)"
    make_real_account_guard "$scratch"
    # 중단 검사 중 대시보드가 게이트웨이를 launchd 작업으로 다시 띄우지 못하게 한다.
    printf '\n(deny process-exec (literal "/bin/launchctl"))\n' >>"$guard"
    runner=(/usr/bin/sandbox-exec -f "$guard")
    if "${runner[@]}" /bin/launchctl list >/dev/null 2>&1; then fail "launchctl 차단 실패"; fi
fi
if [[ "${1:-}" = --model* ]]; then
    # 사본의 프리셋만 고친다. 추적 중인 저장소의 파일과 캡처는 바뀌지 않는다.
    python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$scratch/model.port" --log "$scratch/model.log" \
        --model gpt-5.6-sol --model gpt-5.6-luna --model gpt-5.6-terra --reject-model gpt-5.6-terra &
    fake_pid=$!
    wait_for 10 "고정 응답 모델" test -s "$scratch/model.port"
    url="http://127.0.0.1:$(cat "$scratch/model.port")/v1"
    python3 - "$url" "$HAVEN_REPO_ROOT/desktop/src/key-presets.json" <<'PY'
import json, sys
rows = json.load(open(sys.argv[2], encoding="utf-8"))
next(p for p in rows if p["id"] == "openai")["baseUrl"] = sys.argv[1]
open(sys.argv[2], "w", encoding="utf-8").write(json.dumps(rows, ensure_ascii=False))
PY
    "$E2E_SCRIPTS/hermes-lock.sh" >/dev/null
    HAVEN_MODEL_BASE_URL="$url" HAVEN_MODEL_API_KEY=local-only HAVEN_MODEL_NAME=gpt-5.6-sol "$E2E_SCRIPTS/hermes-model.sh" >/dev/null
    "${runner[@]}" bash "$E2E_SCRIPTS/hermes-start.sh" >/dev/null
    require_gateway
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-team-models.mjs "$E2E_SCRIPTS/hermes-model.sh" "$url" "${2:-}"
    grep -q '"model": "gpt-5.6-terra"' "$scratch/model.log" || fail "거부 모델의 시험 호출이 없다"
    find "${HERMES_HOME:?}" -maxdepth 3 -name .managed -not -path "$HERMES_INSTALL_DIR/*" -delete
    cleanup
    trap - EXIT
    [ "$(launchd_state)" = "$launchd_before" ] || fail "launchctl의 Hermes·Haven 작업이 바뀌었습니다"
    echo 'e2e-ui: 팀원별 모델 통과'
    exit 0
fi
mkdir -p "$scratch/scripts" "$scratch/evals"
cp "$E2E_SCRIPTS/fake-llm.py" "$scratch/scripts/"
cp "$HAVEN_REPO_ROOT/evals/judge-fixtures.json" "$scratch/evals/"
if [[ "${1:-}" = --pipeline* ]]; then export E2E_PIPELINE_PROJECT=autumn; fi
if [[ "${1:-}" = --custom* ]]; then export E2E_PIPELINE_PROJECT=launch; fi
if [[ "${1:-}" = --review* ]]; then
    export E2E_PIPELINE_PROJECT=autumn
    # 시간 초과를 실제로 기다린다. 격리된 설정은 종료할 때 복원한다.
    python3 - "$HAVEN_HOME/config/settings.json" <<'PYTHON'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
settings["review_seconds"] = 60
path.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
PYTHON
fi
model_log="$scratch/model.log"
if [ -n "$dashboard_ui" ]; then
    export E2E_DASHBOARD_PROJECT=winter
    model_log=/dev/null
fi
if [ -n "$task_ui" ]; then
    export E2E_TASK_PROJECT=weekly
    model_log=/dev/null
fi
python3 "$scratch/scripts/fake-llm.py" --port-file "$scratch/model.port" --log "$model_log" --hang-flag "$scratch/hang" --review-plan "$scratch/review.plan" &
fake_pid=$!
wait_for 10 "고정 응답 공급자" test -s "$scratch/model.port"
uv run --quiet --no-project --with "$(grep '^websockets' "$HAVEN_REPO_ROOT/plugin/tests/requirements.txt")" \
    python "$E2E_SCRIPTS/fake-cdp.py" --port-file "$scratch/cdp.port" --html-dir "$HAVEN_REPO_ROOT/evals/pages" \
    --origin http://research.haven-evals.example --log "$scratch/cdp.log" &
cdp_pid=$!
wait_for 120 "고정 페이지 공급자" test -s "$scratch/cdp.port"
for profile in haven-cmo haven-content haven-researcher haven-performance; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$scratch/model.port")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
"${runner[@]}" bash "$E2E_SCRIPTS/hermes-start.sh" >/dev/null
require_gateway
if [ -n "$dashboard_ui" ]; then
    set_team_mode
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-performance.mjs "${2:-}"
    cleanup
    trap - EXIT
    launchd_unchanged
    echo 'e2e-ui: 성과 대시보드와 성과 요약 통과'
    exit 0
fi
if [ -n "$task_ui" ]; then
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-task.mjs "$scratch/hang" "${2:-}"
    cleanup
    trap - EXIT
    launchd_unchanged
    echo 'e2e-ui: 내 작업 화면 통과'
    exit 0
fi
if [[ "${1:-}" = --agent* ]]; then
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-agent.mjs "${2:-}"
    cleanup
    trap - EXIT
    launchd_unchanged
    echo 'e2e-ui: 에이전트 내 지침과 모델 화면 통과'
    exit 0
fi
if [[ "${1:-}" = --folder* ]]; then
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-folder.mjs "${2:-}"
    cleanup
    trap - EXIT
    launchd_unchanged
    echo 'e2e-ui: 프로젝트 폴더 화면 통과'
    exit 0
fi
if [[ "${1:-}" = --review* ]]; then
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-review.mjs "$scratch/review.plan" "$scratch/hang" "${2:-}"
    cleanup
    trap - EXIT
    launchd_unchanged
    echo 'e2e-ui: CMO 검수 화면 통과'
    exit 0
fi
if [ "${1:-}" = --team ]; then
    # 설치 전부터 있던 사용자 로스터와 직접 대화를 같은 HOME에서 다시 연다.
    api POST /projects '{"slug":"prior","name":"이전 프로젝트"}' >/dev/null
    api POST /agents/researcher/clone '{"id":"analyst","name":"시장 분석가"}' | pick name | grep -x '시장 분석가'
    node "$E2E_SCRIPTS/e2e-chat.js" haven-researcher 'HAVEN_SAY 이전 조사입니다.' --link prior >"$scratch/prior.json"
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
    cp "$HAVEN_HOME/config/roster.yaml" "$scratch/prior.yaml"
    for name in CMO 리서처 퍼포먼스 콘텐츠; do grep -q "name: $name$" "$scratch/prior.yaml"; done
    "${runner[@]}" bash "$E2E_SCRIPTS/hermes-start.sh" >/dev/null
    require_gateway
fi
if [[ "${1:-}" = --pipeline* ]]; then
    pipe() { TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-pipeline.mjs "$1" "$scratch/hang" "$(cat "$scratch/cdp.port")" "${2:-}"; }
    pipe flow "${2:-}"
    say "실패: 승인 대기 중에 플레이북 판이 바뀐 브리프는 멈춘 열에 남는다"
    failing="$(api POST /runs '{"project":"autumn","playbook":"brief.create","args":{"request":"판이 바뀌는 브리프"}}' | pick run_id)"
    wait_for 120 "두 번째 브리프의 승인 대기" run_is "$failing" waiting_human
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
    python3 - "$HAVEN_REPO_ROOT/plugin/haven_marketing/playbooks/catalog.json" <<'PY'
import json, sys
catalog = json.load(open(sys.argv[1], encoding="utf-8"))
book = next(item for item in catalog["playbooks"] if item["id"] == "brief.create")
book["version"] += "-e2e"
open(sys.argv[1], "w", encoding="utf-8").write(json.dumps(catalog, ensure_ascii=False))
PY
    "${runner[@]}" bash "$E2E_SCRIPTS/hermes-start.sh" >/dev/null
    require_gateway
    api POST "/approvals/$(api GET "/runs/$failing" | pick reason.approval_ids.0)/approve" >/dev/null
    wait_for 30 "판이 바뀐 브리프의 실패" run_is "$failing" failed
    printf '{' >"$HAVEN_HOME/config/pipelines/media.json"  # 손상된 내 지침: 그 파이프라인만 고칠 수 없다
    pipe failed "${2:-}"
    cleanup
    trap - EXIT
    [ "$(launchd_state)" = "$launchd_before" ] || fail "launchctl의 Hermes·Haven 작업이 바뀌었습니다"
    echo 'e2e-ui: 작업 보드와 파이프라인 통과'
    exit 0
fi
if [[ "${1:-}" = --custom* ]]; then
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-custom.mjs "$scratch/hang" "$scratch/model.log" "${2:-}"
    cleanup
    trap - EXIT
    [ "$(launchd_state)" = "$launchd_before" ] || fail "launchctl의 Hermes·Haven 작업이 바뀌었습니다"
    echo 'e2e-ui: 내 파이프라인 통과'
    exit 0
fi
if [ -n "${1:-}" ]; then
    TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-team-flow.mjs "$HERMES_BIN" "${2:-}"
    cleanup
    trap - EXIT
    [ "$(launchd_state)" = "$launchd_before" ] || fail "launchctl의 Hermes·Haven 작업이 바뀌었습니다"
    echo 'e2e-ui: 팀 흐름과 걸러 보기 통과'
    exit 0
fi
port="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
"${runner[@]}" "$HERMES_BIN" dashboard --no-open --skip-build --host 127.0.0.1 --port "$port" >"$scratch/dashboard.log" 2>&1 &
dashboard_pid=$!
wait_for 60 "Hermes 대시보드" curl --fail --silent "http://127.0.0.1:$port/"
require_gateway
TMPDIR="$scratch" CFFIXED_USER_HOME="$HOME" "${runner[@]}" node test/real-dashboard.mjs "$port" "$scratch" "$HERMES_BIN"
cleanup
trap - EXIT
launchd_after="$(launchd_state)"
[ "$launchd_after" = "$launchd_before" ] || fail "launchctl의 Hermes·Haven 작업이 바뀌었습니다"
echo 'e2e-ui: 팀 M1~M4와 1인 콘텐츠 기획까지 통과'
