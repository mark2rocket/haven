"""pytest와 e2e 시작 시 실제 홈이나 그곳으로 이어지는 사본 위치를 거부한다."""
import json
import re
from pathlib import Path

home = Path.home()
if not re.fullmatch(r"/(?:private/)?tmp/hv-[\w-]{6}", str(home)) or home.resolve() != home or not home.is_dir():
    raise SystemExit("scripts/new-home.sh가 만든 격리 HOME이 필요합니다.")
settings = home / ".haven/config/settings.json"
if any(p.is_symlink() for p in (settings.parent.parent, settings.parent, settings)):
    raise SystemExit("격리 설정 경로에 심볼릭 링크가 있습니다.")
stored = json.loads(settings.read_text()) if settings.is_file() else {}
location = stored.get("folder_root", "~/Haven")
root = Path(location).expanduser() if location.startswith("~/") else Path(location)
if home not in root.parents or ".." in root.parts or any(p.is_symlink() for p in (*reversed(root.parents), root)):
    raise SystemExit("프로젝트 폴더는 격리 HOME 아래여야 합니다.")
