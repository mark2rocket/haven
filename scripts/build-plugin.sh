#!/usr/bin/env bash
# 배포할 플러그인 폴더를 만든다: scripts/build-plugin.sh <출력 폴더>
#
# Hermes의 플러그인 설치는 플러그인 폴더 하나만 가져간다(docs/m0-findings.md §5.4). 저장소에서는 그 옆에 있는
# profiles/ · skills/ · samples/ 를 폴더 안에 넣어 혼자 설 수 있게 한다(로더가 폴더 안을 먼저 본다).
# 이 묶음 하나를 Haven 앱(desktop/electron-builder.yml 의 extraResources)과 Path B 설치(hermes plugins install)가 함께 쓴다.
# 테스트와 캐시는 넣지 않는다. 폴더의 `.haven-plugin-build` 는 내용의 해시다: 앱이 복사해 둔 플러그인이 낡았는지 가르는 데 쓴다.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:?사용법: scripts/build-plugin.sh <출력 폴더>}"
marker=".haven-plugin-build"

# 이 스크립트가 만든 폴더만 다시 쓴다. 그 판정은 복사 스크립트의 것과 같다(표식이 링크면 남의 폴더다).
if { [ -e "$out" ] || [ -L "$out" ]; } && ! "$root/scripts/hermes-plugin-copy.sh" --ours "$out"; then
    echo "build-plugin: 이 스크립트가 만든 폴더가 아니라 덮어쓰지 않는다: $out" >&2
    exit 1
fi
rm -rf "${out:?}"
mkdir -p "$out"
(cd "$root/plugin" && tar -cf - --exclude ./tests --exclude __pycache__ --exclude '*.pyc' --exclude .DS_Store .) | (cd "$out" && tar -xf -)
cp "$root/desktop/src/key-presets.json" "$root/desktop/src/agent-names.json" "$out/"
for part in profiles skills samples; do
    (cd "$root" && tar -cf - --exclude .DS_Store "$part") | (cd "$out" && tar -xf -)
done
python3 - "$out" "$marker" <<'PY'
import hashlib, sys
from pathlib import Path

out, marker = Path(sys.argv[1]), sys.argv[2]
digest = hashlib.sha256()
for file in sorted(path for path in out.rglob("*") if path.is_file()):
    digest.update(str(file.relative_to(out)).encode("utf-8") + b"\0" + hashlib.sha256(file.read_bytes()).digest())
(out / marker).write_text(digest.hexdigest() + "\n", encoding="utf-8")
PY
echo "build-plugin: $out ($(cat "$out/$marker" | cut -c1-12))"
