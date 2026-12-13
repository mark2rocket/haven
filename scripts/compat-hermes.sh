#!/usr/bin/env bash
# Hermes 호환성 점검: Hermes 계약 테스트를 고정 커밋이나 최신 Hermes에서 돌린다.
# 계약 테스트는 Haven이 쓰는 Hermes의 경로와 훅만 본다(구현 플랜 §6): 플러그인 API·제어 소켓·잠금(e2e-install),
# 프로필·설정 쓰기와 되돌리기(e2e-setup), 칸반 작업자·도구 훅(e2e-kanban), 에이전트 프로필·세션(e2e-agents).
#
#   scripts/compat-hermes.sh pinned [HOME]   # scripts/hermes-pin.env 의 커밋. 출시 기준: 전부 통과해야 한다
#   scripts/compat-hermes.sh latest [HOME]   # Hermes 저장소 main 의 지금 커밋. 조기 경보: 실패해도 출시를 막지 않는다
#
# HOME을 주지 않으면 새 격리 HOME을 만든다(설치에 수 분·수 GB). 끝나도 지우지 않고 경로를 적는다(로그가 그 안에 있다).
# 예약 실행은 등록하지 않는다. 야간에 돌리려면 운영자가 이 명령을 자기 스케줄러에 넣는다.
# 하나가 실패해도 나머지를 돌리고, 끝에 표로 적는다. 하나라도 실패하면 종료 코드 1.
# 통과는 종료 코드가 아니라 검증 스크립트의 마지막 줄("<이름>: 통과")로 가른다: macOS 의 bash 3.2 는 EXIT 트랩이 있으면
# 정의 안 된 변수로 죽은 스크립트도 종료 코드 0 을 낸다.
set -euo pipefail
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:?사용법: scripts/compat-hermes.sh pinned|latest [HOME]}"
. "$scripts/hermes-pin.env"

case "$mode" in
    pinned) ;;
    latest)
        commit="$(git ls-remote "$HERMES_PIN_REPO" "refs/heads/$HERMES_PIN_BRANCH" | cut -f1)"
        [ "${#commit}" = 40 ] || { echo "compat: 최신 커밋을 읽지 못했다: $HERMES_PIN_REPO" >&2; exit 1; }
        export HAVEN_TEST_PIN_COMMIT="$commit" HAVEN_TEST_PIN_VERSION="$HERMES_PIN_BRANCH@${commit:0:12}"
        # 그 커밋의 설치기가 우리가 주는 옵션을 아직 받는지 먼저 본다. 로그인 서비스를 등록하지 않는 옵션(--no-gateway-service)이
        # 없어졌는데 돌리면 이 계정의 launchd 에 작업이 생길 수 있다. 하나라도 없으면 설치하지 않고 그것을 결과로 적는다.
        raw="https://raw.githubusercontent.com/${HERMES_PIN_REPO#https://github.com/}"
        installer="$(curl -fsSL "${raw%.git}/$commit/scripts/install.sh")"
        for flag in --commit --branch --hermes-home --dir --non-interactive --skip-browser --skip-computer-use --no-gateway-service --stage; do
            if ! grep -q -- "$flag)" <<<"$installer" && ! grep -q -- "$flag|" <<<"$installer" && ! grep -q -- "|$flag)" <<<"$installer"; then
                echo "compat(latest): Hermes $commit 의 설치기가 $flag 옵션을 받지 않는다. 설치하지 않았다(실패로 적는다)." >&2
                exit 1
            fi
        done
        ;;
    *) echo "compat: pinned 또는 latest 를 준다" >&2; exit 1 ;;
esac
export HOME="${2:-$("$scripts/new-home.sh")}"
. "$scripts/hermes-env.sh"
logs="$HOME/compat-$mode"
mkdir -p "$logs"
launchd_before="$(launchctl list 2>/dev/null | grep -i -E "hermes|haven" || true)"
echo "compat: Hermes $HERMES_PIN_VERSION ($HERMES_PIN_COMMIT) · HOME=$HOME"

results=()
failed=0
for test in e2e-install e2e-setup e2e-kanban e2e-agents; do
    printf 'compat: %s … ' "$test"
    # 통과 줄 뒤에 정리(끝낸 보조 프로세스 알림)가 몇 줄 더 찍힐 수 있다.
    if bash "$scripts/$test.sh" >"$logs/$test.log" 2>&1 && tail -5 "$logs/$test.log" | grep -a -q "^$test: 통과"; then
        results+=("$test: 통과")
        echo "통과"
    else
        reason="$(grep -a -E '^FAIL:|Error|error:|unbound variable' "$logs/$test.log" | tail -1 | LC_ALL=C cut -c1-160 || true)"
        results+=("$test: 실패 (${reason:-사유 줄 없음. 로그를 본다})")
        failed=1
        echo "실패 (로그: $logs/$test.log)"
    fi
    "$scripts/hermes-stop.sh" >/dev/null 2>&1 || true
done

echo
echo "compat($mode): Hermes $HERMES_PIN_VERSION ($HERMES_PIN_COMMIT)"
printf '  %s\n' "${results[@]}"
echo "  로그: $logs"
if [ "$(launchctl list 2>/dev/null | grep -i -E "hermes|haven" || true)" != "$launchd_before" ]; then
    echo "  ! launchctl 목록에 Hermes·Haven 작업이 생겼다. 확인한다: launchctl list | grep -i -E 'hermes|haven'" >&2
    failed=1
fi
exit "$failed"
