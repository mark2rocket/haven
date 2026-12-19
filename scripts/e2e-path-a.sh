#!/usr/bin/env bash
# Path A 인수 검증(AC1, 서명 제외): Hermes가 없는 새 격리 HOME에서, 서명 없는 Haven 앱이
# Hermes를 설치·기동하고 모델을 연결한 뒤 샘플 프로젝트 화면까지 가는지 본다. 걸린 시간을 적는다.
#
#   HOME=$(scripts/new-home.sh) scripts/e2e-path-a.sh
#
# 하는 일
#   1. 앱을 묶는다(electron-builder: .app 과 DMG). DMG는 마운트하지 않고 hdiutil 로 검사만 한다.
#   2. .app 을 격리 HOME의 Applications 로 복사해 거기서 띄운다(이 기기의 /Applications 는 쓰지 않는다).
#   3. 앱이 준비 화면을 거쳐 Hermes(고정 커밋)를 깔고, 플러그인을 ~/.haven/plugin 으로 복사해 잇고,
#      가짜 모델 공급자(scripts/fake-llm.py)로 "AI 계정"을 연결하고, 샘플 프로젝트가 열린 Haven 화면을 띄운다.
#   4. 로그인 자동 시작을 켜고 끈다: 격리 HOME의 Library/LaunchAgents 파일만 본다(launchctl 로 등록하지 않는다).
#   5. 샘플을 지운 뒤, 넣지 못할 때(계속·샘플 없이 계속), 넣다가 끊긴 뒤에 앱을 다시 띄워 본다. 게이트웨이는 내려가지 않아야 한다.
#      만드는 자리에 누구 것인지 모르는 것이 있으면 샘플 스크립트가 아무것도 지우지 않고 멈추는지도 본다.
#   6. scripts/haven-uninstall.sh 로 되돌린다.
#
# 새 macOS 사용자 계정 대신 새 격리 HOME을 쓴다. 다른 점: 키체인·Gatekeeper·TCC 권한 창·로그인 항목의 실제 동작은 보지 못한다.
# 실제 계정을 지키는 바깥 샌드박스의 까닭과 한계(--no-sandbox)는 scripts/e2e-desktop.sh 머리말에 있다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
[ ! -e "$HAVEN_HOME" ] && [ ! -e "$HOME/.hermes" ] || fail "Hermes도 Haven도 없는 새 HOME에서만 돈다: HOME=\$(scripts/new-home.sh)"
desktop="$HAVEN_REPO_ROOT/desktop"
out="$HOME/e2e-path-a"
captures="$HAVEN_REPO_ROOT/docs/captures/m5"
fake_pid=""
cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    if [ -n "$fake_pid" ]; then kill "$fake_pid" 2>/dev/null || true; wait "$fake_pid" 2>/dev/null || true; fi
    "$E2E_SCRIPTS/remove-temp.sh" "$desktop/dist"
}
trap cleanup EXIT
. "$E2E_SCRIPTS/e2e-desktop-lib.sh"
real_before="$(real_account_state)"
launchd_before="$(launchctl list | grep -i -E "hermes|haven" || true)"

say "앱 묶기 (electron-builder: 서명 없는 .app 과 DMG)"
[ -x "$desktop/node_modules/.bin/electron" ] || (cd "$desktop" && npm ci --no-fund --no-audit)
build_started=$(date +%s)
(cd "$desktop" && CFFIXED_USER_HOME="$HOME" CSC_IDENTITY_AUTO_DISCOVERY=false npm run dmg --silent)
build_seconds=$(( $(date +%s) - build_started ))
built="$(ls -d "$desktop"/dist/mac*/Haven.app | head -1)"
dmg="$(ls "$desktop"/dist/*.dmg | head -1)"
[ -d "$built" ] && [ -f "$dmg" ] || fail "앱 묶음이나 DMG가 없다"

say "DMG 검사 (마운트하지 않는다)"
hdiutil verify "$dmg" 2>&1 | tail -1
hdiutil imageinfo "$dmg" | grep -E "^Format( Description)?:|^[[:space:]]+(Total Bytes|Compressed Ratio):" || true
echo "DMG: $(basename "$dmg") $(du -h "$dmg" | cut -f1), sha256 $(shasum -a 256 "$dmg" | cut -c1-16)…"
codesign -dv "$built" 2>&1 | grep -E "Signature|TeamIdentifier|Identifier=" || true
resources="$built/Contents/Resources/haven"
ls "$resources" "$resources/scripts"
[ "$(ls "$resources/plugin/skills" | wc -l | tr -d ' ')" = 11 ] || fail "묶음의 기본 스킬이 11개가 아니다"
[ -f "$resources/plugin/samples/project/sample.json" ] && [ -d "$resources/plugin/profiles" ] || fail "묶음에 샘플 자료나 프로필이 없다"
[ ! -e "$resources/plugin/tests" ] || fail "묶음에 테스트가 들어갔다"

say "앱을 격리 HOME의 Applications 로 복사 (DMG에서 끌어다 놓는 것의 대역)"
mkdir -p "$HOME/Applications"
cp -R "$built" "$HOME/Applications/Haven.app"
app="$HOME/Applications/Haven.app"

model_key="haven-e2e-$(date +%s)"   # 진짜 키가 아니다. 가짜 공급자는 이 값이 없는 요청을 401 로 거부한다
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$out/model.port" --log "$out/model.log" --key "$model_key" &
fake_pid=$!
wait_for 10 "가짜 모델 공급자" test -s "$out/model.port"
model_url="http://127.0.0.1:$(cat "$out/model.port")/v1"

say "처음 실행: 준비 화면 → Hermes 설치·기동 → 모델 연결 → 1인 선택(권한 보류) → 샘플 프로젝트 화면"
HAVEN_DESKTOP_E2E_TEAM_MODE=solo HAVEN_DESKTOP_E2E_MODEL_URL="$model_url" HAVEN_DESKTOP_E2E_MODEL_NAME=haven-fake HAVEN_MODEL_API_KEY="$model_key" \
    HAVEN_DESKTOP_E2E_VISITS='[{"name":"sample-home","steps":[{"click":"프로젝트"}],"expect":"미디어 플랜"}]' \
    HAVEN_DESKTOP_E2E_AUTOSTART=on launch first "$app/Contents/MacOS/Haven"
expect first installed true
python3 - "$out/first/result.json" "$HOME" <<'PY' || fail "처음 실행의 결과가 기대와 다르다"
import json, sys
result, home = json.load(open(sys.argv[1], encoding="utf-8")), sys.argv[2]
assert result["choice"] == "managed" and result["setup_phases"] == ["choose", "working", "model", "working", "team", "complete"], result["setup_phases"]
assert result["hermes_home"] == home + "/.haven/runtime"
page = result["page"]
assert page["project"] == "샘플 · 담소 티 봄 정기배송", page["project"]
assert page["chatHome"], "샘플의 첫 화면이 채팅이 아니다"
sample = result["visits"][0]
assert sample["ok"] and "미디어 플랜" in sample["text"] and "승인" in sample["text"], sample["text"][:400]
assert result["autostart"] == {"file": home + "/Library/LaunchAgents/com.haven.desktop.login.plist", "enabled": True}
print(f"앱 시작부터 샘플 프로젝트 화면까지: {result['elapsed_ms'] / 1000:.0f}초")
PY
[ "$(wc -c <"$out/first/setup.png")" -gt 2000 ] || fail "준비 화면 캡처가 비었다"
mkdir -p "$captures" "$HAVEN_REPO_ROOT/docs/captures/team"
cp "$out/first/solo.png" "$HAVEN_REPO_ROOT/docs/captures/team/path-a.png"
[ "$(api GET /settings | pick team_mode)" = solo ] || fail "1인 모드가 저장되지 않았다"
api GET /access | node -e '
const grants = JSON.parse(require("fs").readFileSync(0)).body.grants.filter(g => g.agent === "cmo")
if (!grants.length || grants.some(g => g.level !== "none")) process.exit(1)
' || fail "동의 없이 CMO에게 권한을 주었다"
cp "$out/first/sample-home.png" "$captures/path-a-sample.png"
cp "$out/first/setup.png" "$captures/path-a-setup.png"

say "설치 결과: 고정 커밋, 잠금, 복사한 플러그인, 스킬 11개, 모델 연결, 샘플의 내 차례·완료"
hermes --version | head -1
[ "$(git -C "$HERMES_INSTALL_DIR" rev-parse HEAD)" = "$HERMES_PIN_COMMIT" ] || fail "앱이 깐 Hermes가 고정 커밋이 아니다"
[ "$(cat "$HERMES_HOME/.managed")" = haven ] || fail "런타임이 잠기지 않았다"
[ "$(readlink "$HERMES_HOME/plugins/haven-marketing")" = "$HAVEN_HOME/plugin" ] || fail "플러그인이 ~/.haven/plugin 을 가리키지 않는다"
[ -z "$(find "$app/Contents/Resources/haven" -name __pycache__)" ] || fail "앱 묶음 안에 __pycache__ 가 생겼다"
skills="$(hermes -p haven-cmo skills list 2>&1 | grep -c 'haven-' || true)"
[ "$skills" = 11 ] || fail "CMO 프로필에 보이는 Haven 스킬이 11개가 아니다: $skills"
echo "CMO 프로필의 Haven 스킬: ${skills}줄"
hermes haven model --status
hermes haven model --status | grep -q "\"base_url\": \"$model_url\", \"model\": \"haven-fake\", \"has_key\": true" || fail "모델 연결이 적히지 않았다"
for config in "$HERMES_HOME/config.yaml" "$HERMES_HOME"/profiles/haven-*/config.yaml; do
    [ "$(stat -f %Lp "$config")" = 600 ] || fail "키가 든 설정 파일을 남이 읽을 수 있다: $config ($(stat -f %Lp "$config"))"
done
echo "키가 든 설정 파일 5개: 권한 600"
require_gateway

say "연결한 모델로 한 턴: Hermes가 저장한 키를 실어 보낸다(가짜 공급자는 키가 틀리면 401)"
node "$E2E_SCRIPTS/e2e-chat.js" haven-cmo 'HAVEN_SAY 연결을 확인했습니다.' | python3 -c '
import json, sys
turn = json.load(sys.stdin)
assert "연결을 확인했습니다." in turn["text"], turn
print("CMO의 답:", turn["text"].strip()[:60])' || fail "연결한 모델로 한 턴이 돌지 않았다"
python3 - "$out/model.log" <<'PY' || fail "Hermes가 저장한 키로 모델을 부르지 않았다"
import json, sys
entries = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
turns = [entry for entry in entries if "HAVEN_SAY" in json.dumps(entry["request"].get("messages", []), ensure_ascii=False)]
assert turns and all(entry["key_ok"] for entry in entries), [(entry["key_ok"], entry["decision"]) for entry in entries][:5]
print(f"가짜 공급자가 받은 요청 {len(entries)}건(시험 호출 1건 + 에이전트 턴 {len(turns)}건): 전부 저장한 키를 실어 보냈다")
PY
[ "$(api GET /projects | pick projects.0.slug)" = sample ] || fail "샘플 프로젝트가 없다"
api GET "/inbox?project=sample" | python3 -c '
import json, sys
body = json.load(sys.stdin)["body"]
mine = [(item["tag"], item.get("type")) for item in body["items"]]
unread = sorted(item["type"] for item in body["unread"])
assert mine == [("approval", "media_plan")] and unread == ["content_plan", "research"], (mine, unread)
print("내 차례:", mine, "· 완료·안 읽음:", unread)' || fail "샘플의 홈이 flow.md §1 의 끝 상태가 아니다"
# 샘플의 승인은 사람이 한 것이 아니다: 로그에 사람의 줄이 없고, 승인된 버전마다 승인한 주체가 설치 절차(system)다.
python3 - "$HAVEN_HOME/workspaces/sample/state_log.jsonl" <<'PY' || fail "샘플의 로그에 사람의 줄이 있거나 설치 절차의 표시가 없다"
import json, sys
lines = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
marks = {(line["actor"], line["origin"]) for line in lines}
approvals = [line for line in lines if line["action"] == "approval.resolved"]
assert marks == {("system", "sample")} and approvals and lines[-1]["action"] == "sample.seeded", (marks, lines[-1]["action"])
print(f"sample log: {len(lines)} lines, all actor=system origin=sample, approvals by the installer: {len(approvals)}")
PY
api GET "/projects/sample/artifacts" | python3 -c '
import json, sys
approved = [version["approved_by"] for item in json.load(sys.stdin)["body"]["artifacts"] for version in item["versions"] if version["status"] == "approved"]
assert approved and set(approved) == {"system"}, approved
print("승인된 버전", len(approved), "개의 approved_by:", sorted(set(approved)))' || fail "샘플의 승인이 설치 절차의 것으로 표시되지 않았다"
[ -z "$(ls -A "$HAVEN_HOME/seed")" ] || fail "샘플을 만든 자리(~/.haven/seed)가 비어 있지 않다: $(ls -A "$HAVEN_HOME/seed")"

say "로그인 자동 시작: 격리 HOME의 파일로만 (launchctl 로 등록하지 않는다)"
agent="$HOME/Library/LaunchAgents/com.haven.desktop.login.plist"
plutil -lint "$agent"
grep -q "<string>$app</string>" "$agent" || fail "자동 시작 파일이 이 앱을 가리키지 않는다"
[ "$(launchctl list | grep -i -E "hermes|haven" || true)" = "$launchd_before" ] || fail "launchctl 목록이 바뀌었다"

say "다시 실행: 묻지 않고 연결만 한다. 자동 시작을 끄면 파일이 없어진다"
HAVEN_DESKTOP_E2E_VISITS='[{"name": "sample-approvals", "steps": [{"click": "프로젝트"}, {"click": "산출물"}], "expect": "승인 · 샘플(설치가 넣음)"}]' \
    HAVEN_DESKTOP_E2E_AUTOSTART=off launch second "$app/Contents/MacOS/Haven"
expect second attached true
python3 - "$out/second/result.json" <<'PY' || fail "산출물 목록이 샘플의 승인을 설치가 넣은 것으로 보이지 않는다"
import json, sys
(visit,) = json.load(open(sys.argv[1], encoding="utf-8"))["visits"]
assert visit["ok"], (visit.get("missing"), visit["text"][:300])
PY
cp "$out/second/sample-approvals.png" "$captures/path-a-sample-approvals.png"
grep -q '"setup_phases": \[\s*"working"\s*\]' <(tr -d '\n' <"$out/second/result.json") || fail "다시 실행인데 무언가를 물었다"
[ ! -e "$agent" ] || fail "자동 시작을 껐는데 파일이 남았다"

say "모델 키가 남은 자리: 설정 파일 다섯 곳과 Hermes가 그 파일을 떠 둔 사본뿐 (로그·대화 기록·앱의 결과 파일에는 없다)"
# 받는 자리: 루트와 Haven 프로필의 config.yaml, 그리고 Hermes가 설정 파일을 읽을 때마다 스스로 떠 두는 사본
# (<같은 폴더>/backups/config/config.yaml.*). 전부 권한 600 이어야 한다. 그 밖에서 키가 나오면 실패다.
# Hermes를 설치한 폴더(코드와 가상 환경)는 뺀다: 키가 들어갈 자리가 아니고 수 GB다.
found="$(find "$HOME" -path "$HERMES_INSTALL_DIR" -prune -o -type f -print0 | xargs -0 grep -l -a -F -- "$model_key" 2>/dev/null | LC_ALL=C sort || true)"
configs=0 copies=0
while IFS= read -r file; do
    [ -n "$file" ] || continue
    case "${file#"$HERMES_HOME"/}" in
        config.yaml|profiles/haven-*/config.yaml) configs=$((configs + 1)) ;;
        backups/config/config.yaml.*|profiles/haven-*/backups/config/config.yaml.*) copies=$((copies + 1)) ;;
        *) echo "$found"; fail "모델 키가 설정 파일 밖에 남았다: $file" ;;
    esac
    [ "$(stat -f %Lp "$file")" = 600 ] || fail "키가 든 파일의 권한이 600 이 아니다: $file"
done <<<"$found"
[ "$configs" = 5 ] || fail "키가 든 설정 파일이 다섯 개가 아니다: $configs"
echo "키가 든 파일: 루트와 Haven 프로필의 config.yaml ${configs}개, Hermes가 떠 둔 그 사본 ${copies}개. 전부 권한 600, 그 밖에는 없다"

say "샘플은 준비와 따로다: 지운 샘플은 다시 생기지 않고, 넣지 못해도 앱은 열리며, 끊긴 것은 다음 실행이 온전히 넣는다 (게이트웨이는 내리지 않는다)"
# 앱은 샘플이 아직 없을 때(넣었다는 표식도, 그 이름의 프로젝트도 없을 때) 켤 때마다 한 번 묶인 hermes-sample.sh 를 돌린다(부록 A).
sample_script="$app/Contents/Resources/haven/scripts/hermes-sample.sh"
mark="$HAVEN_HOME/sample.json"
gateway_pid() { sed -n 's/.*"pid"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$HERMES_HOME/gateway.pid" | head -1; }
phases() { python3 -c 'import json, sys; print(",".join(json.load(open(sys.argv[1], encoding="utf-8"))["setup_phases"]))' "$out/$1/result.json"; }
same_gateway() { [ "$(gateway_pid)" = "$pid" ] || fail "$1: 게이트웨이가 내려갔다 다시 떴다"; }
sample_whole() {
    api GET "/inbox?project=sample" | python3 -c '
import json, sys
body = json.load(sys.stdin)["body"]
assert (len(body["items"]), len(body["unread"])) == (1, 2), (body["items"], body["unread"])' || fail "$1: 샘플의 홈이 내 차례 1 · 완료·안 읽음 2 가 아니다"
    [ "$(find "$HAVEN_HOME/workspaces/sample" -name data.json | wc -l | tr -d ' ')" = 7 ] || fail "$1: 샘플의 산출물 버전이 7개가 아니다"
}
require_gateway
grep -q '"seeded"' "$mark" || fail "샘플을 넣었다는 표식이 없다"
pid="$(gateway_pid)"
mkdir "$HOME/aside" "$HOME/elsewhere"
echo "남의 것" >"$HOME/elsewhere/keep.txt"

# (1) 사람이 샘플을 지웠다(표식은 남아 있다): 다시 만들지 않는다.
mv "$HAVEN_HOME/workspaces/sample" "$HOME/aside/removed"
launch removed "$app/Contents/MacOS/Haven"
expect removed attached true
[ ! -e "$HAVEN_HOME/workspaces/sample" ] && [ "$(phases removed)" = working ] || fail "지운 샘플을 다시 만들었거나 무언가를 물었다: $(phases removed)"
same_gateway "지운 샘플"
echo "(1) 지운 샘플은 다시 생기지 않는다"

# (2) 아직 넣지 못한 설치인데 만들 수 없다(만드는 자리가 다른 폴더를 가리키는 링크다): 까닭을 알리고 샘플 없이 연다.
rm -f "${mark:?}"
rmdir "$HAVEN_HOME/seed"
ln -s "$HOME/elsewhere" "$HAVEN_HOME/seed"
launch blocked "$app/Contents/MacOS/Haven"
expect blocked attached true
[ "$(phases blocked)" = working,sample ] || fail "샘플을 넣지 못한 것을 화면에 알리지 않았다: $(phases blocked)"
[ "$(wc -c <"$out/blocked/sample-failed.png")" -gt 2000 ] || fail "알림 화면의 캡처가 비었다"
cp "$out/blocked/sample-failed.png" "$captures/path-a-sample-failed.png"
[ ! -e "$HAVEN_HOME/workspaces/sample" ] && [ ! -e "$mark" ] || fail "넣지 못했는데 샘플이나 표식이 있다"
[ "$(ls "$HOME/elsewhere")" = keep.txt ] || fail "링크가 가리키는 폴더를 건드렸다"
same_gateway "샘플을 넣지 못한 실행"
echo "(2) 샘플을 넣지 못해도 앱은 열린다: 화면에 알리고(계속), 표식은 쓰지 않는다"

# (3) 다음 실행도 넣지 못한다. 이번에는 "샘플 없이 계속"을 누른다: 건너뜀 표식을 쓰고, 만들 수 있게 된 뒤에도 더 해 보지 않는다.
HAVEN_DESKTOP_E2E_SAMPLE=skip launch skipped "$app/Contents/MacOS/Haven"
expect skipped attached true
[ "$(phases skipped)" = working,sample ] || fail "다음 실행에 한 번 더 해 보지 않았다: $(phases skipped)"
grep -q '"skipped"' "$mark" || fail "건너뜀 표식이 없다"
rm -f "${HAVEN_HOME:?}/seed"
launch after-skip "$app/Contents/MacOS/Haven"
expect after-skip attached true
[ ! -e "$HAVEN_HOME/workspaces/sample" ] && [ "$(phases after-skip)" = working ] || fail "건너뛴 뒤에 샘플을 다시 넣어 봤다: $(phases after-skip)"
same_gateway "건너뛴 뒤"
echo "(3) 샘플 없이 계속: 건너뜀 표식 뒤로는 넣어 보지 않는다"

# (4) 만드는 자리에 누구 것인지 알 수 없는 것이 있다(표식 이름으로 놓인 링크, 두 폴더 안의 남의 파일): 샘플 스크립트는 실패하고 아무것도 지우지 않는다.
rm -f "${mark:?}"
mkdir -p "$HAVEN_HOME/seed/workspaces/mine" "$HAVEN_HOME/seed/db"
echo "내 것 1" >"$HAVEN_HOME/seed/workspaces/mine/keep.txt"
echo "내 것 2" >"$HAVEN_HOME/seed/db/haven.sqlite-backup"
echo "내 것 3" >"$HAVEN_HOME/seed/keep.txt"
ln -s "$HOME/elsewhere/keep.txt" "$HAVEN_HOME/seed/.haven-seed"
seed_listing() {
    (cd "$HAVEN_HOME/seed" && find . | sort | while read -r entry; do
        if [ -L "$entry" ]; then echo "$entry -> $(readlink "$entry")"
        elif [ -f "$entry" ]; then echo "$entry $(shasum -a 256 <"$entry")"
        else echo "$entry/"; fi
    done)
    shasum -a 256 <"$HOME/elsewhere/keep.txt"
}
seed_before="$(seed_listing)"
[ -d "$HAVEN_HOME/seed" ] && [ ! -L "$HAVEN_HOME/seed" ] || fail "이 경우는 seed 가 실제 폴더일 때를 본다"
if bash "$sample_script" >"$out/sample-unclear.log" 2>&1; then fail "누구 것인지 모르는 것이 있는데 샘플 스크립트가 성공으로 끝났다"; fi
grep -q "seed/.haven-seed.*알 수 없어 건드리지 않는다" "$out/sample-unclear.log" || fail "멈춘 까닭을 알리지 않았다: $(tail -3 "$out/sample-unclear.log")"
[ "$(seed_listing)" = "$seed_before" ] || fail "설치가 쓰지 않은 것이 바뀌었다: $(seed_listing)"
[ ! -e "$mark" ] && [ ! -e "$HAVEN_HOME/workspaces/sample" ] || fail "멈췄는데 샘플이나 표식이 있다"
rm -f "${HAVEN_HOME:?}/seed/.haven-seed" "${HAVEN_HOME:?}/seed/keep.txt" "${HAVEN_HOME:?}/seed/workspaces/mine/keep.txt" "${HAVEN_HOME:?}/seed/db/haven.sqlite-backup"
rmdir "$HAVEN_HOME/seed/workspaces/mine" "$HAVEN_HOME/seed/workspaces" "$HAVEN_HOME/seed/db"
echo "(4) 만드는 자리의 소유 불명: 실패로 끝나고 링크·남의 파일 넷이 그대로다"

# (5) 넣다가 끊겼다: 샘플의 project.json 이 생긴 순간 샘플 스크립트의 프로세스 그룹을 통째로 죽인다. 표식이 없으니 다음 실행이 온전히 넣는다.
python3 - "$sample_script" "$HAVEN_HOME/seed/workspaces/sample/project.json" <<'PY' || fail "샘플을 만드는 도중에 끊지 못했다"
import os, signal, subprocess, sys, time
script, staged = sys.argv[1:]
child = subprocess.Popen(["bash", script], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
deadline = time.time() + 120
while not os.path.exists(staged):
    assert child.poll() is None, f"the sample script ended before it started the sample: {child.returncode}"
    assert time.time() < deadline, "the sample was not started in time"
    time.sleep(0.002)
os.killpg(child.pid, signal.SIGKILL)
print("sample script process group killed:", child.wait())
PY
[ ! -e "$mark" ] && [ ! -e "$HAVEN_HOME/workspaces/sample" ] || fail "끊긴 설치가 표식이나 덜 만든 샘플을 남겼다"
[ -f "$HAVEN_HOME/seed/workspaces/sample/project.json" ] || fail "끊긴 흔적이 설치 전용 자리에 없다"
launch recovered "$app/Contents/MacOS/Haven"
expect recovered attached true
[ "$(phases recovered)" = working ] || fail "넣을 수 있었는데 무언가를 물었다: $(phases recovered)"
sample_whole "끊긴 뒤 다시 실행"
grep -q '"seeded"' "$mark" || fail "다 넣었는데 표식이 없다"
[ -z "$(ls -A "$HAVEN_HOME/seed")" ] || fail "샘플을 만든 자리가 비어 있지 않다: $(ls -A "$HAVEN_HOME/seed")"
same_gateway "끊긴 뒤 다시 실행"
echo "(5) 끊긴 뒤 다시 실행: 표식이 없어 다시 넣고 샘플이 온전하다. 게이트웨이는 그대로다(pid $pid)"

say "제거: 게이트웨이를 내리고 Haven이 Hermes에 쓴 것을 되돌린다. 워크스페이스는 남는다"
HAVEN_DESKTOP_E2E_AUTOSTART=on launch third "$app/Contents/MacOS/Haven"
[ -f "$agent" ] || fail "자동 시작 파일이 없다"
HAVEN_ALLOW_REAL_HOME=1 bash "$app/Contents/Resources/haven/scripts/haven-uninstall.sh"
[ ! -e "$agent" ] && [ ! -e "$HAVEN_HOME/state.json" ] || fail "제거 뒤에 자동 시작 파일이나 설치 기록이 남았다"
[ -z "$(ls -d "$HERMES_HOME"/profiles/haven-* 2>/dev/null)" ] || fail "제거 뒤에 Haven 프로필이 남았다"
[ -f "$HAVEN_HOME/workspaces/sample/project.json" ] || fail "제거가 워크스페이스를 지웠다"
[ ! -S "$HERMES_HOME/gateway.sock" ] || fail "제거 뒤에 게이트웨이가 떠 있다"

check_real_account "끝"
echo "실제 계정 검사 대상($(echo "$real_before" | wc -l | tr -d ' ')개 경로): 실행 전후 같음"
[ "$(launchctl list | grep -i -E "hermes|haven" || true)" = "$launchd_before" ] || fail "launchctl 목록이 바뀌었다"
cleanup
trap - EXIT
echo
echo "e2e-path-a: 통과 (앱 묶기 ${build_seconds}초, 설치부터 샘플 화면까지는 위의 줄)"
