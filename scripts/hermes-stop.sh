#!/usr/bin/env bash
# 격리 HOME에서 띄운 Hermes 게이트웨이를 전부 끝내고, 남은 프로세스가 없는지 확인한다.
#
#   HOME=/private/tmp/hv-xxxx scripts/hermes-stop.sh
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/hermes-env.sh"

# Hermes가 홈마다 쓰는 gateway.pid(JSON)에서 pid를 읽는다.
pids=()
for pidfile in "$HERMES_HOME/gateway.pid" "$HERMES_HOME"/profiles/*/gateway.pid; do
    [ -f "$pidfile" ] || continue
    pid="$(sed -n 's/.*"pid"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$pidfile" | head -1)"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && pids+=("$pid")
done

for pid in ${pids[@]+"${pids[@]}"}; do
    kill -TERM "$pid" 2>/dev/null || true
done
for _ in $(seq 1 30); do
    alive=false
    for pid in ${pids[@]+"${pids[@]}"}; do
        kill -0 "$pid" 2>/dev/null && alive=true
    done
    [ "$alive" = true ] || break
    sleep 1
done

# 이 Hermes 런타임에서 돌고 있는 프로세스가 남았으면 강제로 끝낸다(작업자 프로세스 등).
leftover="$(pgrep -f "$HERMES_HOME/" || true)"
if [ -n "$leftover" ]; then
    echo "haven: 남은 프로세스를 끝낸다: $(echo "$leftover" | tr '\n' ' ')" >&2
    echo "$leftover" | xargs kill -KILL 2>/dev/null || true
fi
echo "haven: 게이트웨이 종료됨 (${#pids[@]}개)"
