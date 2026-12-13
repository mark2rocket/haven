"""배포 묶음(scripts/build-plugin.sh): Haven 앱과 `hermes plugins install` 이 함께 쓰는, 혼자 설 수 있는 플러그인 폴더."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _build(target: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(REPO / "scripts" / "build-plugin.sh"), str(target)], capture_output=True, text=True)


def test_the_bundle_carries_profiles_skills_and_samples_and_stands_alone(tmp_path):
    """Hermes의 플러그인 설치는 플러그인 폴더 하나만 가져간다. 그 폴더만으로 스킬 팩이 등록되고 샘플 프로젝트가 만들어져야 한다."""
    bundle = tmp_path / "haven-marketing"
    built = _build(bundle)
    assert built.returncode == 0, built.stderr

    assert sorted(path.name for path in (bundle / "skills").iterdir()) == sorted(path.name for path in (REPO / "skills").iterdir())
    assert len(list((bundle / "skills").iterdir())) == 11
    assert (bundle / "plugin.yaml").is_file() and (bundle / "dashboard" / "dist" / "haven.js").is_file()
    assert not (bundle / "tests").exists() and not list(bundle.rglob("__pycache__"))

    # 저장소 밖에서(옆에 skills/·samples/ 가 없다) 묶음만으로 돈다.
    home = tmp_path / "bundle-home"
    home.mkdir()
    script = (
        "from haven_marketing import plugin_dir, sample\n"
        "from haven_marketing.cli import provision\n"
        "from haven_marketing.roster import load_roster\n"
        "from haven_marketing.state import projects\n"
        "assert provision.packaged_skills_dir() == plugin_dir() / 'skills'\n"
        "assert sample.samples_dir() == plugin_dir() / 'samples'\n"
        "assert len(load_roster().profile_names()) == 4\n"
        "assert sample.create() == 'sample' and projects.load('sample')['sample'] is True\n"
        "print(plugin_dir())\n"
    )
    ran = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=tmp_path,
                         env={**os.environ, "HOME": str(home), "PYTHONPATH": str(bundle), "PYTHONDONTWRITEBYTECODE": "1"})
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == str(bundle.resolve())


def test_the_build_mark_follows_the_content_and_foreign_folders_are_not_overwritten(tmp_path):
    """앱은 `.haven-plugin-build` 로 복사해 둔 플러그인이 낡았는지 가른다. 같은 내용이면 같은 값, 내용이 바뀌면 다른 값이다."""
    first, second = tmp_path / "a", tmp_path / "b"
    assert _build(first).returncode == 0 and _build(second).returncode == 0
    mark = (first / ".haven-plugin-build").read_text(encoding="utf-8")
    assert len(mark.strip()) == 64 and mark == (second / ".haven-plugin-build").read_text(encoding="utf-8")
    assert _build(first).returncode == 0, "자기가 만든 폴더는 다시 만든다"

    foreign = tmp_path / "mine"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("남의 파일", encoding="utf-8")
    refused = _build(foreign)
    assert refused.returncode == 1 and "덮어쓰지 않는다" in refused.stderr
    assert (foreign / "keep.txt").read_text(encoding="utf-8") == "남의 파일"
