#!/usr/bin/env bash
# Haven 전용 Hermes(Path A)에 `.managed` 표식을 써서 Hermes 자가 업데이트를 막는다.
#
#   HOME=/private/tmp/hv-xxxx scripts/hermes-lock.sh
#
# Hermes는 표식을 "지금 프로세스의 HERMES_HOME"에서 찾는다. 프로필로 실행하면 그 홈이
# profiles/<이름> 이라서, 루트에만 쓰면 `hermes -p <프로필> update` 가 막히지 않는다.
# 그래서 루트와 모든 프로필 폴더에 쓴다. 이후 Haven이 만드는 프로필은 `hermes haven setup`이 쓴다.
#
# 표식이 있으면 Hermes의 설정 쓰기(`hermes config set`, `hermes plugins enable` 등)도 전부 막힌다.
# 그래서 `hermes haven setup` 을 끝낸 뒤에 이 스크립트를 돌린다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"

# 루트 표식은 맨 끝에 쓴다. Haven 앱은 루트 표식을 "런타임 준비가 끝났다"는 표시로 읽는다.
for home in "$HERMES_HOME"/profiles/*/ "$HERMES_HOME"; do
    [ -d "$home" ] || continue
    printf 'haven\n' > "${home%/}/.managed"
done
echo "haven: .managed 표식을 썼다: $HERMES_HOME 과 프로필 $(find "$HERMES_HOME/profiles" -maxdepth 2 -name .managed 2>/dev/null | wc -l | tr -d ' ')개"
