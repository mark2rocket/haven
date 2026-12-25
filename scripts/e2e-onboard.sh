#!/usr/bin/env bash
# macOS 전용. npm ci와 UI 빌드 뒤 실행한다. 각 시나리오는 빈 HOME으로 시작한다.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ]
work=$(scripts/new-home.sh)
sandbox=""
cleanup() {
    if [ -n "$sandbox" ]; then scripts/remove-temp.sh "$sandbox"; fi
    scripts/remove-temp.sh "$work"
}
trap cleanup EXIT
export HOME=$work TMPDIR=$work CFFIXED_USER_HOME=$work
. scripts/e2e-lib.sh
real_home="$(eval echo "~$(id -un)")"
make_real_account_guard "$work"
cat >>"$guard" <<SB
(deny file-read* (subpath "$real_home/Library") (subpath "$real_home/.haven") (subpath "$real_home/.hermes") (subpath "/Applications"))
(deny network-outbound (remote ip "*:*"))
(allow network-outbound (remote ip "localhost:*"))
SB
# 테스트 진입점과 대역은 출시 앱에 넣지 않는다.
mkdir "$work/desktop"
cp -R desktop/{src,package.json,electron-builder.yml} "$work/desktop/"
cp scripts/e2e-onboard.js "$work/desktop/src/fixture.js"
cp scripts/e2e-onboard-folders.js ui/test/folder-states.json "$work/desktop/src/"
ln -s "$PWD/desktop/node_modules" "$work/desktop/node_modules"
ln -s "$PWD/scripts" "$work/scripts"
scripts/build-plugin.sh "$work/desktop/dist/haven-plugin"
(
    cd "$work/desktop"
    node -e "require('electron')" # 설치한 버전의 실행 파일을 준비한다.
    node_modules/.bin/electron-builder --mac dir -c electron-builder.yml \
        -c.extraMetadata.main=src/fixture.js -c.electronDist="$PWD/node_modules/electron/dist"
)
app=("$work"/desktop/dist/mac*/Haven.app/Contents/MacOS/Haven)
# 명시적으로 요청할 때만 캡처를 보관한다. 기본 실행은 저장소를 바꾸지 않는다.
captures=${HAVEN_ONBOARD_CAPTURES:-}
if [ -n "$captures" ]; then mkdir -p "$captures"; fi
for theme in light dark; do
    for scenario in reopen login key fail attach unconfirmed key-errors; do
        sandbox=$(scripts/new-home.sh)
        out="$sandbox/out"
        mkdir "$sandbox/.hermes"
        touch "$sandbox/.hermes/config.yaml"
        say "$theme $scenario"
        option=later
        if [ "$theme" = dark ]; then option=skip; fi
        HOME=$sandbox TMPDIR=$sandbox CFFIXED_USER_HOME=$sandbox HAVEN_DESKTOP_E2E_CASE=$scenario \
            HAVEN_DESKTOP_E2E_THEME=$theme HAVEN_DESKTOP_E2E_OUT=$out HAVEN_DESKTOP_E2E_SAMPLE=$option \
            HAVEN_DESKTOP_E2E_AUTOSTART=on sandbox-exec -f "$guard" "${app[0]}" --no-sandbox
        test -f "$out/passed"
        python3 - "$out/result.json" "$scenario" <<'PY'
import json, sys
result = json.load(open(sys.argv[1], encoding='utf-8'))
if sys.argv[2] in ('unconfirmed', 'reopen'):
    assert result['packaged'] and result['page']['ready'] and result['page']['state'] == 'error'
    assert '로그인 확인 불가' in result['page']['status']
    assert ('complete' in result['setup_phases']) == (sys.argv[2] == 'unconfirmed')
    sys.exit(0)
assert result['packaged'] and result['page']['state'] == 'ok'
phases = {
    'login': ['choose', 'working', 'model', 'team', 'complete'],
    'key': ['choose', 'working', 'model', 'working', 'team', 'complete'],
    'key-errors': ['choose', 'working', 'model', 'working', 'team', 'complete'],
    'attach': ['choose', 'working'],
    'fail': ['choose', 'working', 'failed', 'choose', 'working', 'failed', 'working', 'sample', 'working', 'model', 'team', 'complete'],
}
assert result['setup_phases'] == phases[sys.argv[2]], result['setup_phases']
if sys.argv[2] != 'attach':
    assert result['autostart']['enabled']
PY
        if [ -n "$captures" ]; then
            case $scenario in
              key-errors)
                cp "$out/key-refused.png" "$captures/key-refused-$theme.png"
                cp "$out/key-network.png" "$captures/key-network-$theme.png" ;;
              unconfirmed)
                cp "$out/complete.png" "$captures/unconfirmed-summary-$theme.png"
                cp "$out/page.png" "$captures/unconfirmed-home-$theme.png"
                cp "$out/unconfirmed.png" "$captures/unconfirmed-menu-$theme.png" ;;
              login)
                for name in 1-start 3-account 4-login 5-connected 5b-overwrite E-expired E-denied E-offline E-error; do
                    cp "$out/$name.png" "$captures/$name-$theme.png"
                done
                cp "$out/setup.png" "$captures/2-prepare-$theme.png"
                cp "$out/team.png" "$captures/6-team-$theme.png"
                cp "$out/complete.png" "$captures/7-complete-$theme.png" ;;
              key) cp "$out/3b-api-key.png" "$captures/3b-api-key-$theme.png" ;;
              fail)
                cp "$out/E-prepare.png" "$captures/E-prepare-$theme.png"
                cp "$out/sample-failed.png" "$captures/E-sample-$theme.png" ;;
            esac
        fi
        scripts/remove-temp.sh "$sandbox"
        sandbox=""
    done
done
echo "e2e-onboard: 통과"
