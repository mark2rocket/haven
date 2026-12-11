#!/usr/bin/env bash
# 실행 중인 게이트웨이에 Attach 해 API를 한 번 부른다(제어 소켓 → 1회용 티켓 → HTTP).
#
#   HOME=/private/tmp/hv-xxxx scripts/hermes-api.sh GET /api/plugins/haven-marketing/health
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"
exec node "$HAVEN_REPO_ROOT/desktop/src/attach-cli.js" request "$@"
