#!/usr/bin/env bash
# 고정판 설치에만 네트워크가 필요하다. 인증 서버는 Hermes가 지원하는 MiniMax·Nous 주소로 바꾼다.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
sandbox="$(scripts/new-home.sh)"
export HOME="$sandbox" TMPDIR="$sandbox"
unset HAVEN_ALLOW_REAL_HOME HAVEN_USER_HERMES HAVEN_TEST_PIN_COMMIT HAVEN_TEST_PIN_VERSION HAVEN_TEST_PIN_BRANCH
. scripts/e2e-lib.sh
cleanup() {
    scripts/hermes-stop.sh >/dev/null
    scripts/remove-temp.sh "$sandbox"
}
trap cleanup EXIT
say "새 전용 설치와 잠금"
scripts/haven-bootstrap.sh >"$sandbox/install.log"
test "$(cat "$HERMES_HOME/.managed")" = haven
test "$(readlink "$HERMES_HOME/plugins/haven-marketing")" = "$PWD/plugin"
export HTTPS_PROXY=http://127.0.0.1:1 HTTP_PROXY=http://127.0.0.1:1 NO_PROXY=127.0.0.1,localhost
node scripts/e2e-signin.js
echo "e2e-signin: 통과"
