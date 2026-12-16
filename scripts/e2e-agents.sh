#!/usr/bin/env bash
# 에이전트 관리(PRD §4.2, AC 13) 검증: 실제 Hermes에서 에이전트를 더하고·복제하고·끄고, uninstall 이 전부 되돌리는지 본다.
#
#   HOME=/private/tmp/hv-xxxx scripts/e2e-agents.sh
#
# 실키를 쓰지 않는다. 모델 자리에는 scripts/fake-llm.py 를 둔다. 게이트웨이는 에이전트를 더하기 전에 띄운다:
# 이미 떠 있는 Hermes 가 나중에 더한 프로필을 Haven 것으로 아는지가 보려는 것이다. 확인하는 것:
#   1. POST /agents 가 Hermes 프로필을 만든다: 플러그인 연결, 금지 도구셋 꺼짐, 연동 권한 전부 none, 설치 기록에 남음.
#   2. 새 에이전트의 채팅 턴: 모델에게 터미널·코드 실행·파일 도구가 보이지 않고, 허용 목록 밖의 도구는 훅이 막는다.
#      금지 도구셋을 켜는 요청은 400 이다.
#   3. 복제: 원본의 모델을 옮기고 권한은 옮기지 않는다. 끄면 Haven 도구도 막히고, 켜면 다시 된다.
#   4. hermes haven uninstall: 더한 프로필까지 지우고 Hermes의 첫 게이트웨이 기록(PRD §10.1(c)) 외에는 설정 파일이 설치 전과 바이트까지 같다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"

log="$HAVEN_HOME/e2e-agents-llm.jsonl"
port_file="$HAVEN_HOME/e2e-agents-llm.port"
config="$HERMES_HOME/config.yaml"
before="$HAVEN_HOME/e2e-agents-config-before.yaml"
project="e2ea$(date +%s)"
fake_pid=""
added=(haven-analyst haven-scout)
builtin=(haven-cmo haven-researcher haven-performance haven-content)
# 이 검증이 바꾸는 로스터·권한 설정은 끝나면 검증 전 상태로 되돌린다(같은 HOME 을 쓰는 다음 검증이 프로필 6개를 만들지 않게).
save_config "$HAVEN_HOME/config/roster.yaml" "$HAVEN_HOME/config/access.json"

cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    [ -z "$fake_pid" ] || kill "$fake_pid" 2>/dev/null || true
    hermes haven uninstall >/dev/null 2>&1 || true
    rm -f "${port_file:?}" "${before:?}"
    restore_config
}
trap cleanup EXIT

ask() { require_gateway; hermes -p "$1" chat -q "$2" --oneshot -Q; }
disabled_toolsets() { grep -A40 'disabled_toolsets:' "$HERMES_HOME/profiles/$1/config.yaml"; }
# 가짜 모델이 받은 요청 가운데 그 글이 든 것의 도구 목록(모델에게 보인 도구)
tools_shown() {
    python3 - "$log" "$1" <<'PY'
import json, sys
shown = set()
for raw in open(sys.argv[1], encoding="utf-8"):
    body = json.loads(raw).get("request") or {}
    if sys.argv[2] in json.dumps(body.get("messages") or [], ensure_ascii=False):
        shown |= {tool["function"]["name"] for tool in body.get("tools") or [] if tool.get("type") == "function"}
print(" ".join(sorted(shown)))
PY
}

say "준비: Hermes, 플러그인, 기본 프로필 4개, 가짜 모델. 게이트웨이를 먼저 띄운다"
e2e_prepare
cp "$config" "$before"
hermes haven setup --dispatch-interval 5 >/dev/null
rm -f "${log:?}" "${port_file:?}"
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" &
fake_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port_file"
model() {
    hermes -p "$1" config set model.provider custom >/dev/null
    hermes -p "$1" config set model.base_url "http://127.0.0.1:$(cat "$port_file")/v1" >/dev/null
    hermes -p "$1" config set model.default "$2" >/dev/null
    hermes -p "$1" config set model.api_key not-a-real-key >/dev/null
}
model haven-researcher haven-fake-researcher
"$E2E_SCRIPTS/hermes-start.sh" | head -1
api POST /projects "{\"slug\": \"$project\", \"name\": \"e2e 에이전트\"}" | pick id

say "1. 에이전트를 더한다 (게이트웨이는 그 전에 떠 있었다)"
installs="$HERMES_HOME/logs/default-plugins.log"
installs_before="$(wc -l < "$installs" 2>/dev/null || echo 0)"
api POST /agents '{"id": "analyst", "name": "분석가", "description": "성과 표를 읽고 요약한다."}' | python3 -c '
import json, sys
reply = json.load(sys.stdin)
agent = reply["body"]
assert reply["status"] == 200, reply
assert (agent["profile"], agent["builtin"], agent["disabled"], agent["installed"]) == ("haven-analyst", False, False, True), agent
assert {grant["level"] for grant in agent["access"]} == {"none"}, agent["access"]
print("더함:", agent["profile"], "· 연동 권한", sorted({grant["level"] for grant in agent["access"]}))'
home="$HERMES_HOME/profiles/haven-analyst"
[ -f "$home/plugins/haven-marketing/plugin.yaml" ] || fail "새 프로필에 플러그인 연결이 없다"
for toolset in terminal code_execution file browser web delegation; do
    disabled_toolsets haven-analyst | grep -q -- "- $toolset" || fail "새 프로필에서 $toolset 이 꺼지지 않았다"
done
python3 - "$HAVEN_HOME/state.json" "$home" <<'PY' || fail "설치 기록에 새 프로필과 그 폴더의 식별자가 없다"
import json, os, sys
entry = json.load(open(sys.argv[1], encoding="utf-8"))["profiles"]["haven-analyst"]
folder = os.lstat(sys.argv[2])
assert entry["created"] is True and entry["directory"][:2] == [folder.st_dev, folder.st_ino], entry
PY
[ ! -e "$HOME/.local/bin/haven-analyst" ] || fail "HERMES_HOME 밖에 래퍼가 생겼다"
hermes haven doctor >/dev/null || fail "doctor 가 새 프로필을 통과시키지 않는다"
echo "프로필 생성 · 플러그인 연결 · 금지 도구셋 꺼짐 · 설치 기록에 남음 · doctor 통과"

# Hermes 는 새 프로필에 기본 플러그인을 뒤에서 마저 깔며 깔 때마다 게이트웨이에 플러그인을 다시 싣게 하고, 그동안 훅이 빈다.
# 더하기가 돌아온 시점에는 그 설치가 끝나 있어야 한다(끝났다는 줄이 이미 로그에 있다).
if tail -n "+$((installs_before + 1))" "$installs" 2>/dev/null | grep -q "for profile 'haven-analyst'"; then
    tail -n "+$((installs_before + 1))" "$installs" | grep -q "default plugins pass:" \
        || fail "더하기가 돌아왔는데 Hermes 의 기본 플러그인 설치가 아직 끝나지 않았다"
    echo "더하기가 돌아오기 전에 Hermes 의 기본 플러그인 설치가 끝남"
else
    echo "이번에는 Hermes 가 새 프로필에 기본 플러그인을 깔지 않았다(확인할 순서 없음)"
fi

say "금지 도구셋을 켜는 요청과 쓰기 권한은 거부된다"
for body in '{"id": "x1", "name": "x", "toolsets": ["terminal"]}' '{"id": "x1", "name": "x", "disabled_toolsets": []}'; do
    [ "$(api POST /agents "$body" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')" = 400 ] || fail "받으면 안 되는 본문: $body"
done
[ "$(api PUT /access '{"agent": "analyst", "connector_id": "builtin_chromium", "level": "write"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')" = 409 ] \
    || fail "쓰기 권한이 저장됐다"
[ ! -d "$HERMES_HOME/profiles/haven-x1" ] || fail "거부한 요청인데 프로필이 생겼다"
echo "toolsets·disabled_toolsets 본문 400 · 쓰기 권한 409"

say "2. 새 에이전트의 채팅 턴: 보이는 도구와 막히는 도구"
model haven-analyst haven-fake
# skill_manage 는 Hermes 가 이 세션에 보여 주는 도구다(skills 도구셋은 허용 도구가 섞여 있어 끄지 않는다). 막는 것은 훅뿐이다.
ask haven-analyst "HAVEN_CALL skill_manage {\"action\": \"create\", \"name\": \"e2e-$project\"}" | tee "$HAVEN_HOME/e2e-agents-turn.txt" | head -2
grep -q "Haven 에이전트는 'skill_manage' 도구를 쓸 수 없다" "$HAVEN_HOME/e2e-agents-turn.txt" || fail "허용 목록 밖의 도구가 막히지 않았다"
ask haven-analyst "HAVEN_CALL skill_view {\"name\": \"e2e-$project\"}" | tee "$HAVEN_HOME/e2e-agents-turn.txt" | head -2
grep -q "Haven 에이전트는 'skill_view' 도구를 쓸 수 없다" "$HAVEN_HOME/e2e-agents-turn.txt" || fail "스킬 본문 도구가 막히지 않았다"
shown="$(tools_shown "e2e-$project")"
case " $shown " in *" skill_manage "*) ;; *) fail "skill_manage 가 모델에게 보이지 않았다(훅이 아니라 설정이 막았다): $shown" ;; esac
for tool in terminal execute_code write_file patch read_file browser_navigate web_search delegate_task; do
    case " $shown " in *" $tool "*) fail "새 에이전트의 모델에게 $tool 이 보였다" ;; esac
done
case " $shown " in *" haven_read "*) ;; *) fail "새 에이전트에게 Haven 도구가 보이지 않는다: $shown" ;; esac
ask haven-analyst "HAVEN_CALL haven_research_open {\"project\": \"$project\", \"url\": \"https://example.com/\"}" | head -2
python3 - "$HAVEN_HOME/workspaces/$project/state_log.jsonl" <<'PY' || fail "새 에이전트의 리서치 호출이 no_access 로 남지 않았다"
import json, sys
denied = [json.loads(raw) for raw in open(sys.argv[1], encoding="utf-8")]
denied = [line for line in denied if line["action"] == "tool.denied" and line["agent"] == "haven-analyst"]
assert [line["detail"].get("reason") for line in denied] == ["no_access"], denied
PY
rm -f "${HAVEN_HOME:?}/e2e-agents-turn.txt"
echo "모델에게 보인 도구: $shown"
echo "터미널·코드 실행·파일·브라우저·웹 도구는 보이지 않음 · skill_manage·skill_view 는 훅이 거부 · 리서치 도구는 no_access"

say "3. 복제한 프로필은 같은 모델과 빈 권한으로 시작한다"
api POST /agents/researcher/clone '{"id": "scout", "name": "정찰"}' | python3 -c '
import json, sys
agent = json.load(sys.stdin)["body"]
assert (agent["profile"], agent["model"], agent["installed"]) == ("haven-scout", "haven-fake-researcher", True), agent
assert {grant["level"] for grant in agent["access"]} == {"none"}, agent["access"]
print("복제:", agent["profile"], "· 모델", agent["model"], "· 연동 권한 전부 none (원본 리서처는 브라우저 읽기)")'
for toolset in terminal code_execution file; do
    disabled_toolsets haven-scout | grep -q -- "- $toolset" || fail "복제본에서 $toolset 이 꺼지지 않았다"
done

for profile in haven-analyst haven-scout; do
    grep -Eq '^[[:space:]]+inline_shell: false$' "$HERMES_HOME/profiles/$profile/config.yaml" || fail "$profile 의 스킬 명령 실행이 켜져 있다"
done

say "끄면 Haven 도구도 막히고, 켜면 다시 된다"
api POST /agents/analyst/disable | pick disabled
# 꺼진 에이전트에게는 Haven 도구가 보이지 않고, 평소 허용되는 Hermes 도구(todo_list)도 훅이 막는다.
ask haven-analyst "HAVEN_CALL haven_read {\"project\": \"$project\"}" | tee "$HAVEN_HOME/e2e-agents-turn.txt" | head -2
grep -q "Tool 'haven_read' does not exist" "$HAVEN_HOME/e2e-agents-turn.txt" || fail "꺼진 에이전트에게 Haven 도구가 보였다"
ask haven-analyst "HAVEN_CALL todo_list {\"note\": \"off-$project\"}" | tee "$HAVEN_HOME/e2e-agents-turn.txt" | head -2
grep -q "꺼져 있어" "$HAVEN_HOME/e2e-agents-turn.txt" || fail "꺼진 에이전트의 도구 호출이 막히지 않았다"
api POST /agents/analyst/enable | pick disabled
# 차단은 바로 풀리지만, Hermes 는 도구를 보여 줄지의 판정을 30초 동안 기억한다(tools/registry.py 의 check_fn 캐시).
# 그 안에 시작한 세션에는 Haven 도구가 아직 보이지 않을 수 있어 기다린다.
reads_again() { ask haven-analyst "HAVEN_CALL haven_read {\"project\": \"$project\"}" | grep -q '"artifacts"'; }
wait_for 20 "켠 뒤에 Haven 도구가 돌아옴" reads_again
echo "켠 뒤 Haven 도구가 다시 보이고 읽힌다"
rm -f "${HAVEN_HOME:?}/e2e-agents-turn.txt"
api GET /agents | python3 -c '
import json, sys
agents = json.load(sys.stdin)["body"]["agents"]
assert [agent["id"] for agent in agents] == ["cmo", "researcher", "performance", "content", "analyst", "scout"], agents
print("에이전트 6개:", ", ".join(agent["profile"] for agent in agents))'

say "4. hermes haven uninstall: 더한 프로필까지 지우고 설정을 되돌린다"
"$E2E_SCRIPTS/hermes-stop.sh"
hermes haven uninstall
for name in "${builtin[@]}" "${added[@]}"; do
    [ ! -d "$HERMES_HOME/profiles/$name" ] || fail "프로필이 남았다: $name"
done
[ ! -f "$HAVEN_HOME/state.json" ] || fail "state.json 이 남았다"
change="$(gateway_config_change "$before" "$config")" || fail "Hermes 설정 복원 실패"
if [ -n "$change" ]; then
    echo "설정 파일에서 달라진 것은 Hermes의 첫 게이트웨이 기록 한 줄이다 ($change)"
else
    echo "cmp: 설정 파일이 설치 전과 같다 ($(shasum -a 256 "$config" | cut -c1-16)…)"
fi
echo
echo "e2e-agents: 통과 (AC 13)"
