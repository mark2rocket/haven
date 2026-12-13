# 다른 스크립트가 source 한다. Haven 런타임 경로를 정하고 환경을 격리한다.
#
#   HOME=/private/tmp/hv-xxxx . scripts/hermes-env.sh
#
# 개발·테스트에서는 scripts/new-home.sh 가 만든 짧은 임시 HOME(hv-xxxxxx)만 받는다.
# 그 밖의 HOME(실제 사용자 HOME 포함)은 Haven 앱이 HAVEN_ALLOW_REAL_HOME=1 을 줄 때만 받는다.
#
# 시험용 변수(이름이 HERMES_ 로 시작하면 아래에서 지워지므로 HAVEN_ 으로 시작한다)
#   HAVEN_USER_HERMES=1        Path B 검증: Hermes 홈을 사용자의 기본 자리($HOME/.hermes)로 잡는다.
#   HAVEN_TEST_PIN_COMMIT 등   호환성 점검(scripts/compat-hermes.sh latest): 고정 커밋 대신 다른 커밋을 시험한다.

_hv_fail() { printf 'haven: %s\n' "$1" >&2; return 1; }

_hv_real_home="$(eval echo "~$(id -un)")"
_hv_home_resolved="$(cd "$HOME" 2>/dev/null && pwd -P)" || _hv_fail "HOME이 없는 폴더다: $HOME" || return 1

if [ "$_hv_home_resolved" = "$(cd "$_hv_real_home" && pwd -P)" ] && [ "${HAVEN_ALLOW_REAL_HOME:-}" != 1 ]; then
    _hv_fail "실제 HOME($_hv_real_home)에서는 돌리지 않는다. 임시 HOME을 지정한다(예: HOME=\$(scripts/new-home.sh))." || return 1
fi
# 개발·테스트는 scripts/new-home.sh 가 만든 폴더(hv-xxxxxx)에서만 돈다. /private/tmp 같은 공용 폴더를
# HOME으로 주면 그 아래에 .haven 과 셸 설정 파일이 생긴다.
if [ "${HAVEN_ALLOW_REAL_HOME:-}" != 1 ]; then
    case "$(basename "$_hv_home_resolved")" in
        hv-??????) ;;
        *) _hv_fail "임시 HOME이 아니다: $HOME. scripts/new-home.sh 가 만든 폴더(hv-xxxxxx)를 지정한다." || return 1 ;;
    esac
fi
# Hermes 제어 소켓은 HERMES_HOME 경로에 심볼릭 링크가 끼면 티켓을 내주지 않는다.
# macOS의 /tmp 는 /private/tmp 의 링크라서 풀린 경로를 요구한다.
if [ "$_hv_home_resolved" != "$HOME" ]; then
    _hv_fail "HOME은 심볼릭 링크가 없는 경로여야 한다: $HOME -> $_hv_home_resolved" || return 1
fi

# 바깥 Hermes·XDG 설정이 격리된 실행에 새어 들어오지 않게 한다.
for _hv_var in $(env | grep -E '^(HERMES_[A-Za-z0-9_]*|XDG_[A-Za-z0-9_]*|CUSTOM_BASE_URL)=' | cut -d= -f1); do
    unset "$_hv_var"
done

# bash 스크립트와 zsh 대화형 셸 양쪽에서 source 할 수 있게 한다.
_hv_scripts="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
. "$_hv_scripts/hermes-pin.env"

HERMES_PIN_VERSION="${HAVEN_TEST_PIN_VERSION:-$HERMES_PIN_VERSION}"
HERMES_PIN_COMMIT="${HAVEN_TEST_PIN_COMMIT:-$HERMES_PIN_COMMIT}"
HERMES_PIN_BRANCH="${HAVEN_TEST_PIN_BRANCH:-$HERMES_PIN_BRANCH}"

export HAVEN_HOME="$HOME/.haven"
if [ "${HAVEN_USER_HERMES:-}" = 1 ]; then
    export HERMES_HOME="$HOME/.hermes"
else
    export HERMES_HOME="$HAVEN_HOME/runtime"
fi
HERMES_INSTALL_DIR="$HERMES_HOME/hermes-agent"
HERMES_BIN="$HERMES_INSTALL_DIR/.hermes/bin/hermes"
HAVEN_REPO_ROOT="$(cd "$_hv_scripts/.." && pwd)"

unset _hv_var _hv_real_home _hv_home_resolved _hv_scripts
