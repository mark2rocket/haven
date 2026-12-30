# Haven 앱(Electron)을 띄우는 검증의 공통 함수. e2e-lib.sh 다음에 source 한다. `out`(결과 폴더)이 먼저 있어야 한다.
# 실제 계정을 지키는 장치의 까닭은 scripts/e2e-desktop.sh 머리말에 있다.
[ "$(uname)" = Darwin ] || fail "이 검증은 macOS 의 바깥 샌드박스(sandbox-exec)를 쓴다"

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
assert result["page"]["status"] == "", result["page"]
assert result["page"]["versions"] == ["0.1.0", "1.0.2"], result["page"]
assert result["api_origin"].startswith("http://127.0.0.1:")
assert result["url"] == result["api_origin"] + "/dashboard-plugins/haven-marketing/dist/haven.html"
assert result["user_data"] == haven_home + "/app", result["user_data"]
PY
    [ "$(wc -c <"$out/$1/page.png")" -gt 2000 ] || fail "$1: 화면 캡처가 비었다"
}
