#!/usr/bin/env bash
# Haven 앱(Path A)을 지우기 전에 돌린다(부록 A의 제거 절차).
#
#   scripts/haven-uninstall.sh
#
# 하는 일: 게이트웨이를 내리고, `hermes haven uninstall` 로 Haven이 Hermes에 쓴 것을 되돌리고,
# 로그인 자동 시작 파일과 앱 환경설정 파일을 지운다. launchctl 은 부르지 않는다(자동 시작은 파일만 있다).
# 남기는 것: ~/.haven 의 워크스페이스·설정(사용자 데이터)과 런타임 폴더(넣은 모델 키 포함). 다 지우려면 그 뒤에 ~/.haven 을 직접 지운다.
set -euo pipefail
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$scripts/hermes-env.sh"

"$scripts/hermes-stop.sh"
if [ -x "$HERMES_BIN" ] && [ -f "$HAVEN_HOME/state.json" ]; then
    "$HERMES_BIN" haven uninstall
fi
login_item="$HOME/Library/LaunchAgents/com.haven.desktop.login.plist"
preferences="$HOME/Library/Preferences/com.haven.desktop.plist"
for file in "$login_item" "$preferences"; do
    if [ -f "$file" ]; then
        rm -f "${file:?}"
        echo "haven: 지웠다: $file"
    fi
done
echo "haven: 제거 준비 끝. 남은 것: $HAVEN_HOME (워크스페이스·설정·런타임. 런타임의 설정 파일에는 넣은 모델 키가 그대로 있다: 이 폴더를 지우면 함께 없어진다)"
