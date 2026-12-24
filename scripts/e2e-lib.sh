# e2e 스크립트 공통 함수. source 해서 쓴다. 실제 Hermes(고정 커밋)를 격리 HOME에 깔고 검증한다.
#
# e2e 스크립트는 HOME을 받는다. 설치가 수 분·수 GB라서 같은 HOME을 다시 쓸 수 있다:
#   HOME=$(scripts/new-home.sh) scripts/e2e-install.sh     # 처음
#   HOME=/private/tmp/hv-xxxx   scripts/e2e-setup.sh       # 같은 설치를 다시 씀
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"

E2E_SCRIPTS="$HAVEN_REPO_ROOT/scripts"
python3 "$E2E_SCRIPTS/check-folder-root.py" || exit 1

say() { printf '\n== %s\n' "$1"; }
fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }
hermes() { "$HERMES_BIN" "$@"; }

# launchctl 의 Hermes·Haven 작업. 이 기기에 설치된 Haven 앱 자신의 항목(떠 있는 앱, 로그인 자동 시작)은 있어도 된다.
# 그 밖의 작업이 시작 전에 있으면 거절하고(launchd_guard), 끝에는 시작 전과 같은지 본다(launchd_unchanged).
LAUNCHD_OWN_APP='[[:space:]](application[.]com[.]haven[.]desktop[.][0-9]+[.][0-9]+|com[.]haven[.]desktop[.]login)$'
launchd_state() {
    command -v launchctl >/dev/null || return 0
    launchctl list 2>/dev/null | awk 'tolower($0) ~ /hermes|haven/'
}
launchd_guard() {
    launchd_before="$(launchd_state)"
    if printf '%s\n' "$launchd_before" | grep -Ev "^[[:space:]]*\$|$LAUNCHD_OWN_APP" >/dev/null; then
        fail "기존 Hermes 또는 Haven 작업을 확인한다"
    fi
}
launchd_unchanged() { [ "$(launchd_state)" = "$launchd_before" ] || fail "launchctl의 Hermes·Haven 작업이 바뀌었다"; }

# 명령이 성공할 때까지 기다린다: wait_for <초> <설명> <명령...>
wait_for() {
    local seconds="$1" what="$2"
    shift 2
    for _ in $(seq 1 "$seconds"); do
        if "$@" >/dev/null 2>&1; then return 0; fi
        sleep 1
    done
    fail "${seconds}초 안에 되지 않았다: $what"
}

# Hermes를 깔고 플러그인을 켠다. Haven 설정(프로필 등)은 하지 않은 상태로 만든다.
e2e_prepare() {
    "$E2E_SCRIPTS/hermes-install.sh"
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null
    find "${HERMES_HOME:?}" -maxdepth 3 -name .managed -not -path "$HERMES_INSTALL_DIR/*" -delete
    # 같은 설치를 다른 체크아웃이 쓰고 갔을 수 있다. 연결이 이 저장소의 플러그인을 가리키게 한다.
    mkdir -p "$HERMES_HOME/plugins"
    if [ -L "$HERMES_HOME/plugins/haven-marketing" ] || [ ! -e "$HERMES_HOME/plugins/haven-marketing" ]; then
        ln -sfn "$HAVEN_REPO_ROOT/plugin" "$HERMES_HOME/plugins/haven-marketing"
    fi
    hermes plugins enable haven-marketing >/dev/null
    hermes haven uninstall >/dev/null
}

# 에이전트를 돌리는 명령(`hermes chat` 등) 앞에 부른다. 게이트웨이가 꺼져 있으면 macOS의 Hermes는
# 게이트웨이를 launchd 임시 작업(com.nousresearch.hermes.runtime.*)으로 직접 띄우는데,
# 그 작업은 격리 HOME이 아니라 실제 사용자 계정의 launchd 영역에 생긴다.
require_gateway() {
    node "$HAVEN_REPO_ROOT/desktop/src/attach-cli.js" identify >/dev/null 2>&1 \
        || fail "게이트웨이가 꺼져 있다. 에이전트 명령 전에 scripts/hermes-start.sh 로 먼저 띄운다"
}

card_status() { hermes kanban show "$1" --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["task"]["status"])'; }
card_is() { [ "$(card_status "$1")" = "$2" ]; }

# 실행 중인 게이트웨이의 Haven REST 를 부른다: api <METHOD> <경로> [JSON 본문] → {"status", "body"}
HAVEN_API=/api/plugins/haven-marketing
api() { node "$HAVEN_REPO_ROOT/desktop/src/attach-cli.js" request "$1" "$HAVEN_API$2" ${3+"$3"}; }
# api 응답의 본문에서 값을 꺼낸다: … | pick reason.approval_ids.0
pick() {
    python3 -c '
import json, sys
value = json.load(sys.stdin)["body"]
for key in [part for part in sys.argv[1].split(".") if part]:
    value = value[int(key)] if isinstance(value, list) else value[key]
print(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))' "$1"
}
run_status() { api GET "/runs/$1" | pick status; }
run_is() { [ "$(run_status "$1")" = "$2" ]; }

# 실제 계정을 지키는 바깥 샌드박스 규칙을 <폴더>에 만들고 `guard` 에 그 경로를 둔다(macOS). 앱이나 Chromium 을 띄우는
# 검증은 `/usr/bin/sandbox-exec -f "$guard" <명령>` 으로 돌린다. 막는 것: 환경설정 데몬 조회, 실제 계정의 ~/Library·
# ~/.hermes·~/.haven 쓰기. 까닭은 scripts/e2e-desktop.sh 머리말에 있다. `real_home` 이 먼저 있어야 한다.
make_real_account_guard() {
    guard="$1/real-account-guard.sb"
    local guard_probe="$1/guard-probe"
    cat >"$guard" <<SB
(version 1)
(allow default)
(deny mach-lookup (global-name "com.apple.cfprefsd.agent") (global-name "com.apple.cfprefsd.daemon"))
(deny file-write* (subpath "$real_home/Library") (subpath "$real_home/.hermes") (subpath "$real_home/.haven"))
(deny file-write* (subpath "$guard_probe"))
SB
    # 규칙이 실제로 걸리는지: 격리 HOME 안의 시험 경로에 쓰기가 거부돼야 한다(실제 계정에는 시험으로도 쓰지 않는다).
    "$E2E_SCRIPTS/remove-temp.sh" "$guard_probe"
    if /usr/bin/sandbox-exec -f "$guard" /bin/mkdir "$guard_probe" 2>/dev/null || [ -e "$guard_probe" ]; then
        fail "바깥 샌드박스가 쓰기를 막지 못한다. 실제 계정을 지킬 수 없어 앱을 띄우지 않는다."
    fi
}


# 격리 HOME 의 Haven 설정 파일을 검증 전 상태로 돌려놓는다. save_config <파일>... 로 지금 상태를 적어 두고(없으면 "없음"),
# restore_config 로 되돌린다(없던 파일은 지운다). 검증이 바꾼 연동·권한 설정이 같은 HOME 을 쓰는 다음 검증에 남지 않게 한다.
E2E_SAVED_CONFIG=()
save_config() {
    local file
    for file in "$@"; do
        E2E_SAVED_CONFIG+=("$file")
        if [ -e "$file" ]; then cp "$file" "$file.e2e-keep"; else rm -f "${file:?}.e2e-keep"; fi
    done
}
restore_config() {
    local file
    for file in ${E2E_SAVED_CONFIG[@]+"${E2E_SAVED_CONFIG[@]}"}; do
        if [ -e "$file.e2e-keep" ]; then mv "$file.e2e-keep" "$file"; else rm -f "${file:?}"; fi
    done
}

# HAVEN_E2E_TEAM_MODE=solo 로 같은 시나리오를 1인 모드에서 검사한다.
set_team_mode() {
    local mode="${HAVEN_E2E_TEAM_MODE:-team}"
    [ "$(api PUT /settings "{\"team_mode\":\"$mode\"}" | pick team_mode)" = "$mode" ] || fail "운용 방식 설정 실패"
    echo "운용 방식 $mode"
}

check_run_owner() {
    local expected="$2"
    if [ "${HAVEN_E2E_TEAM_MODE:-team}" = solo ]; then expected=cmo; fi
    api GET "/runs/$1" | python3 -c '
import json, sys
run = json.load(sys.stdin)["body"]
assert run["agent"] == sys.argv[1] and all(step["agent"] == sys.argv[1] for step in run["steps"]), run["agent"]
print(run["playbook_id"], "담당", run["agent"])' "$expected"
}

# PRD §10.1(c). 이름 있는 프로필을 더한 뒤 처음 뜬 Hermes가 gateway 아래에 직접 적는
# 한 줄만 추가될 수 있다. 기존 값의 수정·삭제나 그 밖의 바이트 차이는 허용하지 않는다.
gateway_config_change() {
    if cmp -s "$1" "$2"; then return 0; fi
    uv run --quiet --no-project --python 3.14 --with "$(grep '^ruamel.yaml==' "$HAVEN_REPO_ROOT/plugin/tests/requirements.txt")" \
        python - "$1" "$2" <<'PYTHON'
from pathlib import Path
import sys

from ruamel.yaml import YAML, YAMLError

before, after = (Path(path).read_bytes() for path in sys.argv[1:])
lines = after.splitlines(keepends=True)
flag = b"  multiplex_profiles: true\n"
error = "config.yaml에 Hermes의 첫 게이트웨이 기록 외의 차이가 있다"
if lines.count(flag) != 1:
    sys.exit(error)
index = lines.index(flag)
if b"".join(lines[:index] + lines[index + 1:]) != before:
    sys.exit(error)

# 바이트가 한 줄만 달라도 그 줄이 다른 키 아래나 여러 줄 문자열 안에 있을 수 있다.
try:
    original = YAML(typ="safe").load(before)
    updated = YAML(typ="safe").load(after)
except YAMLError:
    sys.exit(error)
gateway = original.get("gateway") if isinstance(original, dict) else None
if not isinstance(gateway, dict) or "multiplex_profiles" in gateway:
    sys.exit(error)
if updated != {**original, "gateway": {**gateway, "multiplex_profiles": True}}:
    sys.exit(error)
print(f"config.yaml {index + 1}행 gateway.multiplex_profiles: true")
PYTHON
}
