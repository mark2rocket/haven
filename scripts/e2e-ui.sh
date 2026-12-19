#!/usr/bin/env bash
# HOME=$(scripts/new-home.sh) bash scripts/e2e-ui.sh --team-video /absolute/output/directory
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

# 격리 Python의 -c 인자에 줄바꿈이 있어도 실행 경로로 같은 설치를 식별한다.
if pgrep -fl hermes | awk -v runtime="$HERMES_HOME/" '
    /^[0-9]+ / && (index($2, runtime) == 1 || ($2 ~ /(^|\/)(python[.0-9]*|hermes|node)$/ && /hermes/)) { busy = 1 }
    END { exit !busy }
'; then
    fail "다른 Hermes 실행을 확인한다"
fi
# 운영자가 이미 열어 둔 데스크톱 앱만 전후 동일할 수 있다. 새 작업이나 기존 작업의 변경은 실패한다.
launchd_state() {
    if command -v launchctl >/dev/null; then
        launchctl list | awk 'tolower($0) ~ /hermes|haven/'
    fi
}
launchd_before="$(launchd_state)"
if printf '%s\n' "$launchd_before" | grep -Ev '^[[:space:]]*$|[[:space:]]application[.]com[.]haven[.]desktop[.][0-9]+[.][0-9]+$' >/dev/null; then
    fail "기존 Hermes 또는 Haven 작업을 확인한다"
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
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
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
case "${1:-}" in
    --team-video) [[ "${2:-}" = /* ]] || fail "녹화 폴더의 절대 경로가 필요합니다" ;;
    --team|"") ;;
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
mkdir -p "$scratch/scripts" "$scratch/evals"
cp "$E2E_SCRIPTS/fake-llm.py" "$scratch/scripts/"
cp "$HAVEN_REPO_ROOT/evals/judge-fixtures.json" "$scratch/evals/"
python3 "$scratch/scripts/fake-llm.py" --port-file "$scratch/model.port" --log "$scratch/model.log" --hang-flag "$scratch/hang" &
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
runner=(env)
if [ "$(uname -s)" = Darwin ]; then
    real_home="$(cd "$(eval echo "~$(id -un)")" && pwd -P)"
    make_real_account_guard "$scratch"
    # 중단 검사 중 대시보드가 게이트웨이를 launchd 작업으로 다시 띄우지 못하게 한다.
    printf '\n(deny process-exec (literal "/bin/launchctl"))\n' >>"$guard"
    runner=(/usr/bin/sandbox-exec -f "$guard")
    if "${runner[@]}" /bin/launchctl list >/dev/null 2>&1; then fail "launchctl 차단 실패"; fi
fi
"${runner[@]}" bash "$E2E_SCRIPTS/hermes-start.sh" >/dev/null
require_gateway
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
