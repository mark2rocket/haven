#!/usr/bin/env bash
# 완료선 c1: 격리 HOME에 고정 커밋 Hermes를 깔고 띄운 뒤 haven-marketing 플러그인 API가 응답하는지 본다.
#
#   HOME=$(scripts/new-home.sh) scripts/e2e-install.sh
#
# Path A의 실제 순서(scripts/haven-bootstrap.sh)를 그대로 탄다. 첫 실행은 내려받기 때문에 수 분 걸린다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
trap '"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true' EXIT

say "런타임 준비 (설치 → 플러그인 → setup → 잠금)"
"$E2E_SCRIPTS/haven-bootstrap.sh"

say "고정 커밋 확인"
installed="$(git -C "$HERMES_INSTALL_DIR" rev-parse HEAD)"
[ "$installed" = "$HERMES_PIN_COMMIT" ] || fail "설치된 커밋이 다르다: $installed"
hermes --version | head -1

say ".managed 가 hermes update 를 막는다 (루트와 프로필 경로 모두)"
hermes update 2>&1 | tee /dev/stderr | grep -q "managed by haven" || fail "루트 update 가 막히지 않았다"
hermes -p haven-cmo update 2>&1 | grep -q "managed by haven" || fail "프로필 경로의 update 가 막히지 않았다"
[ "$(git -C "$HERMES_INSTALL_DIR" rev-parse HEAD)" = "$HERMES_PIN_COMMIT" ] || fail "커밋이 움직였다"

say "게이트웨이 기동"
"$E2E_SCRIPTS/hermes-start.sh" | head -1

say "플러그인 API 호출 (제어 소켓 → 1회용 티켓 → GET /api/plugins/haven-marketing/health)"
reply="$("$E2E_SCRIPTS/hermes-api.sh" GET /api/plugins/haven-marketing/health)"
echo "$reply"
echo "$reply" | python3 -c '
import json, sys
reply = json.load(sys.stdin)
body = reply["body"]
assert reply["status"] == 200, reply
assert body["ok"] is True and body["plugin"] == "haven-marketing", body
assert body["hermes"]["commit"] == sys.argv[1], body
' "$HERMES_PIN_COMMIT" || fail "health 응답이 기대와 다르다"

say "티켓 없는 요청은 거부된다"
origin="$(node "$HAVEN_REPO_ROOT/desktop/src/attach-cli.js" identify | python3 -c 'import json,sys; print(json.load(sys.stdin)["api_origin"])')"
code="$(curl -s -o /dev/null -w '%{http_code}' "$origin/api/plugins/haven-marketing/health")"
echo "HTTP $code"
[ "$code" = 401 ] || fail "인증 없는 요청이 401이 아니다: $code"

say "Haven 페이지 파일이 서빙된다"
code="$(curl -s -o /dev/null -w '%{http_code}' "$origin/dashboard-plugins/haven-marketing/dist/haven.html")"
echo "haven.html HTTP $code"
[ "$code" = 200 ] || fail "Haven 페이지가 서빙되지 않는다: $code"
icon="$(curl -s -o /dev/null -w '%{http_code} %{content_type}' "$origin/dashboard-plugins/haven-marketing/dist/haven-icon.svg")"
echo "haven-icon.svg $icon"
[[ "$icon" = "200 image/svg+xml"* ]] || fail "파비콘이 그림으로 서빙되지 않는다: $icon"

say "게이트웨이 종료"
"$E2E_SCRIPTS/hermes-stop.sh"
echo
echo "e2e-install: 통과 (c1)"
