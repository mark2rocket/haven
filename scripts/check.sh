#!/usr/bin/env bash
# 이 저장소의 단위 테스트를 격리 HOME에서 돌린다. 완료 전 점검의 한 줄 진입점이다.
#
#   bash scripts/check.sh
#
# Hermes 설치가 필요한 검증은 여기 없다. scripts/e2e-*.sh 가 따로 한다.
# 필요한 것: uv, node(22 이상). 이후 노드는 자기 테스트를 여기에 더한다.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# uv 가 내려받은 것은 평소 자리의 캐시를 쓴다. 테스트 프로세스의 HOME만 임시 폴더로 바꾼다.
export UV_CACHE_DIR="${UV_CACHE_DIR:-$(uv cache dir)}"
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$(uv python dir)}"

home="$("$root/scripts/new-home.sh")"
trap '"$root/scripts/remove-temp.sh" "$home"' EXIT

echo "== 플러그인 단위 테스트와 샘플 수치 근거 검사 (pytest)"
# 아래 디렉터리 수집에서 샘플 검사가 파일째 빠져도 통과하지 않게 한다.
test -s "$root/plugin/tests/test_sample_sources.py"
HOME="$home" uv run --no-project --python 3.14 --with-requirements "$root/plugin/tests/requirements.txt" \
    pytest "$root/plugin/tests" -q -p no:cacheprovider

echo "== 데스크탑 셸 단위 테스트 (node --test)"
HOME="$home" node --test "$root/desktop/test/"*.test.js

echo "== UI 단위·흐름 검사, 타입 검사, 배포 번들"
(
    cd "$root/ui"
    export HOME="$home"
    npm ci --no-fund --no-audit
    npm run typecheck
    npm test
    npm run build
)

echo "== 셸 스크립트 문법"
for script in "$root"/scripts/*.sh; do
    bash -n "$script"
    # 직접 실행하는 스크립트(첫 줄이 #!)는 실행 권한이 있어야 한다. 다른 스크립트가 불러 쓰는 것(source)에는 #! 가 없다.
    if [ "$(head -c 2 "$script")" = '#!' ] && [ ! -x "$script" ]; then
        echo "실행 권한이 없다: $script" >&2
        exit 1
    fi
done
echo "== 임시 경로 지우기는 임시 경로만 받는다"
# 있어서는 안 되는 경로만 넣는다: 검사가 틀려도 지워질 것이 없다.
for refused in "/nonexistent-haven-check/home" "/private/tmp/nonexistent-haven-check" "$home/../nonexistent-haven-check" ""; do
    if "$root/scripts/remove-temp.sh" "$refused" 2>/dev/null; then
        echo "remove-temp.sh 가 임시 경로가 아닌 것을 받았다: $refused" >&2
        exit 1
    fi
done
echo "== 게이트웨이의 첫 기동 기록 외에 설정이 바뀌면 실패한다"
(
    export HOME="$home"
    . "$root/scripts/e2e-lib.sh"
    before="$home/before.yaml"
    after="$home/after.yaml"
    printf 'gateway:\n  port: 1\nother:\n' > "$before"
    printf 'gateway:\n  port: 1\n  multiplex_profiles: true\nother:\n' > "$after"
    [ -z "$(gateway_config_change "$before" "$before")" ]
    gateway_config_change "$before" "$after"
    for invalid in 'gateway:\n  port: 2\n  multiplex_profiles: true\nother:\n' \
                   'gateway:\n  port: 1\nother:\n  multiplex_profiles: true\n' \
                   'gateway:\n  port: 1\n  multiplex_profiles: false\nother:\n'; do
        printf '%b' "$invalid" > "$after"
        if gateway_config_change "$before" "$after" 2>/dev/null; then fail "설정 변경을 놓쳤다"; fi
    done
    for key in '_other' '123' '"other"' '다른설정'; do
        printf 'gateway:\n  port: 1\n%s:\n  foo: 2\n' "$key" > "$before"
        { cat "$before"; printf '  multiplex_profiles: true\n'; } > "$after"
        if gateway_config_change "$before" "$after" 2>/dev/null; then fail "$key 아래의 설정 변경을 놓쳤다"; fi
    done
)
echo "== 정리 트랩이 있어도 대기 시간 초과는 실패한다"
if message="$(HOME="$home" LANG=C.UTF-8 bash -c '
    set -euo pipefail
    . "$1"
    trap true EXIT
    wait_for 0 시험 false
' bash "$root/scripts/e2e-lib.sh" 2>&1)"; then
    echo "시간 초과가 성공으로 끝났다" >&2
    exit 1
fi
[[ "$message" == *"FAIL: 0초 안에 되지 않았다: 시험"* ]] || { echo "$message" >&2; exit 1; }
echo "check: 통과"
