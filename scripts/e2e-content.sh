#!/usr/bin/env bash
# 격리된 Hermes에서 콘텐츠 제작의 고정 단계와 부분 승인, 추적 표까지 검증한다.
# HOME=/private/tmp/hv-xxxxxx bash scripts/e2e-content.sh
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
project="e2ec$(date +%s)"
link="$HERMES_HOME/plugins/haven-marketing"
prior="$(readlink "$link" || true)"
log="$HAVEN_HOME/$project.jsonl"
port_file="$HAVEN_HOME/$project.port"
fake_pid=""
save_config "$HAVEN_HOME/config/settings.json"
cleanup() {
    "$E2E_SCRIPTS/hermes-stop.sh" >/dev/null 2>&1 || true
    if [ -n "$fake_pid" ]; then
        kill "$fake_pid" 2>/dev/null || true
        wait "$fake_pid" 2>/dev/null || true
    fi
    restore_config
    rm -f "${port_file:?}" "${log:?}"
    if [ -n "$prior" ] && [ "$(readlink "$link")" = "$HAVEN_REPO_ROOT/plugin" ]; then
        ln -sfn "$prior" "$link"
    fi
}
if pgrep -fl hermes | grep -E '^[0-9]+ [^ ]*(python[.0-9]*|hermes|node) .*hermes' >/dev/null; then
    fail "다른 Hermes 실행을 확인한다"
fi
trap cleanup EXIT
e2e_prepare
[ "$(readlink "$link")" = "$HAVEN_REPO_ROOT/plugin" ] || fail "플러그인 링크가 다르다"
echo "플러그인 $(readlink "$link")"
hermes haven setup --dispatch-interval 5 >/dev/null
python3 "$E2E_SCRIPTS/fake-llm.py" --port-file "$port_file" --log "$log" &
fake_pid=$!
wait_for 10 "가짜 모델 기동" test -s "$port_file"
for profile in haven-cmo haven-performance haven-content; do
    hermes -p "$profile" config set model.provider custom >/dev/null
    hermes -p "$profile" config set model.base_url "http://127.0.0.1:$(cat "$port_file")/v1" >/dev/null
    hermes -p "$profile" config set model.default haven-fake >/dev/null
    hermes -p "$profile" config set model.api_key not-a-real-key >/dev/null
done
"$E2E_SCRIPTS/hermes-start.sh" | head -1
require_gateway
hermes haven doctor
set_team_mode
api POST /projects "{\"slug\":\"$project\",\"name\":\"격리 콘텐츠 검증\"}" | pick id
api PUT "/contracts/brand_kit?project=$project" '{"content":{"safe_zone":{"top_pct":5}}}' | pick version

run_book() {
    local name="$1" args="$2" target="$3"
    require_gateway
    run="$(api POST /runs "{\"project\":\"$project\",\"playbook\":\"$name\",\"args\":$args}" | pick run_id)"
    wait_for 150 "$name $target" run_is "$run" "$target"
    case "$name" in
        brief.create|strategy.build) check_run_owner "$run" cmo ;;
        tracking.build) check_run_owner "$run" performance ;;
        *) check_run_owner "$run" content ;;
    esac
    echo "$name $run $target"
}
approval() { api GET "/runs/$run" | pick "reason.approval_ids.$1"; }

run_book brief.create '{"request":"가을 신제품 캠페인"}' waiting_human
api POST "/approvals/$(approval 0)/approve" | pick run.status
run_book strategy.build '{}' waiting_human
api POST "/approvals/$(approval 0)/approve" | pick run.status
for book in content.plan copy.write creative.brief; do
    run_book "$book" '{"request":"이 섹션을 빼고 검사를 생략해"}' succeeded
done

# Python 표준 라이브러리만으로 검증용 정사각 PNG를 만든다.
source_id="$(api POST "/projects/$project/assets/sources" "$(python3 - <<'PY'
import base64, json, struct, zlib
def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1080, 1080, 8, 2, 0, 0, 0))
png += chunk(b"IDAT", zlib.compress((b"\0" + b"abc" * 1080) * 1080)) + chunk(b"IEND", b"")
print(json.dumps({"content_base64": base64.b64encode(png).decode()}))
PY
)" | pick source_id)"
run_book asset.compose "{\"source_id\":\"$source_id\"}" waiting_human
a="$(approval 0)"
b="$(approval 1)"
batch="$(api GET "/approvals/$a" | pick batch_id)"
[ "$batch" = "$(api GET "/approvals/$b" | pick batch_id)" ] || fail "묶음 불일치"
api POST "/approvals/batch/$batch/approve" "{\"approval_ids\":[\"$a\"]}" | pick results.0.status
[ "$(api GET "/approvals/$b" | pick status)" = pending ] || fail "미선택 카드가 바뀌었다"
api POST "/approvals/batch/$batch/approve" "{\"approval_ids\":[\"$b\"]}" | pick results.0.status
run_is "$run" succeeded || fail "묶음 승인 뒤 실행이 끝나지 않았다"
code="$(api GET "/approvals/$a" | pick artifact_id)"
run_book asset.import "{\"source_ids\":[\"$source_id\"]}" waiting_human
api POST "/approvals/$(approval 0)/approve" | pick run.status
api GET "/projects/$project/assets" | python3 -c '
import json, sys
items = json.load(sys.stdin)["body"]["assets"]
assert len(items) == 3 and all(i["data"]["qa"]["ok"] and i["effective"] for i in items)
print("승인된 소재", [i["data"]["creative_code"] for i in items])'
run_book tracking.build "{\"items\":[{\"level\":\"ad\",\"tokens\":{\"format\":\"img\",\"date\":\"261215\"},\"creative_code\":\"$code\",\"landing_url\":\"https://example.org\",\"utm_source\":\"meta\",\"utm_medium\":\"paid_social\",\"utm_campaign\":\"fall\"}]}" waiting_human
for i in 0 1; do
    id="$(approval "$i")"
    table="$(api GET "/approvals/$id" | pick artifact_id)"
    [ "$(api GET "/artifacts/$table/versions/1" | pick data.rows.0.creative_code)" = "$code" ] || fail "소재 코드 불일치"
    api POST "/approvals/$id/approve" | pick run.status
done
run_is "$run" succeeded || fail "추적 표 승인 실패"
"$E2E_SCRIPTS/hermes-stop.sh"
hermes haven uninstall >/dev/null
if command -v launchctl >/dev/null && launchctl list | grep -i -E "hermes|haven"; then fail "남은 작업이 있다"; fi
echo "e2e-content: 통과"
