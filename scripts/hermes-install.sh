#!/usr/bin/env bash
# 고정 커밋의 Hermes를 $HOME/.haven/runtime 에 설치한다(Path A의 설치 단계).
#
#   HOME=$(scripts/new-home.sh) scripts/hermes-install.sh
#
# 하는 일
#   1. 고정 커밋의 공식 설치기(scripts/install.sh)를 그 커밋에서 내려받는다.
#   2. 설치기를 단계별로 돌린다. Chromium·컴퓨터 사용 드라이버·로그인 서비스는 받지 않는다.
#   3. `config` 단계 뒤에 cli.expose_on_path=false 를 넣어 ~/.local/bin 런처를 만들지 않게 한다.
#   4. 설치된 커밋이 고정 값과 같은지 확인한다.
#
# HAVEN_USER_HERMES=1 이면 사용자의 Hermes(Path B) 대역을 만든다: $HOME/.hermes 에 깔고 3번을 하지 않는다
# (사용자의 Hermes에는 Haven이 손댄 설정이 없어야 한다). 로그인 서비스는 이때도 등록하지 않는다.
#
# `.managed` 표식은 여기서 쓰지 않는다. 표식이 있으면 Hermes의 설정 쓰기가 전부 막히므로
# Haven 설정(hermes haven setup)을 끝낸 뒤 scripts/hermes-lock.sh 가 쓴다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"

# 설치기는 마지막 단계(complete)에서 완료 표시 파일에 커밋을 적는다. 그 파일이 있어야 끝까지 간 설치다.
# 런처와 커밋만 보면 도중에 끊긴 설치를 "이미 설치됨"으로 잘못 넘긴다.
completed="$HERMES_INSTALL_DIR/.hermes-bootstrap-complete"
if [ -x "$HERMES_BIN" ] && grep -q "\"pinnedCommit\": \"$HERMES_PIN_COMMIT\"" "$completed" 2>/dev/null \
    && [ "$(git -C "$HERMES_INSTALL_DIR" rev-parse HEAD 2>/dev/null)" = "$HERMES_PIN_COMMIT" ]; then
    echo "haven: Hermes $HERMES_PIN_VERSION ($HERMES_PIN_COMMIT) 이미 설치됨: $HERMES_INSTALL_DIR"
    exit 0
fi

mkdir -p "$HERMES_HOME"
installer_dir="$HAVEN_HOME"
[ "${HAVEN_USER_HERMES:-}" != 1 ] || installer_dir="$HOME"   # 사용자의 Hermes만 있는 HOME에는 ~/.haven 을 만들지 않는다
mkdir -p "$installer_dir"
installer="$installer_dir/hermes-install-$HERMES_PIN_COMMIT.sh"
raw_base="${HERMES_PIN_REPO%.git}"
raw_base="https://raw.githubusercontent.com/${raw_base#https://github.com/}"
curl -fsSL -o "$installer" "$raw_base/$HERMES_PIN_COMMIT/scripts/install.sh"

run_stage() {
    echo "haven: 설치 단계 $1"
    HERMES_REPO_URL="$HERMES_PIN_REPO" bash "$installer" \
        --commit "$HERMES_PIN_COMMIT" --branch "$HERMES_PIN_BRANCH" \
        --hermes-home "$HERMES_HOME" --dir "$HERMES_INSTALL_DIR" \
        --non-interactive --skip-browser --skip-computer-use --no-gateway-service \
        --stage "$1" </dev/null
}

for stage in prerequisites repository venv python-deps config; do
    run_stage "$stage"
done

config="$HERMES_HOME/config.yaml"
if [ "${HAVEN_USER_HERMES:-}" = 1 ]; then
    :
elif ! grep -q '^cli:' "$config"; then
    printf '\n# Haven: 런처를 ~/.local/bin 에 내놓지 않는다(기존 Hermes와 겹치지 않게).\ncli:\n  expose_on_path: false\n' >> "$config"
elif ! grep -A3 '^cli:' "$config" | grep -q '^  expose_on_path: false'; then
    # 지난번 실행이 넣은 값이 그대로면(끊긴 설치를 다시 돌리는 경우) 그냥 지나간다.
    echo "haven: config.yaml 에 cli: 가 이미 있어 expose_on_path 를 넣지 못했다" >&2
    exit 1
fi

for stage in products setup gateway complete; do
    run_stage "$stage"
done

installed="$(git -C "$HERMES_INSTALL_DIR" rev-parse HEAD)"
if [ "$installed" != "$HERMES_PIN_COMMIT" ]; then
    echo "haven: 설치된 커밋이 고정 값과 다르다: $installed" >&2
    exit 1
fi
[ -x "$HERMES_BIN" ] || { echo "haven: 런처가 없다: $HERMES_BIN" >&2; exit 1; }
[ -f "$completed" ] || { echo "haven: 설치기가 완료 표시를 남기지 않았다: $completed" >&2; exit 1; }
echo "haven: Hermes $HERMES_PIN_VERSION ($installed) 설치 완료: $HERMES_INSTALL_DIR"
