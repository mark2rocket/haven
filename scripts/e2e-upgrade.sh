#!/usr/bin/env bash
# macOS 전용. desktop에서 npm ci, ui에서 npm run build 후 실행한다.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || { echo "앱 격리에 macOS sandbox-exec가 필요합니다." >&2; exit 1; }
work=$(scripts/new-home.sh)
export HOME=$work TMPDIR=$work CFFIXED_USER_HOME=$work CSC_IDENTITY_AUTO_DISCOVERY=false
unset HAVEN_ALLOW_REAL_HOME HAVEN_USER_HERMES HAVEN_ATTACH_HERMES_HOME
unset HAVEN_TEST_PIN_COMMIT HAVEN_TEST_PIN_VERSION HAVEN_TEST_PIN_BRANCH
. scripts/e2e-lib.sh
sandbox=""
cleanup() {
    if [ -n "$sandbox" ]; then
        HOME=$sandbox TMPDIR=$sandbox scripts/hermes-stop.sh >/dev/null
        scripts/remove-temp.sh "$sandbox"
        sandbox=""
    fi
}
trap 'cleanup; scripts/remove-temp.sh "$work"' EXIT
real_home="$(eval echo "~$(id -un)")"
make_real_account_guard "$work"
cat >>"$guard" <<SB
(deny file-read* (subpath "$real_home/Library") (subpath "$real_home/.haven") (subpath "$real_home/.hermes") (subpath "/Applications"))
(deny network-outbound (remote ip "*:*"))
(allow network-outbound (remote ip "localhost:*"))
SB

# 인자를 생략하면 세 검사를 모두 돌린다.
case ${1:-all} in
    all|key-errors)
        say "키 오류와 비밀 잔존 검사"
        sandbox=$(scripts/new-home.sh)
        (
            export HOME=$sandbox TMPDIR=$sandbox CFFIXED_USER_HOME=$sandbox
            . scripts/hermes-env.sh
            scripts/haven-bootstrap.sh >"$sandbox/install.log"
            sandbox-exec -f "$guard" node desktop/test/key-error.e2e.js
        )
        cleanup
        if [ "${1:-all}" = key-errors ]; then exit 0; fi ;;
    v0.1.0|v0.2.0) ;;
    *) fail "인자는 key-errors, v0.1.0, v0.2.0 중 하나입니다." ;;
esac

# 앱에는 검증할 때만 메뉴를 누르는 진입점을 끼운다.
mkdir "$work/desktop"
cp -R desktop/{src,package.json,electron-builder.yml} "$work/desktop/"
cp desktop/test/upgrade.e2e.js "$work/desktop/src/fixture.js"
ln -s "$PWD/desktop/node_modules" "$work/desktop/node_modules"
ln -s "$PWD/scripts" "$work/scripts"
scripts/build-plugin.sh "$work/desktop/dist/haven-plugin"
(
    cd "$work/desktop"
    node -e "require('electron')"
    node_modules/.bin/electron-builder --mac dir -c electron-builder.yml \
        -c.extraMetadata.main=src/fixture.js -c.electronDist="$PWD/node_modules/electron/dist"
)
app=("$work"/desktop/dist/mac*/Haven.app)

for tag in v0.1.0 v0.2.0; do
    if [ "${1:-all}" != all ] && [ "$1" != "$tag" ]; then continue; fi
    say "$tag 전용 설치 → 현재 앱"
    sandbox=$(scripts/new-home.sh)
    (
        export HOME=$sandbox TMPDIR=$sandbox CFFIXED_USER_HOME=$sandbox
        . scripts/hermes-env.sh
        mkdir "$sandbox/tag" "$sandbox/old"
        git archive "$tag" desktop/src scripts plugin profiles skills samples | tar -xf - -C "$sandbox/tag"
        cp -R "$sandbox/tag/"{scripts,desktop} "$sandbox/old/"
        "$sandbox/tag/scripts/build-plugin.sh" "$sandbox/old/plugin"
        "$sandbox/old/scripts/haven-bootstrap.sh" >"$sandbox/install.log"
        [ "$(git -C "$HERMES_INSTALL_DIR" rev-parse HEAD)" = "$HERMES_PIN_COMMIT" ]
        sandbox-exec -f "$guard" node scripts/e2e-upgrade.js "$tag" "${app[0]}"
    )
    cleanup
done

echo "e2e-upgrade: 통과"
