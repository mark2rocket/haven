#!/usr/bin/env bash
# 완료선 c3: 실제 Hermes에서 `hermes haven setup` 이 프로필 4개를 만들고,
# `hermes haven uninstall` 이 되돌리며, 설정 파일이 설치 전과 바이트까지 같은지 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-setup.sh
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

profiles=(haven-cmo haven-researcher haven-performance haven-content)
config="$HERMES_HOME/config.yaml"
before="$HAVEN_HOME/e2e-config-before.yaml"
other="$HAVEN_HOME/e2e-other-hermes" # 같은 계정의 두 번째 Hermes 홈(사용자의 Hermes 흉내)
trap '"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true; "$E2E_SCRIPTS/remove-temp.sh" "$before" "$other"' EXIT

say "준비: Hermes 설치, 플러그인 켬, Haven 설정 없음"
e2e_prepare
cp "$config" "$before"
for name in "${profiles[@]}"; do
    [ ! -d "$HERMES_HOME/profiles/$name" ] || fail "시작 전에 프로필이 있다: $name"
done

say "같은 이름의 남의 프로필이 있으면 setup 은 멈추고 아무것도 쓰지 않는다"
hermes profile create haven-performance --no-alias >/dev/null
set +e
hermes haven setup
code=$?
set -e
[ "$code" = 3 ] || fail "충돌인데 종료 코드가 3이 아니다: $code"
cmp "$before" "$config" || fail "충돌로 멈췄는데 설정 파일이 바뀌었다"
[ ! -f "$HAVEN_HOME/state.json" ] || fail "충돌로 멈췄는데 state.json 이 생겼다"
hermes profile delete haven-performance --yes >/dev/null

say "hermes haven setup"
hermes haven setup --dispatch-interval 5 --skills-dir "$HAVEN_REPO_ROOT/plugin/tests/fixtures/skills"
cmp -s "$before" "$config" && fail "setup 이 루트 설정 파일에 아무것도 쓰지 않았다"
diff "$before" "$config" || true

say "프로필 4개: 있음, 플러그인 켜짐, 금지 도구셋 꺼짐 (doctor)"
hermes haven doctor
for name in "${profiles[@]}"; do
    home="$HERMES_HOME/profiles/$name"
    [ -d "$home" ] || fail "프로필이 없다: $name"
    [ -f "$home/plugins/haven-marketing/plugin.yaml" ] || fail "플러그인 연결이 없다: $name"
    for toolset in terminal code_execution file; do
        grep -A4 'disabled_toolsets:' "$home/config.yaml" | grep -q -- "- $toolset" || fail "$name: $toolset 이 꺼지지 않았다"
    done
done
[ ! -e "$HOME/.local/bin/haven-cmo" ] || fail "HERMES_HOME 밖에 래퍼가 생겼다"

say "게이트웨이를 한 번 띄웠다 내린다 (프로필마다 세션 저장소가 생긴 상태에서 되돌리기)"
"$E2E_SCRIPTS/hermes-start.sh" | head -1
wait_for 30 "프로필 세션 저장소" test -f "$HERMES_HOME/profiles/haven-cmo/state.db"
"$E2E_SCRIPTS/hermes-stop.sh"

say "다른 Hermes 홈에서 uninstall 하면 거부하고 아무것도 지우지 않는다 (설치 기록은 계정에 하나)"
"$E2E_SCRIPTS/remove-temp.sh" "$other"
mkdir -p "$other/plugins"
ln -s "$HAVEN_REPO_ROOT/plugin" "$other/plugins/haven-marketing"
printf 'plugins:\n  enabled:\n    - haven-marketing\n' >"$other/config.yaml"
HERMES_HOME="$other" "$HERMES_BIN" profile create haven-performance --no-alias >/dev/null
set +e
HERMES_HOME="$other" "$HERMES_BIN" haven uninstall
code=$?
set -e
[ "$code" = 4 ] || fail "다른 홈의 uninstall 인데 종료 코드가 4가 아니다: $code"
[ -d "$other/profiles/haven-performance" ] || fail "다른 홈에서 사용자가 만든 프로필이 지워졌다"
[ -f "$HAVEN_HOME/state.json" ] || fail "거부했는데 state.json 이 지워졌다"
for name in "${profiles[@]}"; do
    [ -d "$HERMES_HOME/profiles/$name" ] || fail "거부했는데 원래 홈의 프로필이 지워졌다: $name"
done
"$E2E_SCRIPTS/remove-temp.sh" "$other"

say "hermes haven uninstall (잠긴 런타임에서: Path A의 평소 상태)"
"$E2E_SCRIPTS/hermes-lock.sh"
[ -f "$HERMES_HOME/.managed" ] && [ -f "$HERMES_HOME/profiles/haven-cmo/.managed" ] || fail "표식이 없다"
hermes haven uninstall

say "되돌려졌는지 확인"
for name in "${profiles[@]}"; do
    [ ! -d "$HERMES_HOME/profiles/$name" ] || fail "프로필이 남았다: $name"
done
[ ! -f "$HAVEN_HOME/state.json" ] || fail "state.json 이 남았다"
cmp "$before" "$config" || fail "설정 파일이 설치 전과 다르다"
echo "cmp: 설정 파일이 설치 전과 같다 ($(shasum -a 256 "$config" | cut -c1-16)…)"
echo
echo "e2e-setup: 통과 (c3)"
