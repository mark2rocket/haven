#!/usr/bin/env bash
# Haven 전용 런타임을 준비한다(Path A의 첫 실행). Haven 앱이 이 스크립트를 부른다.
#
#   HOME=/private/tmp/hv-xxxx scripts/haven-bootstrap.sh
#
# 순서가 중요하다.
#   1. 고정 커밋의 Hermes를 ~/.haven/runtime 에 설치한다.
#   2. 플러그인을 런타임에 연결하고 켠다(앱 묶음의 플러그인은 ~/.haven/plugin 으로 복사한 것을 잇는다). (`hermes haven` 명령은 플러그인이 켜진 뒤에야 생긴다.)
#   3. `hermes haven setup` 으로 프로필 4개와 설정을 만든다.
#   4. `hermes haven doctor` 로 점검한다.
#   5. `.managed` 표식을 쓴다. 표식은 Hermes의 설정 쓰기를 전부 막으므로 맨 끝이다.
#      Haven 앱은 루트 표식이 있어야 준비가 끝난 것으로 본다. 도중에 실패하면 표식이 없어 다음 실행이 이어서 한다.
# 여러 번 돌려도 된다.
set -euo pipefail
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$scripts/hermes-env.sh"

"$scripts/hermes-install.sh"

# 이미 잠긴 런타임이면 풀고 다시 맞춘다(갱신).
find "${HERMES_HOME:?}" -maxdepth 3 -name .managed -not -path "$HERMES_INSTALL_DIR/*" -delete

# 플러그인 자리. 배포 묶음(scripts/build-plugin.sh 가 만든 폴더: Haven 앱 안)이면 ~/.haven/plugin 으로 복사해 그 복사본을 잇는다.
# 앱 묶음 안을 그대로 이으면 Python 이 묶음 안에 캐시를 써서 서명이 깨지고, 앱을 옮기면 연결이 끊긴다(docs/m0-findings.md §7).
# 저장소에서 돌 때(개발·검증)는 저장소의 plugin/ 을 그대로 잇는다.
source="$HAVEN_REPO_ROOT/plugin"
if [ -f "$source/.haven-plugin-build" ]; then
    target="$HAVEN_HOME/plugin"
    if [ -e "$target" ] && [ ! -f "$target/.haven-plugin-build" ]; then
        echo "haven: $target 은 Haven이 복사한 플러그인이 아니라 바꾸지 않는다" >&2
        exit 1
    fi
    staging="$HAVEN_HOME/plugin.new"
    rm -rf "${staging:?}"
    cp -R "$source" "$staging"
    rm -rf "${target:?}"
    mv "$staging" "$target"
    source="$target"
fi
link="$HERMES_HOME/plugins/haven-marketing"
if [ -L "$link" ] || [ ! -e "$link" ]; then
    mkdir -p "$HERMES_HOME/plugins"
    ln -sfn "$source" "$link"
fi
"$HERMES_BIN" plugins enable haven-marketing
# Path A는 디스패처 주기를 줄인다(PRD §3.2). 기본 60초면 카드가 늦게 시작한다.
# 샘플 프로젝트는 여기서 넣지 않는다: 준비가 끝난 뒤 Haven 앱이 따로 넣는다(scripts/hermes-sample.sh). 샘플을 넣지 못해도 준비는 끝난다.
"$HERMES_BIN" haven setup --dispatch-interval 5 --no-sample
"$HERMES_BIN" haven doctor
"$scripts/hermes-lock.sh"
