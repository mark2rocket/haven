#!/usr/bin/env bash
# 격리 HOME의 Hermes 게이트웨이를 띄우고 준비될 때까지 기다린다.
#
#   HOME=/private/tmp/hv-xxxx scripts/hermes-start.sh            # 기본 프로필
#   HOME=/private/tmp/hv-xxxx scripts/hermes-start.sh haven-cmo  # 프로필 게이트웨이
#   HOME=/private/tmp/hv-xxxx scripts/hermes-start.sh --no-wait  # 띄우기만 한다(Haven 앱이 직접 기다린다)
#
# `gateway run`(포그라운드)을 백그라운드 자식으로 띄운다. `gateway ensure`·`gateway install`은
# 사용자의 launchd 영역에 작업을 등록하므로 격리 실행에서는 쓰지 않는다.
# 포트는 Hermes가 고른다. 주소는 제어 소켓에서 읽는다(scripts/hermes-api.sh).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"

wait=1
if [ "${1:-}" = "--no-wait" ]; then
    wait=0
    shift
fi
profile="${1:-}"
home="$HERMES_HOME"
[ -z "$profile" ] || home="$HERMES_HOME/profiles/$profile"
[ -d "$home" ] || { echo "haven: 홈이 없다: $home" >&2; exit 1; }

if [ "$wait" = 1 ] && HERMES_HOME="$home" node "$HAVEN_REPO_ROOT/desktop/src/attach-cli.js" identify >/dev/null 2>&1; then
    echo "haven: 게이트웨이가 이미 떠 있다: $home"
    exit 0
fi

mkdir -p "$home/logs"
# 공급자 오류 원문이 표준 오류로도 나오므로 잠긴 설치에서는 별도 사본을 남기지 않는다.
output="$home/logs/haven-gateway.out"
if [ -f "$home/.managed" ] && [ "$(cat "$home/.managed")" = haven ]; then
    output=/dev/null
fi
# --no-wait이면 앱이 종료 코드와 제어 소켓 시간 초과를 기록한다.
gateway_failed() {
    if [ "$wait" = 1 ] && [ "$output" = /dev/null ]; then
        HERMES_HOME="$home" node "$HAVEN_REPO_ROOT/desktop/src/diagnostics.js" "$1" >/dev/null 2>&1 || true
    fi
    echo "haven: 게이트웨이 기동 실패 ($1)" >&2
}
[ -f "$HERMES_BIN" ] || { gateway_failed 127; exit 127; }
[ -x "$HERMES_BIN" ] || { gateway_failed 126; exit 126; }
HERMES_HOME="$home" nohup "$HERMES_BIN" gateway run >>"$output" 2>&1 &
pid=$!
[ "$wait" = 1 ] || exit 0

for _ in $(seq 1 60); do
    if identity="$(HERMES_HOME="$home" node "$HAVEN_REPO_ROOT/desktop/src/attach-cli.js" identify 2>/dev/null)"; then
        echo "haven: 게이트웨이 준비됨: $home"
        echo "$identity"
        exit 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
        code=0
        wait "$pid" || code=$?
        gateway_failed "$code"
        exit 1
    fi
    sleep 1
done
gateway_failed timeout
exit 1
