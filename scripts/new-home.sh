#!/usr/bin/env bash
# 격리 실행용 짧은 임시 HOME을 만들고 그 경로를 출력한다.
# 짧아야 하는 이유: macOS 유닉스 소켓 경로 한도(104바이트).
set -euo pipefail
base=/tmp
[ -d /private/tmp ] && base=/private/tmp   # macOS: 심볼릭 링크가 풀린 경로
mktemp -d "$base/hv-XXXXXX"
