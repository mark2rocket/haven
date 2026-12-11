#!/usr/bin/env bash
# 내장 브라우저 실검증(부록 K): 리서치 도구가 실제 Chromium(Hermes가 격리 경로에 받은 것)으로 공개 페이지를 읽고,
# 공개 이름이 이 컴퓨터의 주소로 이어지는 페이지는 읽지 않는지 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-chromium.sh
#
# - 읽는 페이지는 https://example.com/ 하나다(예시용 공개 페이지. 로그인, 입력 없음). 이 검증만 외부 접속이 필요하다.
#   로컬 서버의 페이지는 이제 읽히면 안 되는 쪽이다: 내부 주소에서 온 응답은 읽지 않는다.
# - 로컬 HTTP 서버는 evals/pages 의 고정 HTML 을 낸다. 이 컴퓨터의 "내부 서비스" 역할이다.
# - 모델 자리에는 scripts/fake-llm.py 를 둔다(리서처에게 도구 한 번을 시킨다).
# - Chromium 은 Hermes가 임시 프로필(HERMES_HOME/cache/browser/chromium)로 띄운다. macOS 앱은 HOME 을 바꿔도 환경설정을
#   실제 계정의 ~/Library 에 쓰므로(M0 사고), scripts/e2e-desktop.sh 와 같은 바깥 샌드박스 안에서 게이트웨이와 에이전트
#   명령을 돌리고 실행 전후로 실제 계정의 관련 경로가 그대로인지 검사한다.
# - 격리 프로필의 Hermes 설정 browser.chromium_args 로 두 가지를 준다: --no-sandbox(바깥 샌드박스 안에서는 Chromium 이
#   자기 샌드박스를 다시 걸 수 없다. 출시 설정과 그 점이 다르다), 공개 이름 하나를 로컬 서버로 잇는 이름 풀이 규칙
#   (브라우저만 그 이름을 127.0.0.1 로 푼다: 관문의 이름 풀이를 지나친 뒤 주소가 바뀌는 DNS 재바인딩과 같은 상황이다).
# 확인하는 것: 내부 주소를 적은 URL 은 Chromium 을 띄우기 전에 거부된다 · 이름이 내부 주소로 이어진 페이지는 응답이 와도
# 읽지 않고 L0 로 남는다(글·원문·캡처 없음) · 공개 페이지는 글·제목·링크·원문·화면 캡처가 증거로 남는다 ·
# 끝난 뒤 Chromium 프로세스가 남지 않는다 · 실제 계정의 ~/Library 는 바뀌지 않는다.
# 페이지 스크립트가 돌지 않는다는 것은 example.com 이 스크립트(/s.js: 번역 문단을 끼워 넣는다)를 싣고 있을 때만 본다.
# 그 페이지가 바뀌어 스크립트가 없으면 "보지 못했다"고 적고 넘어간다. 가드를 거는 순서는 단위 테스트(test_research_browser.py)가 본다.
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

say "2. 공개 이름이 이 컴퓨터로 이어진 페이지: 응답이 와도 읽지 않는다 (실제 Chromium)"
open_page "$origin/acme-report.html" | head -2
api GET "/projects/$project/evidence" | python3 -c '
import json, sys
(found,) = json.load(sys.stdin)["body"]["evidence"]
assert (found["level"], found["content_hash"], found["source_uri"]) == ("L0", None, sys.argv[1] + "/acme-report.html"), found
print("L0(읽지 못함)로 남았다:", found["id"])' "$origin"
refused_id="$(api GET "/projects/$project/evidence" | pick evidence.0.id)"
api GET "/evidence/$refused_id" | python3 -c '
import json, sys
found = json.load(sys.stdin)["body"]
assert found["text"] is None and not found["has_snapshot"] and not found["has_screenshot"], found
assert "내부 주소" in found["meta"]["error"], found["meta"]
print("사유:", found["meta"]["error"])'
[ -z "$(find "$HAVEN_HOME/workspaces/$project/evidence/$refused_id" -type f ! -name meta.json)" ] || fail "읽지 않은 페이지의 내용이 저장됐다"
python3 - "$http_log" <<'PY'
import re, sys
requests = re.findall(r'"([A-Z]+) (\S+) HTTP', open(sys.argv[1], encoding="utf-8").read())
# 브라우저의 이름 풀이가 바뀐 경우라 문서 요청 한 번은 로컬 서버에 닿는다(부록 K). 그 뒤의 요청은 보내지 않는다.
assert requests == [("GET", "/acme-report.html")], requests
print("로컬 서버가 받은 요청: GET /acme-report.html 한 번 · 응답은 읽지 않았다")
PY

say "3. 실제 Chromium 으로 공개 페이지를 읽는다 (https://example.com/)"
curl -s -o /dev/null -m 15 https://example.com/ || fail "외부 접속이 없어 공개 페이지 읽기를 볼 수 없다"
# 시험용 이름 풀이 규칙을 뺀다: 이제 Chromium 의 이름 풀이 규칙은 Haven 이 거는 주소 고정 하나뿐이다(그 고정으로도 읽힌다).
hermes -p haven-researcher config set browser.chromium_args '["--no-sandbox"]' >/dev/null
open_page "https://example.com/" | head -2
evidence_id="$(api GET "/projects/$project/evidence" | pick evidence.1.id)"
api GET "/evidence/$evidence_id" | python3 -c '
import json, sys
found = json.load(sys.stdin)["body"]
assert (found["level"], found["via"], found["sensitive"], found["source_uri"]) == ("L1", "builtin", False, "https://example.com/"), found
assert found["meta"]["error"] is None and found["meta"]["final_url"] == "https://example.com/", found["meta"]
assert found["title"] == "Example Domain" and "documentation examples" in found["text"], (found["title"], found["text"])
assert found["has_snapshot"] and found["has_screenshot"] and found["intact"], found
assert found["verified_files"] == ["text.txt", "snapshot.html", "screenshot.png", "meta.json"], found["verified_files"]
print("증거", found["id"], "· L1 · via builtin · 글", len(found["text"]), "자 · 링크", len(found["meta"]["links"]), "개 · 원문과 화면 캡처 저장")'
snapshot="$HAVEN_HOME/workspaces/$project/evidence/$evidence_id"
grep -q "<title>Example Domain</title>" "$snapshot/snapshot.html" || fail "원문 스냅샷이 페이지의 HTML 이 아니다"
python3 - "$snapshot/snapshot.html" "$snapshot/text.txt" <<'PY'
import re, sys
html, text = (open(path, encoding="utf-8").read() for path in sys.argv[1:3])
if 'src="/s.js"' not in html:
    print("참고: 이 페이지에 스크립트가 없어 '페이지 스크립트가 돌지 않는다'는 것은 이번에 보지 못했다")
else:
    # 그 스크립트는 첫 문단 뒤에 다른 언어의 문단들을 끼워 넣는다. 돌았다면 원문에 문단이 여럿이고 글에 한자·아랍 글자가 있다.
    assert len(re.findall(r"<p[ >]", html)) == 1, "스크립트가 끼워 넣은 문단이 원문에 있다"
    assert not re.search(r"[一-鿿؀-ۿ]", text), "스크립트가 끼워 넣은 글이 읽혔다"
    print("페이지의 스크립트(/s.js)는 돌지 않았다: 스크립트가 끼워 넣는 문단이 원문에도 글에도 없다")
PY
[ "$(wc -c <"$snapshot/screenshot.png")" -gt 2000 ] || fail "화면 캡처가 비었다"
[ "$(head -c 8 "$snapshot/screenshot.png" | xxd -p)" = 89504e470d0a1a0a ] || fail "화면 캡처가 PNG 가 아니다"
[ "$(grep -c "GET /" "$http_log")" = 1 ] || fail "공개 페이지를 읽는 동안 로컬 서버에 요청이 갔다"

say "4. 대조: 읽은 글에 있는 인용구는 통과하고 없는 인용구는 떨어진다(계산기)"
python3 - "$snapshot/text.txt" >"$out/quote.txt" <<'PY'
import sys
text = " ".join(open(sys.argv[1], encoding="utf-8").read().split())
start = text.index("documentation examples")
print(text[start:start + 60])
PY
api POST /calc/evidence.match "$(python3 - "$snapshot/text.txt" "$out/quote.txt" <<'PY'
import json, sys
text, quote = open(sys.argv[1], encoding="utf-8").read(), open(sys.argv[2], encoding="utf-8").read().strip()
print(json.dumps({"input": {"quote": quote, "text": text, "claim": None}}, ensure_ascii=False))
PY
)" | pick output.matched
api POST /calc/evidence.match "$(python3 - "$snapshot/text.txt" <<'PY'
import json, sys
text = open(sys.argv[1], encoding="utf-8").read()
print(json.dumps({"input": {"quote": "이 문장은 예시 페이지의 글 어디에도 없는 지어낸 인용구다", "text": text, "claim": None}}, ensure_ascii=False))
PY
)" | python3 -c '
import json, sys
output = json.load(sys.stdin)["body"]["output"]
assert output["matched"] is False and output["violations"][0]["kind"] == "quote_not_found", output
print("없는 인용구: quote_not_found")'

say "5. 리서처에게 보인 도구와 남은 프로세스"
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
