#!/usr/bin/env bash
# Haven 전용 Hermes(Path A)의 모델 연결을 쓰거나 읽는다. Haven 앱의 "AI 계정"이 부른다.
#
#   HAVEN_MODEL_BASE_URL=… HAVEN_MODEL_NAME=… HAVEN_MODEL_API_KEY=… scripts/hermes-model.sh   # 확인하고 쓴다
#   scripts/hermes-model.sh status                                                           # 지금 연결(JSON, 키는 있는지만)
#
# 값은 환경 변수로 받는다: 키가 명령 인자(프로세스 목록)에 남지 않는다. 쓰는 일은 `hermes haven model` 이 한다(부록 A).
# 쓴 뒤 새 연결은 새로 뜨는 세션부터 쓰인다. 앱은 이어서 게이트웨이를 다시 띄운다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"

case "${1:-}" in
    key-models) exec "$HERMES_BIN" haven model --key-models ;;
    status) exec "$HERMES_BIN" haven model --status ;;
    begin) exec "$HERMES_BIN" haven model --begin "${HAVEN_MODEL_PROVIDER:?}" ;;
    cancel) exec "$HERMES_BIN" haven model --cancel-login "${HAVEN_MODEL_PROVIDER:?}" ;;
    subscribe) exec "$HERMES_BIN" haven model --provider "${HAVEN_MODEL_PROVIDER:?}" ;;
    disconnect) exec "$HERMES_BIN" haven model --disconnect ;;
    "") exec "$HERMES_BIN" haven model ${HAVEN_MODEL_NO_CHECK:+--no-check} ;;
    *) exit 2 ;;
esac
