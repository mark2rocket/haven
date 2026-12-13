#!/usr/bin/env bash
# Haven 전용 Hermes(Path A)에 샘플 프로젝트를 넣는다. Haven 앱이 샘플이 아직 없을 때 켤 때마다 한 번 부른다.
#
#   scripts/hermes-sample.sh         # 만든다. 이미 넣었거나 넣지 않기로 했으면 아무것도 하지 않는다. 못 만들면 사유 한 줄(✗)과 종료 코드 1
#   scripts/hermes-sample.sh skip    # 만들지 않고, 앞으로도 넣지 않기로 적는다("샘플 없이 계속")
#
# 게이트웨이가 떠 있어도 된다(내리지 않는다). 만드는 일과 표식은 `hermes haven sample` 이 한다(부록 A).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"

if [ "${1:-}" = skip ]; then
    exec "$HERMES_BIN" haven sample --skip
fi
exec "$HERMES_BIN" haven sample
