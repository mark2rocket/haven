#!/usr/bin/env bash
# Path B 인수 검증(AC1, 서명 제외): Hermes만 있는 격리 HOME에서 사용자가 하는 순서 그대로
#   hermes plugins install → hermes haven setup → Hermes 화면에서 승인 카드 1건 → Haven 앱은 연결만(Attach)
#   → hermes haven uninstall → hermes plugins remove
# 을 돌리고, 끝난 뒤 그 HOME의 Hermes 설정 파일이 설치 전과 바이트까지 같은지 본다.
#
#   HOME=$(scripts/new-home.sh) scripts/e2e-path-b.sh      # Hermes 설치부터(수 분)
#   HOME=/private/tmp/hv-xxxx   scripts/e2e-path-b.sh      # ~/.hermes 가 있는 HOME을 다시 씀(통과하면 Haven 흔적을 치워 둔다)
#
# - Hermes는 사용자의 기본 자리(~/.hermes)에 공식 설치 스크립트로 깐다(HAVEN_USER_HERMES=1). Haven 전용 런타임(~/.haven/runtime)은 생기면 안 된다.
# - 설치하는 플러그인은 scripts/build-plugin.sh 가 만든 배포 묶음이다(앱에 드는 것과 같다). Hermes의 설치는 Git 저장소를 받으므로
#   그 묶음을 격리 HOME 안의 저장소로 만들어 file:// 로 준다. 공개 저장소에서 받는 것과 다른 점은 주소뿐이다.
# - Hermes 화면은 `hermes dashboard` 를 실제 Chromium(Playwright)으로 연다. 바깥 샌드박스의 까닭은 scripts/e2e-desktop.sh 머리말에 있다.
# - 새 macOS 사용자 계정 대신 격리 HOME을 쓴다. 사용자가 오래 써 온 Hermes(대화 기록, 다른 플러그인, 손댄 설정)와의 충돌은 보지 못한다.
set -euo pipefail
export HAVEN_USER_HERMES=1
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
desktop="$HAVEN_REPO_ROOT/desktop"
out="$HOME/e2e-path-b"
captures="$HAVEN_REPO_ROOT/docs/captures/m5"
source_repo="$HOME/haven-plugin"
dashboard_pid=""
cleanup() {
    if [ -n "$dashboard_pid" ]; then kill "$dashboard_pid" 2>/dev/null || true; wait "$dashboard_pid" 2>/dev/null || true; fi
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    "$E2E_SCRIPTS/remove-temp.sh" "$desktop/dist"
}
trap cleanup EXIT

say "사용자의 Hermes (없으면 공식 설치 스크립트로 ~/.hermes 에 깐다)"
"$E2E_SCRIPTS/hermes-install.sh"
"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
hermes --version | head -1
[ -f "$HERMES_HOME/config.yaml" ] || fail "사용자의 Hermes 설정 파일이 없다"
[ ! -e "$HAVEN_HOME" ] && [ ! -e "$HERMES_HOME/plugins/haven-marketing" ] || fail "이미 Haven이 있는 HOME이다. 새 HOME에서 돈다"
# 쓰던 Hermes의 대역: 게이트웨이를 한 번 띄웠다 내린다(첫 기동이 만드는 파일이 Haven 설치 뒤의 차이로 잡히지 않게).
# 프로필이 하나뿐인 Hermes는 이때 gateway.multiplex_profiles 를 적지 않는다. 그 줄은 Haven이 프로필을 더한 뒤의
# 첫 기동에서 Hermes가 스스로 적는다(hermes_cli/gateway_multiplex_mode.py). 아래 비교가 그 줄을 따로 가린다.
"$E2E_SCRIPTS/hermes-start.sh" >/dev/null
"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
. "$E2E_SCRIPTS/e2e-desktop-lib.sh"
real_before="$(real_account_state)"
launchd_before="$(launchctl list | grep -i -E "hermes|haven" || true)"

# 설정 파일: 사용자가 손대거나 Hermes가 설정으로 읽는 것. 로그·캐시·대화·실행 중 상태 파일은 설정이 아니다.
# cron/ticker_* 는 뺀다: 게이트웨이가 돌 때마다 Hermes가 고쳐 쓰는 시각 파일이다(예약 작업 정의는 그대로 비교한다).
settings() {
    local item
    (cd "$HERMES_HOME" && for item in config.yaml .env SOUL.md auth.json profiles plugins skills cron hooks memories; do
        if [ -e "$item" ]; then find "$item" -type f -not -name '*.pyc' -not -path '*/__pycache__/*' -not -path 'cron/ticker_*'; fi
    done | LC_ALL=C sort | tr '\n' '\0' | xargs -0 shasum -a 256)
}
say "설치 전 설정 파일을 적어 둔다"
mkdir -p "$out/before"
cp "$HERMES_HOME/config.yaml" "$HERMES_HOME/.env" "$out/before/"
settings >"$out/settings-before.txt"
echo "설정 파일 $(wc -l <"$out/settings-before.txt" | tr -d ' ')개"

say "hermes plugins install (배포 묶음을 Git 저장소로) → hermes haven setup"
"$E2E_SCRIPTS/build-plugin.sh" "$source_repo"
git -C "$source_repo" init -q
git -C "$source_repo" add -A
git -C "$source_repo" -c user.name=haven -c user.email=haven@example.invalid commit -q -m "haven-marketing"
hermes plugins install "file://$source_repo" --enable --yes-deps 2>&1 | tail -4
[ -d "$HERMES_HOME/plugins/haven-marketing/skills" ] || fail "설치된 플러그인에 스킬 팩이 없다"
hermes haven setup
hermes haven doctor
[ ! -e "$HAVEN_HOME/runtime" ] || fail "Path B인데 Haven 전용 런타임이 생겼다"
skills="$(hermes -p haven-cmo skills list 2>&1 | grep -c 'haven-' || true)"
[ "$skills" = 11 ] || fail "CMO 프로필에 보이는 Haven 스킬이 11개가 아니다: $skills"
echo "CMO 프로필의 Haven 스킬: ${skills}줄"
if HAVEN_MODEL_API_KEY=not-a-real-key hermes haven model --base-url http://127.0.0.1:9/v1 --model m --no-check 2>"$out/model-refused.txt"; then
    fail "사용자의 Hermes에 Haven이 모델 설정을 썼다"
fi
cat "$out/model-refused.txt"

say "사용자의 Hermes 게이트웨이와 대시보드"
"$E2E_SCRIPTS/hermes-start.sh" >/dev/null
require_gateway
port="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
"$HERMES_BIN" dashboard --no-open --skip-build --host 127.0.0.1 --port "$port" >"$out/dashboard.log" 2>&1 &
dashboard_pid=$!
wait_for 60 "Hermes 대시보드" curl --fail --silent "http://127.0.0.1:$port/"

say "Hermes 화면에서 승인 카드 1건 (샘플 프로젝트의 미디어 플랜)"
export PLAYWRIGHT_BROWSERS_PATH="$HOME/.cache/haven-ui"
(
    cd "$HAVEN_REPO_ROOT/ui"
    [ -x node_modules/.bin/playwright ] || npm ci --no-fund --no-audit
    node_modules/.bin/playwright install chromium --only-shell >/dev/null
    TMPDIR="$out" CFFIXED_USER_HOME="$HOME" /usr/bin/sandbox-exec -f "$guard" node test/path-b-approve.mjs "$port" "$out/captures" "$HERMES_BIN"
)
kill "$dashboard_pid" 2>/dev/null || true
wait "$dashboard_pid" 2>/dev/null || true
dashboard_pid=""

say "Haven 앱(서명 없는 묶음): 이 계정의 Hermes를 찾아 '기존 Hermes에 연결'을 보이고, 그것을 누르면 붙는다(설치·기동하지 않는다)"
[ -x "$desktop/node_modules/.bin/electron" ] || (cd "$desktop" && npm ci --no-fund --no-audit)
(cd "$desktop" && CFFIXED_USER_HOME="$HOME" CSC_IDENTITY_AUTO_DISCOVERY=false npm run pack --silent)
app="$(ls -d "$desktop"/dist/mac*/Haven.app | head -1)"
[ -d "$app" ] || fail "앱 묶음이 없다"
HAVEN_DESKTOP_E2E_CHOICE=attach launch attach "$app/Contents/MacOS/Haven"
expect attach attached true
python3 - "$out/attach/result.json" "$HERMES_HOME" <<'PY' || fail "연결 결과가 기대와 다르다"
import json, sys
result = json.load(open(sys.argv[1], encoding="utf-8"))
assert result["choice"] == "attach" and result["setup_phases"] == ["choose", "working"], result
assert result["hermes_home"] == sys.argv[2], result["hermes_home"]
assert result["page"]["project"] == "샘플 · 담소 티 봄 정기배송", result["page"]
PY
launch again "$app/Contents/MacOS/Haven"
expect again attached true
grep -q '"choice": "attach"' "$out/again/result.json" || fail "연결 방식을 기억하지 않았다"
[ ! -e "$HAVEN_HOME/runtime" ] || fail "앱이 Haven 전용 런타임을 만들었다"
mkdir -p "$captures"
cp "$out/attach/page.png" "$captures/path-b-attach.png"
cp "$out/captures/path-b-hermes-before.png" "$out/captures/path-b-hermes-approved.png" "$captures/"

say "제거: hermes haven uninstall → hermes plugins remove"
"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
haven_profiles="$(cd "$HERMES_HOME/profiles" && ls -d haven-* | tr '\n' ' ')"
hermes haven uninstall
settings >"$out/settings-after-uninstall.txt"
if cmp -s "$out/before/config.yaml" "$HERMES_HOME/config.yaml"; then
    echo "hermes haven uninstall 뒤: config.yaml 이 설치 전과 같다"
else
    echo "hermes haven uninstall 뒤: config.yaml 이 아직 다르다(hermes plugins install 이 적은 플러그인 켬 표시는 plugins remove 가 지운다):"
    diff "$out/before/config.yaml" "$HERMES_HOME/config.yaml" || true
fi
hermes plugins remove haven-marketing 2>&1 | tail -2
settings >"$out/settings-after.txt"

say "파일 비교 (1) 원본 비교: Hermes 설정 파일이 설치 전과 바이트까지 같은가"
# 바이트 비교의 결과를 있는 그대로 낸다(다르면 "다르다"). 통과 여부는 아래 (2)가 정한다(PRD §10의 1 (c), 운영자 확정 2026-12-13):
# 설치 전에 있던 설정 파일은 Hermes가 스스로 적는 기록 말고는 같고, 새로 남는 것은 Hermes 자신의 표식·잠금 파일뿐이어야 한다.
# 다른 것이 정확히 (2)의 목록일 때만 통과하고, 목록 밖의 차이는 하나라도 실패다.
same=yes
cmp "$out/before/.env" "$HERMES_HOME/.env" || fail ".env 가 설치 전과 다르다"
cmp -s "$out/before/config.yaml" "$HERMES_HOME/config.yaml" || same=no
listing="$(diff "$out/settings-before.txt" "$out/settings-after.txt" | grep '^[<>]' || true)"
[ -z "$listing" ] || same=no
total="$(wc -l <"$out/settings-before.txt" | tr -d ' ')"
if [ "$same" = yes ]; then
    echo "원본 비교: 같다. 설정 파일 ${total}개가 전부 설치 전과 같다 (config.yaml $(shasum -a 256 "$HERMES_HOME/config.yaml" | cut -c1-16)…)"
else
    echo "원본 비교: 다르다"
fi

say "파일 비교 (2) 진단: 다른 것이 Hermes가 스스로 남기는 기록뿐인가"
# Hermes가 스스로 남기는 기록(고정판에서 본 것 전부. PRD §10의 1 (c)가 가리키는 것이 이 목록이다). 이 목록 밖의 차이는 하나라도 있으면 실패다:
#   - config.yaml: gateway 아래 `multiplex_profiles: true` 한 줄의 추가(프로필이 둘 이상이 된 뒤의 첫 게이트웨이 기동에서
#     Hermes가 적는다. hermes_cli/gateway_multiplex_mode.py). 있던 줄의 수정·삭제는 받지 않는다.
#   - profiles/.deleted/<Haven이 만든 프로필 이름>: Hermes의 프로필 삭제 표식. 내용은 "deleted" 한 줄.
#   - cron/.jobs.lock, cron/.tick.lock: 예약 작업의 0바이트 잠금 파일.
own=""
config_diff="$(diff "$out/before/config.yaml" "$HERMES_HOME/config.yaml" | grep '^[<>]' || true)"
if [ -n "$config_diff" ]; then
    [ "$config_diff" = ">   multiplex_profiles: true" ] || { echo "$config_diff"; fail "config.yaml 에 Hermes의 한 줄 말고 다른 차이가 있다"; }
    at="$(grep -n '^  multiplex_profiles: true$' "$HERMES_HOME/config.yaml" | cut -d: -f1)"
    [ "$(head -n "$at" "$HERMES_HOME/config.yaml" | grep -E '^[A-Za-z_]+:' | tail -1)" = "gateway:" ] || fail "더해진 줄이 gateway 아래가 아니다"
    own="config.yaml ${at}행 gateway.multiplex_profiles: true"
fi
while IFS= read -r line; do
    [ -n "$line" ] || continue
    item="${line:68}"
    case "$line" in
        "< "*|"> "*) [ "$item" != config.yaml ] || continue ;;
    esac
    case "$line" in
        "< "*) fail "설치 전에 있던 설정 파일이 없어졌거나 내용이 달라졌다: $item" ;;
    esac
    case "$item" in
        profiles/.deleted/haven-*)
            echo " $haven_profiles " | grep -q " ${item#profiles/.deleted/} " || fail "Haven이 만들지 않은 프로필의 삭제 표식이다: $item"
            [ "$(cat "$HERMES_HOME/$item")" = deleted ] || fail "삭제 표식의 내용이 다르다: $item" ;;
        cron/.jobs.lock|cron/.tick.lock)
            [ ! -s "$HERMES_HOME/$item" ] || fail "잠금 파일에 내용이 있다: $item" ;;
        *) fail "설치 전에 없던 파일이 남았다: $item" ;;
    esac
    own="${own:+$own, }$item"
done <<<"$listing"
if [ -z "$own" ]; then
    echo "진단: 다른 것이 없다"
else
    echo "진단: 다른 것은 전부 Hermes가 스스로 남긴 기록이다(Haven은 자기가 쓰지 않은 것을 지우지 않는다): $own"
    echo "진단: 설치 전의 설정 파일 ${total}개 가운데 config.yaml 을 뺀 $((total - 1))개는 SHA-256 이 같다"
fi
[ ! -e "$HERMES_HOME/plugins/haven-marketing" ] && [ -z "$(ls -d "$HERMES_HOME"/profiles/haven-* 2>/dev/null)" ] || fail "플러그인이나 프로필이 남았다"
echo "남는 것(Haven 데이터, 사용자가 지운다): $(ls "$HAVEN_HOME" | tr '\n' ' ')"

check_real_account "끝"
echo "실제 계정 검사 대상($(echo "$real_before" | wc -l | tr -d ' ')개 경로): 실행 전후 같음"
[ "$(launchctl list | grep -i -E "hermes|haven" || true)" = "$launchd_before" ] || fail "launchctl 목록이 바뀌었다"
cleanup
trap - EXIT
# 같은 HOME에서 다시 돌 수 있게 이 검증이 만든 것을 치운다(Hermes 설치와 결과 폴더 $out 은 남긴다).
"$E2E_SCRIPTS/remove-temp.sh" "$HAVEN_HOME" "$source_repo"
echo
# 같은 HOME에서 두 번째로 돌면 Hermes의 기록이 이미 있어서 원본 비교가 같다. 첫 설치(새 HOME)에서는 다르다.
if [ "$same" = yes ]; then
    echo "e2e-path-b: 통과 (원본 비교: 같다)"
else
    echo "e2e-path-b: 통과 (원본 비교: 다르다. 다른 것은 Hermes가 스스로 남긴 기록뿐이다)"
fi
