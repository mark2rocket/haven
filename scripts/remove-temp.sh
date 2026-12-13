#!/usr/bin/env bash
# 임시 경로만 지운다: scripts/remove-temp.sh <경로>...
#
# 받는 것은 격리 HOME(scripts/new-home.sh 가 만든 /private/tmp/hv-xxxxxx, 리눅스는 /tmp/hv-xxxxxx)과 그 아래,
# 그리고 이 저장소의 빌드 산출물(desktop/dist)뿐이다. 그 밖의 경로(실제 HOME 포함)는 하나도 지우지 않고 실패한다.
# 스크립트에서 변수에 든 폴더를 지울 때는 `rm -rf` 를 직접 쓰지 않고 이것을 부른다.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

for target in "$@"; do
    case "$target" in
        *..*) echo "remove-temp: 경로에 .. 이 있어 지우지 않는다: $target" >&2; exit 1 ;;
    esac
    case "$target" in
        /private/tmp/hv-??????|/private/tmp/hv-??????/?*|/tmp/hv-??????|/tmp/hv-??????/?*|"$root/desktop/dist") ;;
        *) echo "remove-temp: 임시 경로가 아니라 지우지 않는다: $target" >&2; exit 1 ;;
    esac
done
for target in "$@"; do
    rm -rf "${target:?}"
done
