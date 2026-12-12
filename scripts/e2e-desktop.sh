#!/usr/bin/env bash
# 데스크탑 셸 PoC 검증. Haven 앱(Electron)이
#   (a) 전용 Hermes를 격리 경로에 설치·기동하고
#   (b) 떠 있는 게이트웨이에 연결(제어 소켓 + 1회용 티켓)해 플러그인 API를 부르고
#   (c) 플러그인 UI 페이지를 띄우는지 본다. 끝으로 서명 없는 앱 묶음을 만들어 같은 것을 확인한다.
#
#   HOME=$(scripts/new-home.sh) scripts/e2e-desktop.sh    # 설치부터 앱이 한다(수 분)
#   HOME=/private/tmp/hv-xxxx   scripts/e2e-desktop.sh    # 설치된 HOME을 다시 씀
#
# 창은 화면에 띄우지 않는다. 앱이 결과(result.json)와 화면(page.png)을 $HAVEN_HOME/e2e-desktop 에 남긴다.
#
# 실제 계정을 건드리지 않기 위한 장치 (macOS 전용, Darwin 25.5 에서 실행으로 확인):
#   macOS 앱은 환경설정을 실제 계정의 ~/Library/Preferences/<번들 ID>.plist 에 쓴다. HOME 과
#   CFFIXED_USER_HOME 을 바꿔도 옮겨지지 않는다(이 PoC가 실제로 두 파일을 남겼다). 쓰는 길은 둘이다.
#     1) 보통은 cfprefsd 데몬이 대신 쓴다.
#     2) 데몬에 닿지 못하면 앱이 같은 실제 경로에 직접 쓴다.
#   그래서 앱을 바깥 샌드박스(sandbox-exec) 안에서 돌려 둘 다 막는다: 데몬 조회 거부 + 실제 계정의
#   ~/Library, ~/.hermes, ~/.haven 쓰기 거부(커널이 막는다). 그 안에서는 Chromium 이 자기 샌드박스를 다시
#   걸 수 없어 --no-sandbox 를 준다. 즉 이 검증은 출시 설정(Chromium 샌드박스 켬)과 그 점이 다르다.
#   sandbox-exec 는 문서상 폐기 예정 도구다. 그래서 실행 전에 규칙이 실제로 걸리는지 시험하고,
#   실행 전후로 실제 계정의 관련 경로가 그대로인지 검사해서 바뀌었으면 실패한다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
desktop="$HAVEN_REPO_ROOT/desktop"
out="$HAVEN_HOME/e2e-desktop"
bundle=""
root_link="$HERMES_HOME/plugins/haven-marketing"
# 공유 설치가 다른 작업 트리를 가리킬 수도 있다. 새로 만든 프로필은 이 저장소로 잇는다.
previous_links=("$root_link" "$HERMES_HOME"/profiles/haven-*/plugins/haven-marketing)
previous_targets=()
for path in "${previous_links[@]}"; do
    if [ -L "$path" ] && [ -d "$path" ]; then
        previous_targets+=("$(readlink "$path")")
    else
        previous_targets+=("$HAVEN_REPO_ROOT/plugin")
    fi
done

previous_plugin() {
    local i
    for i in "${!previous_links[@]}"; do
        if [ "$1" = "${previous_links[i]}" ]; then
            printf '%s\n' "${previous_targets[i]}"
            return
        fi
    done
    printf '%s\n' "$HAVEN_REPO_ROOT/plugin"
}

# 묶인 앱은 실제 사용자 HOME에서도 설치를 시작하므로(HAVEN_ALLOW_REAL_HOME) 검증이 끝나면 지운다.
cleanup() {
    local path
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    if [ -n "$bundle" ]; then
        for path in "$root_link" "$HERMES_HOME"/profiles/haven-*/plugins/haven-marketing; do
            if [ -L "$path" ]; then
                [ "$(readlink "$path")" = "$bundle/Contents/Resources/haven/plugin" ] || continue
            elif [ "$path" != "$root_link" ] || [ -e "$path" ]; then
                continue
            fi
            ln -sfn "$(previous_plugin "$path")" "$path"
        done
    fi
    "$E2E_SCRIPTS/remove-temp.sh" "$desktop/dist"
}
trap cleanup EXIT

# 이 검증이 실제 계정에 남길 수 있는 경로들의 상태(있음/없음, 수정 시각, 크기). 내용은 읽지 않는다.
# 개발 실행의 번들 ID는 com.github.Electron, 묶인 앱은 com.haven.desktop 이다.
real_home="$(cd "$(eval echo "~$(id -un)")" && pwd -P)"

mkdir -p "$out"
make_real_account_guard "$out"
real_account_state() {
    local id path
    for id in com.haven.desktop com.github.Electron; do
        for path in "Preferences/$id.plist" "Saved Application State/$id.savedState" "Caches/$id" "HTTPStorages/$id"; do
            printf '%s: %s\n' "$path" "$(stat -f '%m %z' "$real_home/Library/$path" 2>/dev/null || echo 없음)"
        done
    done
    for path in "Application Support/Haven" "Application Support/haven-desktop" "Logs/Haven"; do
        printf '%s: %s\n' "$path" "$(stat -f '%m %z' "$real_home/Library/$path" 2>/dev/null || echo 없음)"
    done
}
check_real_account() {
    local now
    now="$(real_account_state)"
    if [ "$now" != "$real_before" ]; then
        diff <(echo "$real_before") <(echo "$now") || true
        fail "$1: 실제 계정의 ~/Library 아래가 바뀌었다. (com.github.Electron 쪽은 운영자가 쓰는 다른 Electron 개발 앱이 같은 때 바꿨을 수도 있다. 그 앱을 끄고 다시 돌려 가린다.)"
    fi
}

# launch <이름> <실행 파일> [인자...]: 앱을 검증 모드로 한 번 돌린다. 호출 앞에 VAR=값 을 붙이면 앱 환경으로 넘어간다.
# CFFIXED_USER_HOME: macOS 프레임워크에 홈을 알려 주는 변수다. 환경설정에는 듣지 않았고(위),
# 다른 계정별 파일에 듣는지는 확인하지 않았다. 실제 계정을 지키는 것은 바깥 샌드박스다.
launch() {
    local name="$1"
    shift
    "$E2E_SCRIPTS/remove-temp.sh" "$out/${name:?}"
    env CFFIXED_USER_HOME="$HOME" HAVEN_DESKTOP_E2E_OUT="$out/$name" \
        /usr/bin/sandbox-exec -f "$guard" "$@" --no-sandbox || true
    [ -f "$out/$name/result.json" ] || fail "$name: 앱이 결과를 남기지 않았다"
    cat "$out/$name/result.json"
    echo
    check_real_account "$name"
}

# expect <이름> <연결 방식> <묶인 앱인가>
expect() {
    python3 - "$out/$1/result.json" "$2" "$3" "$HAVEN_HOME" <<'PY' || fail "$1: 결과가 기대와 다르다"
import json, sys
result = json.load(open(sys.argv[1], encoding="utf-8"))
mode, packaged, haven_home = sys.argv[2], sys.argv[3] == "true", sys.argv[4]
assert "error" not in result, result
assert result["mode"] == mode, (result["mode"], mode)
assert result["packaged"] is packaged
assert result["page"]["title"] == "Haven" and result["page"]["state"] == "ok", result["page"]
assert result["page"]["status"].startswith("연결됨 · Haven 0.1.0 · Hermes 1.0.2"), result["page"]
assert result["api_origin"].startswith("http://127.0.0.1:")
assert result["url"] == result["api_origin"] + "/dashboard-plugins/haven-marketing/dist/haven.html"
assert result["user_data"] == haven_home + "/app", result["user_data"]
PY
    [ "$(wc -c <"$out/$1/page.png")" -gt 2000 ] || fail "$1: 화면 캡처가 비었다"
}

say "셸 의존성"
[ -x "$desktop/node_modules/.bin/electron" ] || (cd "$desktop" && npm ci --no-fund --no-audit)
electron="$desktop/node_modules/.bin/electron"

"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
first=started
{ [ -f "$HAVEN_HOME/state.json" ] && [ -f "$HERMES_HOME/.managed" ]; } || first=installed
real_before="$(real_account_state)"

say "(a) 게이트웨이가 꺼진 상태에서 앱 실행 → 앱이 Hermes를 마련하고($first) 페이지를 띄운다"
launch first "$electron" "$desktop"
expect first "$first" false
hermes --version | head -1
[ "$(git -C "$HERMES_INSTALL_DIR" rev-parse HEAD)" = "$HERMES_PIN_COMMIT" ] || fail "앱이 깐 Hermes가 고정 커밋이 아니다"

say "(b)(c) 앱을 닫아도 게이트웨이는 남는다 → 다시 실행하면 연결만 한다(attached)"
require_gateway
if [ "$(api GET /projects | pick projects)" = '[]' ]; then
    api POST /projects '{"slug":"desktop-ui","name":"가을 신제품 캠페인"}' | pick id
fi
launch second "$electron" "$desktop"
expect second attached false
grep -q '"sidebar": true' "$out/second/result.json" || fail "데스크톱 사이드바가 없다"
mkdir -p "$HAVEN_REPO_ROOT/docs/captures/m2"
cp "$out/second/page.png" "$HAVEN_REPO_ROOT/docs/captures/m2/desktop.png"

say "사용자의 Hermes에 연결(Path B 흉내): 홈을 지정하면 연결만 한다"
HAVEN_ATTACH_HERMES_HOME="$HERMES_HOME" launch pathb "$electron" "$desktop"
expect pathb attached false

say "사용자의 Hermes가 꺼져 있으면 띄우지 않고 알린다"
"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
HAVEN_ATTACH_HERMES_HOME="$HERMES_HOME" launch pathb-down "$electron" "$desktop"
grep -q '"code":"gateway_not_running"' "$out/pathb-down/result.json" || fail "꺼진 게이트웨이를 알리지 않았다"
[ ! -S "$HERMES_HOME/gateway.sock" ] || fail "연결 전용인데 게이트웨이를 띄웠다"

say "서명 없는 앱 묶음 만들기 (electron-builder, 폴더까지)"
(cd "$desktop" && CFFIXED_USER_HOME="$HOME" CSC_IDENTITY_AUTO_DISCOVERY=false npm run pack --silent)
bundle="$(ls -d "$desktop"/dist/mac*/Haven.app | head -1)"
[ -d "$bundle" ] || fail "앱 묶음이 없다"
ls "$bundle/Contents/Resources/haven"
codesign -dv "$bundle" 2>&1 | grep -E "Signature|TeamIdentifier|Identifier=" || true

say "묶인 앱 실행 → 묶음 안의 스크립트와 플러그인으로 Haven 설정부터 다시 하고 페이지를 띄운다"
"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
find "${HERMES_HOME:?}" -maxdepth 3 -name .managed -not -path "$HERMES_INSTALL_DIR/*" -delete
hermes haven uninstall >/dev/null
rm -f "${HERMES_HOME:?}/plugins/haven-marketing"
launch packaged "$bundle/Contents/MacOS/Haven"
expect packaged installed true
link="$(readlink "$HERMES_HOME/plugins/haven-marketing")"
echo "플러그인 연결: $link"
[ "$link" = "$bundle/Contents/Resources/haven/plugin" ] || fail "플러그인이 앱 묶음 안을 가리키지 않는다"
hermes haven doctor
echo "앱 묶음 안에 생긴 __pycache__ 폴더: $(find "$bundle/Contents/Resources/haven" -name __pycache__ | wc -l | tr -d ' ')개"

say "앱 자체 데이터는 격리 HOME의 ~/.haven/app 에 생겼고, 실제 계정의 검사 대상 경로는 그대로다"
ls "$HAVEN_HOME/app" | head -5
check_real_account "끝"
echo "실제 계정 검사 대상($(echo "$real_before" | wc -l | tr -d ' ')개 경로): 실행 전후 같음"
packaged_links=("$root_link")
for path in "$HERMES_HOME"/profiles/haven-*/plugins/haven-marketing; do
    if [ -L "$path" ] && [ "$path" -ef "$link" ]; then packaged_links+=("$path"); fi
done
[ "${#packaged_links[@]}" -gt 1 ] || fail "묶음 플러그인을 쓰는 프로필이 없다"
cleanup
trap - EXIT
[ ! -e "$desktop/dist" ] || fail "검증한 앱 묶음이 남아 있다"
for path in "${packaged_links[@]}"; do
    [ -L "$path" ] && [ -d "$path" ] || fail "묶음 삭제 후 플러그인 연결이 끊겼다: $path"
    [ "$(readlink "$path")" = "$(previous_plugin "$path")" ] || fail "원래 플러그인과 다르다: $path"
done
echo "앱 묶음 삭제 후 플러그인 연결 ${#packaged_links[@]}개 확인"
echo
echo "e2e-desktop: 통과"
