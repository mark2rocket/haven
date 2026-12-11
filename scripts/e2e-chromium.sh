#!/usr/bin/env bash
# 내장 브라우저 실검증(부록 K): 리서치 도구가 실제 Chromium(Hermes가 격리 경로에 받은 것)으로 고정 페이지를 읽는지 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-chromium.sh
#
# - 페이지는 evals/pages 의 고정 HTML 을 이 스크립트의 로컬 HTTP 서버가 낸다. 외부 인터넷, 로그인, 입력이 없다.
# - 모델 자리에는 scripts/fake-llm.py 를 둔다(리서처에게 도구 한 번을 시킨다).
# - Chromium 은 Hermes가 임시 프로필(HERMES_HOME/cache/browser/chromium)로 띄운다. macOS 앱은 HOME 을 바꿔도 환경설정을
#   실제 계정의 ~/Library 에 쓰므로(M0 사고), scripts/e2e-desktop.sh 와 같은 바깥 샌드박스 안에서 게이트웨이와 에이전트
#   명령을 돌리고 실행 전후로 실제 계정의 관련 경로가 그대로인지 검사한다.
# - 격리 프로필의 Hermes 설정 browser.chromium_args 로 두 가지를 준다: --no-sandbox(바깥 샌드박스 안에서는 Chromium 이
#   자기 샌드박스를 다시 걸 수 없다. 출시 설정과 그 점이 다르다), 시험용 호스트 이름을 로컬 서버로 잇는 이름 풀이 규칙.
#   Haven 의 URL 검사는 그대로 돈다: 내부 주소를 적은 URL 은 Chromium 을 띄우기도 전에 거부된다.
# 확인하는 것: 글·제목·링크·원문·화면 캡처가 증거로 남는다, 페이지 스크립트는 돌지 않는다, 요청은 그 페이지의 GET 뿐이다,
# 끝난 뒤 Chromium 프로세스가 남지 않는다, 실제 계정의 ~/Library 는 바뀌지 않는다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
[ "$(uname)" = Darwin ] || fail "이 검증은 macOS 의 바깥 샌드박스(sandbox-exec)를 쓴다"

out="$HAVEN_HOME/e2e-chromium"
log="$out/fake-llm.jsonl"
port_file="$out/fake-llm.port"
http_log="$out/pages-http.log"
host="research.haven-evals.example"
project="e2ec$(date +%s)"
state_log="$HAVEN_HOME/workspaces/$project/state_log.jsonl"
fake_pid=""
http_pid=""
real_home="$(cd "$(eval echo "~$(id -un)")" && pwd -P)"

# 읽을 때 내장 브라우저 연동의 상태가 설정에 적힌다. 끝나면 검증 전 상태로 되돌린다.
save_config "$HAVEN_HOME/config/connectors.json"
cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    [ -z "$http_pid" ] || kill "$http_pid" 2>/dev/null || true
    restore_config
}
trap cleanup EXIT

# 이 검증이 실제 계정에 남길 수 있는 경로들의 상태(있음/없음, 수정 시각, 크기). 내용은 읽지 않는다.
real_account_state() {
    local id path
    for id in com.google.chrome.for.testing org.chromium.Chromium; do
        for path in "Preferences/$id.plist" "Saved Application State/$id.savedState" "Caches/$id" "HTTPStorages/$id"; do
            printf '%s: %s\n' "$path" "$(stat -f '%m %z' "$real_home/Library/$path" 2>/dev/null || echo 없음)"
        done
    done
    for path in "Application Support/Google/Chrome for Testing" "Application Support/Chromium"; do
        printf '%s: %s\n' "$path" "$(stat -f '%m %z' "$real_home/Library/$path" 2>/dev/null || echo 없음)"
    done
}
sandboxed() { /usr/bin/sandbox-exec -f "$guard" "$@"; }
# 리서처에게 리서치 도구 한 번을 시킨다(바깥 샌드박스 안에서). 게이트웨이가 떠 있을 때만 한다(docs/m0-findings.md §5).
open_page() {
    require_gateway
    sandboxed "$HERMES_BIN" -p haven-researcher chat -q "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"$1\", \"screenshot\": true}" --oneshot -Q
}

say "준비: 바깥 샌드박스, 고정 페이지 서버, Hermes, 가짜 모델"
"$E2E_SCRIPTS/remove-temp.sh" "$out"
mkdir -p "$out"
make_real_account_guard "$out"
real_before="$(real_account_state)"
python3 -u -m http.server 0 --bind 127.0.0.1 --directory "$HAVEN_REPO_ROOT/evals/pages" >"$http_log" 2>&1 &
http_pid=$!
wait_for 10 "고정 페이지 서버 기동" grep -q "Serving HTTP" "$http_log"
http_port="$(sed -n 's/.*port \([0-9][0-9]*\).*/\1/p' "$http_log" | head -1)"
origin="http://$host:$http_port"
e2e_prepare
hermes haven setup --dispatch-interval 5 >/dev/null
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" &
fake_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port_file"
hermes -p haven-researcher config set model.provider custom >/dev/null
hermes -p haven-researcher config set model.base_url "http://127.0.0.1:$(cat "$port_file")/v1" >/dev/null
hermes -p haven-researcher config set model.default haven-fake >/dev/null
hermes -p haven-researcher config set model.api_key not-a-real-key >/dev/null
hermes -p haven-researcher config set browser.chromium_args "[\"--no-sandbox\", \"--host-resolver-rules=MAP $host 127.0.0.1\"]" >/dev/null
# 게이트웨이도 바깥 샌드박스 안에서 띄운다: Chromium 을 띄울 수 있는 프로세스는 전부 그 안에 있다.
mkdir -p "$HERMES_HOME/logs"
nohup /usr/bin/sandbox-exec -f "$guard" "$HERMES_BIN" gateway run >>"$HERMES_HOME/logs/haven-gateway.out" 2>&1 &
wait_for 60 "게이트웨이 준비" node "$HAVEN_REPO_ROOT/desktop/src/attach-cli.js" identify
api POST /projects "{\"slug\": \"$project\", \"name\": \"e2e 내장 브라우저\"}" | pick id
api GET "/projects/$project" | python3 -c '
import json, sys
settings = json.load(sys.stdin)["body"].get("settings") or {}
assert settings.get("research_browser", "auto") == "auto", settings
print("리서치 브라우저: auto(내장 브라우저, 로그인 세션 없음)")'

say "1. 내부 주소를 적은 URL 은 Chromium 을 띄우기 전에 거부된다"
open_page "http://127.0.0.1:$http_port/acme-report.html" | head -2
[ ! -e "$state_log" ] || ! grep -q '"evidence.saved"' "$state_log" || fail "내부 주소가 읽혔다"
grep -q '"reason":"internal"' "$state_log" || fail "내부 주소의 거부가 로그에 남지 않았다"
! grep -q "GET /" "$http_log" || fail "거부된 주소인데 페이지 서버에 요청이 갔다"
echo "거부됨(internal) · 페이지 서버에 요청 없음"

say "2. 실제 Chromium 으로 고정 페이지를 읽는다"
open_page "$origin/acme-report.html" | head -2
evidence_id="$(api GET "/projects/$project/evidence" | pick evidence.0.id)"
api GET "/evidence/$evidence_id" | python3 -c '
import json, sys
origin = sys.argv[1]
found = json.load(sys.stdin)["body"]
assert (found["level"], found["via"], found["sensitive"], found["source_uri"]) == ("L1", "builtin", False, f"{origin}/acme-report.html"), found
assert found["meta"]["error"] is None and found["meta"]["final_url"] == f"{origin}/acme-report.html", found["meta"]
assert "국내 러닝화 시장에서 점유율 12.5%를 기록했다" in found["text"], found["text"]
# 페이지의 스크립트는 제목을 바꾸려 한다. 스크립트 실행이 꺼져 있으므로 원래 제목 그대로다.
assert found["title"] == "Acme 연간 보고 2025", found["title"]
assert "document.title" not in found["text"], "스크립트 본문이 글에 섞였다"
assert set(found["meta"]["links"]) == {f"{origin}/acme-buyers.html", f"{origin}/rival-pricing.html"}, found["meta"]["links"]
assert found["has_snapshot"] and found["has_screenshot"], found
print("증거", found["id"], "· L1 · via builtin · 글", len(found["text"]), "자 · 링크 2개 · 원문과 화면 캡처 저장 · 페이지 스크립트는 돌지 않았다")' "$origin"
snapshot="$HAVEN_HOME/workspaces/$project/evidence/$evidence_id"
grep -q "<h1>Acme 연간 보고 2025</h1>" "$snapshot/snapshot.html" || fail "원문 스냅샷이 페이지의 HTML 이 아니다"
[ "$(wc -c <"$snapshot/screenshot.png")" -gt 2000 ] || fail "화면 캡처가 비었다"
[ "$(head -c 8 "$snapshot/screenshot.png" | xxd -p)" = 89504e470d0a1a0a ] || fail "화면 캡처가 PNG 가 아니다"

say "3. 대조: 읽은 글에 있는 인용구는 통과하고 없는 인용구는 떨어진다(계산기)"
api POST /calc/evidence.match "$(python3 - "$snapshot/text.txt" <<'PY'
import json, sys
text = open(sys.argv[1], encoding="utf-8").read()
print(json.dumps({"input": {"quote": "국내 러닝화 시장에서 점유율 12.5%를 기록했다", "text": text, "claim": "Acme 의 점유율은 12.5% 다"}}, ensure_ascii=False))
PY
)" | pick output.matched
api POST /calc/evidence.match "$(python3 - "$snapshot/text.txt" <<'PY'
import json, sys
text = open(sys.argv[1], encoding="utf-8").read()
print(json.dumps({"input": {"quote": "스크립트가 바꾼 제목이라는 문장은 페이지의 글에 없다", "text": text, "claim": None}}, ensure_ascii=False))
PY
)" | python3 -c '
import json, sys
output = json.load(sys.stdin)["body"]["output"]
assert output["matched"] is False and output["violations"][0]["kind"] == "quote_not_found", output
print("없는 인용구: quote_not_found")'

say "4. 페이지 서버가 받은 요청과 남은 프로세스"
python3 - "$http_log" <<'PY'
import re, sys
requests = re.findall(r'"([A-Z]+) (\S+) HTTP', open(sys.argv[1], encoding="utf-8").read())
assert requests, "페이지 서버에 요청이 오지 않았다"
assert all(method == "GET" for method, _ in requests), requests
paths = sorted({path for _, path in requests})
assert "/acme-report.html" in paths and set(paths) <= {"/acme-report.html", "/favicon.ico"}, paths
print("페이지 서버가 받은 요청:", ", ".join(f"GET {path}" for path in paths), "· 링크된 다른 페이지는 열지 않았다")
PY
python3 - "$log" <<'PY'
import json, sys
banned = {"browser_navigate", "browser_click", "browser_type", "browser_exec", "browser_cdp", "web_search", "web_extract", "terminal"}
seen = None
for raw in open(sys.argv[1], encoding="utf-8"):
    tools = {tool["function"]["name"] for tool in json.loads(raw)["request"].get("tools") or []}
    if "haven_research_open" in tools:
        assert not (tools & banned), f"리서처에게 금지 도구가 보였다: {sorted(tools & banned)}"
        seen = tools
assert seen, "리서처의 모델 요청이 기록되지 않았다"
print("리서처 채팅에 보인 도구:", ", ".join(sorted(seen)))
PY
"$E2E_SCRIPTS/hermes-stop.sh"
if pgrep -f "$HERMES_HOME/" >/dev/null; then fail "Chromium 이나 Hermes 프로세스가 남았다: $(pgrep -fl "$HERMES_HOME/" | head -3)"; fi
[ -z "$(ls -A "$HERMES_HOME/cache/browser/chromium" 2>/dev/null | grep -v '^\.' || true)" ] \
    || echo "참고: 임시 프로필 폴더가 남아 있다(격리 HOME 안): $(ls "$HERMES_HOME/cache/browser/chromium" | head -3)"
real_after="$(real_account_state)"
if [ "$real_after" != "$real_before" ]; then
    diff <(echo "$real_before") <(echo "$real_after") || true
    fail "실제 계정의 ~/Library 아래가 바뀌었다. (운영자가 같은 때 Chrome for Testing 을 쓰는 다른 도구를 돌렸을 수도 있다. 끄고 다시 돌려 가린다.)"
fi
echo "실제 계정의 ~/Library 는 그대로다 · 남은 프로세스 없음"

say "정리"
hermes haven uninstall >/dev/null
if launchctl list 2>/dev/null | grep -i -E "hermes|haven"; then fail "launchctl 에 hermes·haven 작업이 남았다"; fi
echo
echo "e2e-chromium: 통과"
