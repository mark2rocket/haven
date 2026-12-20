#!/usr/bin/env bash
# HOME=$(scripts/new-home.sh) scripts/e2e-team-models.sh
# v0.3.1 설치 자료를 연다. 대역 주소는 격리한 앱 사본의 프리셋에서만 바꾼다.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/e2e-lib.sh
[ ! -e "$HAVEN_HOME/state.json" ] || fail "새 격리 HOME이 필요하다"
scripts/hermes-install.sh
export http_proxy=http://127.0.0.1:1 https_proxy=http://127.0.0.1:1 no_proxy=127.0.0.1,localhost
export HTTP_PROXY=$http_proxy HTTPS_PROXY=$https_proxy NO_PROXY=$no_proxy
out="$HOME/model-test"
mkdir "$out" "$out/old" "$out/current"
high=gpt-5.6-sol
light=gpt-5.6-luna
python3 scripts/fake-llm.py --port-file "$out/port" --log "$out/requests" \
    --model "$high" --model "$light" --model gpt-5.6-terra --reject-model gpt-5.6-terra &
fake=$!
trap 'scripts/hermes-stop.sh >/dev/null; kill "$fake" 2>/dev/null || true' EXIT
wait_for 10 "고정 응답 모델" test -s "$out/port"
url="http://127.0.0.1:$(cat "$out/port")/v1"
default_model() {
    HAVEN_MODEL_BASE_URL="$url" HAVEN_MODEL_API_KEY=local-only HAVEN_MODEL_NAME="$high" "$1/scripts/hermes-model.sh"
}
git archive v0.3.1 scripts plugin profiles skills samples | tar -xf - -C "$out/old"
"$out/old/scripts/haven-bootstrap.sh" > "$out/old.log"
default_model "$out/old"

# 같은 홈에서 현재 플러그인으로 업그레이드. 주소 프리셋 외의 코드와 설정은 그대로 쓴다.
cp -R scripts plugin profiles skills samples "$out/current/"
mkdir -p "$out/current/desktop/src"
cp desktop/src/agent-names.json "$out/current/desktop/src/"
python3 - "$url" "$out/current/desktop/src/key-presets.json" <<'PY'
import json, sys
rows = json.load(open("desktop/src/key-presets.json"))
next(p for p in rows if p["id"] == "openai")["baseUrl"] = sys.argv[1]
with open(sys.argv[2], "w") as f:
    json.dump(rows, f)
PY
"$out/current/scripts/haven-bootstrap.sh" > "$out/current.log"
[ "$(readlink "$HERMES_HOME/plugins/haven-marketing")" = "$out/current/plugin" ] || fail "다른 플러그인"
scripts/hermes-start.sh > "$out/gateway"
require_gateway
save() { api GET /team-models | pick '' > "$out/$1.json"; }
save initial
HAVEN_MODEL_BASE_URL="$url" HAVEN_MODEL_API_KEY=local-only scripts/hermes-model.sh key-models > "$out/options"
python3 - "$out" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
v = json.loads((out/"initial.json").read_text())
assert v["assignments"] == dict.fromkeys(["cmo", "researcher", "content", "performance"], "gpt-5.6-sol")
assert not v["has_overrides"] and v["selected"] == "quality"
assert v["models"] == json.loads((out/"options").read_text()) == ["gpt-5.6-sol", "gpt-5.6-luna", "gpt-5.6-terra"]
(out/"apply").write_text(json.dumps({"assignments": v["bundles"]["balanced"]["assignments"]}))
PY
api PUT /team-models "$(cat "$out/apply")" | pick selected | grep -x balanced
save balanced

api POST /projects '{"slug":"e2e105","name":"모델 확인"}' | pick id
chat() {
    require_gateway
    node scripts/e2e-chat.js "haven-$1" "$2" --link e2e105 > "$out/chat"
}
for id in cmo researcher performance content; do chat "$id" "HAVEN_SAY direct-$id"; done
chat cmo "e2e105 프로젝트의 가을 신제품 브리프를 써 주세요"
brief=$(api GET /projects/e2e105/runs | pick runs.0.id)
wait_for 90 "CMO 승인 대기" run_is "$brief" waiting_human
approval=$(api GET '/inbox?project=e2e105' | pick items.0.ref.id)
api POST "/approvals/$approval/approve" | pick run.status | grep -x succeeded
chat cmo 'HAVEN_START tracking.build e2e105 {"items":[{"level":"campaign","tokens":{"brand":"acme","channel":"meta","objective":"conv","date":"261215"},"landing_url":"https://acme.example/fall","utm_source":"meta","utm_medium":"paid_social"}]}'
tracking=$(api GET /projects/e2e105/runs | pick runs.0.id)
[ "$tracking" != "$brief" ] || fail "퍼포먼스 실행 없음"
wait_for 90 "퍼포먼스 승인 대기" run_is "$tracking" waiting_human
api GET "/runs/$tracking" | pick agent | grep -x performance
hermes haven model --assign "{\"performance\":\"$high\"}" > "$out/cli"
save manual
chat performance "HAVEN_SAY changed"
if api PUT /team-models "{\"cmo\":\"$light\"}" > "$out/invalid"; then fail "잘못된 본문"; fi
if api PUT /team-models "{\"assignments\":{\"cmo\":\"$light\",\"content\":\"gpt-5.6-terra\"}}" > "$out/error"; then
    fail "시험 호출 거부를 놓쳤다"
fi
save refused
cmp "$out/manual.json" "$out/refused.json"
default_model .
save reset
api PUT /team-models "{\"assignments\":{\"performance\":\"$light\"}}" | pick assignments.performance | grep -x "$light"
api POST /agents/performance/clone '{"id":"analyst","name":"분석가"}' | pick model | grep -x "$light"
api PUT /team-models "{\"assignments\":{\"analyst\":\"$high\"}}" | pick assignments.analyst | grep -x "$high"
url="${url%/v1}/custom/v1"
default_model .
save custom
# 기존 Hermes에 붙은 경우처럼 전용 설치 표식이 없으면 아무것도 쓰지 않는다.
scripts/remove-temp.sh "$HERMES_HOME/.managed"
save readonly
if api PUT /team-models "$(cat "$out/apply")" > "$out/blocked"; then fail "Path B 쓰기 허용"; fi
python3 - "$out" "$brief" "$tracking" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
views = {k: json.loads((out/f"{k}.json").read_text()) for k in ("initial", "balanced", "manual", "reset", "custom", "readonly")}
hi, lo = "gpt-5.6-sol", "gpt-5.6-luna"
expected = {"cmo": hi, "researcher": hi, "performance": lo, "content": lo}
assert views["balanced"]["assignments"] == expected
assert views["manual"]["assignments"] == {**expected, "performance": hi}
assert views["manual"]["selected"] is None
assert views["reset"] == views["initial"]
assert views["custom"]["provider"] == "custom" and not views["custom"]["has_overrides"]
assert all(b["reason"] for b in views["custom"]["bundles"].values())
assert not views["readonly"]["editable"] and views["readonly"]["reason"]
views["failure"] = json.loads((out/"error").read_text())
assert views["failure"]["status"] == 409 and "403" in views["failure"]["body"]["error"]
requests = [json.loads(line)["request"] for line in (out/"requests").read_text().splitlines()]
for label, model in [*(("direct-"+a, m) for a, m in expected.items()), ("changed", hi)]:
    hits = [r["model"] for r in requests if r.get("tools") and r["messages"][-1]["content"] == "HAVEN_SAY "+label]
    assert hits and set(hits) == {model}, (label, hits)
    print(label, hits)
for run, model in zip(sys.argv[2:], (hi, lo)):
    hits = [r["model"] for r in requests if run in str(r["messages"]) and
            any(t["function"]["name"] == "haven_next" for t in r.get("tools", []))]
    assert hits and set(hits) == {model}, (run, hits)
    print("kanban", hits)
assert any(r["model"] == "gpt-5.6-terra" for r in requests)
(out/"team-models.json").write_text(json.dumps(views, indent=2, ensure_ascii=False)+"\n")
PY
echo "e2e-team-models: 통과"
