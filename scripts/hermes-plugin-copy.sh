#!/usr/bin/env bash
# 배포 묶음(scripts/build-plugin.sh 가 만든 플러그인 폴더)을 한 자리로 복사한다: scripts/hermes-plugin-copy.sh <묶음> <자리>
# scripts/haven-bootstrap.sh 가 앱에 든 플러그인을 ~/.haven/plugin 으로 옮길 때 부른다.
#   scripts/hermes-plugin-copy.sh --ours <폴더>   # 판정만: Haven 이 만든 플러그인 폴더면 0, 아니면 1 (build-plugin.sh 가 쓴다)
#
# 그 자리에 이미 무엇이 있으면 Haven 이 복사해 둔 플러그인일 때만 새것으로 바꾼다. 그렇다고 보는 조건은 전부다:
# 링크가 아닌 실제 폴더이고, 그 안의 표식(.haven-plugin-build)이 링크가 아닌 보통 파일이며, 내용이 묶음의 해시(16진수 64자리와 줄바꿈, 그 밖의 바이트 없이 65바이트)다.
# 표식 이름의 링크는 진짜 표식을 가리켜도 표식이 아니다. 하나라도 아니면 아무것도 건드리지 않고 멈춘다(종료 코드 1).
# 새 복사본은 이 실행이 새로 만든 폴더(mktemp)에 만든 뒤 옮긴다. 끊긴 복사가 남긴 폴더(<자리>.XXXXXX)는 누구 것인지
# 증명할 수 없으므로 지우지 않는다.
set -euo pipefail
marker=".haven-plugin-build"

ours() {
    local first=""
    [ -d "$1" ] && [ ! -L "$1" ] && [ -f "$1/$marker" ] && [ ! -L "$1/$marker" ] || return 1
    # 파일 전체가 16진수 64자리와 줄바꿈 하나다: 65바이트이고 첫 줄이 그 64자리다(앞이나 뒤에 다른 바이트가 있으면 아니다).
    [ "$(wc -c <"$1/$marker" | tr -d ' ')" = 65 ] || return 1
    IFS= read -r first <"$1/$marker" || return 1
    [[ "$first" =~ ^[0-9a-f]{64}$ ]]
}

if [ "${1:-}" = --ours ]; then
    ours "${2:?사용법: scripts/hermes-plugin-copy.sh --ours <폴더>}"
    exit
fi
source="${1:?사용법: scripts/hermes-plugin-copy.sh <묶음> <자리>}"
target="${2:?사용법: scripts/hermes-plugin-copy.sh <묶음> <자리>}"

if ! ours "$source"; then
    echo "haven: 배포 묶음이 아니다: $source" >&2
    exit 1
fi
if { [ -e "$target" ] || [ -L "$target" ]; } && ! ours "$target"; then
    echo "haven: $target 은 Haven이 복사한 플러그인이 아니라 바꾸지 않는다" >&2
    exit 1
fi
mkdir -p "$(dirname "$target")"
staging="$(mktemp -d "$target.XXXXXX")"
cp -R "$source/." "$staging/"
chmod 755 "$staging"
# 묶음의 내용이 새 폴더의 바로 아래에 왔는지 본다(한 겹 더 들어가면 표식이 루트에 없다). 아니면 옮기지 않는다.
if ! ours "$staging" || ! cmp -s "$source/$marker" "$staging/$marker"; then
    echo "haven: 복사한 플러그인이 묶음과 다르다: $staging" >&2
    exit 1
fi
rm -rf "${target:?}"
mv "$staging" "$target"
