#!/usr/bin/env bash
# HOME=/private/tmp/hv-xxxxxx bash scripts/e2e-ui.sh
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

scratch="$(mktemp -d "$HOME/ui-XXXXXX")"
fake_pid=""
dashboard_pid=""
cleanup() {
    if [ -n "$dashboard_pid" ]; then kill "$dashboard_pid" 2>/dev/null || true; wait "$dashboard_pid" 2>/dev/null || true; fi
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    if [ -n "$fake_pid" ]; then kill "$fake_pid" 2>/dev/null || true; wait "$fake_pid" 2>/dev/null || true; fi
    "$E2E_SCRIPTS/remove-temp.sh" "$scratch"
}
trap cleanup EXIT
export PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/haven-ui"
cd "$HAVEN_REPO_ROOT/ui"
npm ci --no-fund --no-audit
npm run build
node_modules/.bin/playwright install chromium --only-shell

e2e_prepare
hermes haven setup --dispatch-interval 3 >/dev/null
mkdir -p "$scratch/scripts" "$scratch/evals"
cp "$E2E_SCRIPTS/fake-llm.py" "$scratch/scripts/"
cp "$HAVEN_REPO_ROOT/evals/judge-fixtures.json" "$scratch/evals/"
python3 "$scratch/scripts/fake-llm.py" --port-file "$scratch/model.port" --log "$scratch/model.log" &
fake_pid=$!
wait_for 10 "고정 응답 공급자" test -s "$scratch/model.port"
for profile in haven-cmo haven-producer; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$scratch/model.port")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
"$E2E_SCRIPTS/hermes-start.sh" >/dev/null
require_gateway
port="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
"$HERMES_BIN" dashboard --no-open --skip-build --host 127.0.0.1 --port "$port" >"$scratch/dashboard.log" 2>&1 &
dashboard_pid=$!
wait_for 60 "Hermes 대시보드" curl --fail --silent "http://127.0.0.1:$port/"
node test/real-dashboard.mjs "$port" "$scratch" "$HERMES_BIN"
cleanup
trap - EXIT
if command -v launchctl >/dev/null && launchctl list | grep -i -E "hermes|haven"; then fail "launchctl에 남은 작업이 있습니다"; fi
echo 'e2e-ui: 통과'
