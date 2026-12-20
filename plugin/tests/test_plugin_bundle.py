"""배포 묶음(scripts/build-plugin.sh): Haven 앱과 `hermes plugins install` 이 함께 쓰는, 혼자 설 수 있는 플러그인 폴더."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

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
    assert (bundle / "key-presets.json").read_bytes() == (REPO / "desktop/src/key-presets.json").read_bytes()
    assert (bundle / "agent-names.json").read_bytes() == (REPO / "desktop/src/agent-names.json").read_bytes()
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


# ---- 묶음을 Haven 의 자리로 복사하기(scripts/hermes-plugin-copy.sh): 지우는 것은 Haven 이 복사해 둔 것일 때뿐이다 ----


def _copy(bundle: Path, place: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(REPO / "scripts" / "hermes-plugin-copy.sh"), str(bundle), str(place)], capture_output=True, text=True)


def _tree(root: Path) -> dict[str, object]:
    return {str(path.relative_to(root)): os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
            for path in sorted(root.rglob("*"))}


@pytest.fixture(scope="module")
def bundle(tmp_path_factory) -> Path:
    built = tmp_path_factory.mktemp("bundle") / "haven-marketing"
    assert _build(built).returncode == 0
    return built


def test_the_copy_is_made_and_a_copy_haven_made_is_replaced(bundle, tmp_path):
    """앱에 든 묶음을 ~/.haven/plugin 으로 복사한다. 앞서 복사해 둔 것(낡은 것, 캐시가 생긴 것)은 새것으로 바꾼다."""
    haven = tmp_path / ".haven"
    place = haven / "plugin"
    assert _copy(bundle, place).returncode == 0
    assert _tree(place) == _tree(bundle), "묶음의 내용이 그 자리의 바로 아래에 온다(한 겹 더 들어가지 않는다)"
    assert (place / ".haven-plugin-build").read_bytes() == (bundle / ".haven-plugin-build").read_bytes()
    loaded = subprocess.run([sys.executable, "-c", "from haven_marketing import plugin_dir, sample; print(plugin_dir()); print(sample.samples_dir())"],
                            capture_output=True, text=True, cwd=tmp_path,
                            env={**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(place), "PYTHONDONTWRITEBYTECODE": "1"})
    assert loaded.returncode == 0, loaded.stderr
    assert loaded.stdout.split() == [str(place.resolve()), str(place.resolve() / "samples")], "복사본만으로 플러그인이 실린다"

    (place / "__pycache__").mkdir()
    (place / "__pycache__" / "x.pyc").write_bytes(b"cache")
    (place / "plugin.yaml").write_text("old", encoding="utf-8")
    again = _copy(bundle, place)
    assert again.returncode == 0, again.stderr
    assert _tree(place) == _tree(bundle)
    assert sorted(path.name for path in haven.iterdir()) == ["plugin"], "복사하던 임시 폴더가 남지 않는다"


@pytest.mark.parametrize("unclear", ["no_mark", "mark_is_a_link", "mark_links_to_a_real_mark", "mark_is_a_dangling_link", "mark_has_other_content", "mark_has_more_after_a_hash", "mark_has_a_newline_before_a_hash",
                                     "place_is_a_link", "place_is_a_dangling_link", "place_is_a_file"])
def test_what_haven_did_not_copy_there_is_never_removed(bundle, tmp_path, unclear):
    """그 자리에 있는 것이 Haven 이 복사해 둔 플러그인인지 알 수 없으면 아무것도 건드리지 않고 멈춘다.
    표식 이름의 링크는 진짜 표식을 가리켜도 표식이 아니다."""
    haven, elsewhere = tmp_path / ".haven", tmp_path / "elsewhere"
    haven.mkdir()
    elsewhere.mkdir()
    (elsewhere / "note.txt").write_text("남의 메모", encoding="utf-8")
    (elsewhere / "real-mark").write_bytes((bundle / ".haven-plugin-build").read_bytes())
    place = haven / "plugin"
    if unclear == "place_is_a_link":
        place.symlink_to(elsewhere, target_is_directory=True)
        (elsewhere / ".haven-plugin-build").write_bytes((bundle / ".haven-plugin-build").read_bytes())
    elif unclear == "place_is_a_dangling_link":
        place.symlink_to(tmp_path / "gone", target_is_directory=True)
    elif unclear == "place_is_a_file":
        place.write_text("내 파일", encoding="utf-8")
    else:
        place.mkdir()
        (place / "keep.txt").write_text("내 것", encoding="utf-8")
        if unclear == "mark_is_a_link":
            (place / ".haven-plugin-build").symlink_to(elsewhere / "note.txt")
        elif unclear == "mark_links_to_a_real_mark":
            (place / ".haven-plugin-build").symlink_to(elsewhere / "real-mark")
        elif unclear == "mark_is_a_dangling_link":
            (place / ".haven-plugin-build").symlink_to(tmp_path / "gone")
        elif unclear == "mark_has_other_content":
            (place / ".haven-plugin-build").write_text("내가 쓴 파일\n", encoding="utf-8")
        elif unclear == "mark_has_more_after_a_hash":  # 해시 한 줄 뒤에 줄바꿈 없이 이어진 글: 한 줄짜리 해시로 읽히면 안 된다
            (place / ".haven-plugin-build").write_bytes(b"0" * 64 + b"\nnot ours")
        elif unclear == "mark_has_a_newline_before_a_hash":  # 65바이트·줄바꿈 하나지만 해시가 첫 줄이 아니다
            (place / ".haven-plugin-build").write_bytes(b"\n" + b"0" * 64)
    (haven / "plugin.new").mkdir()
    (haven / "plugin.new" / "keep.txt").write_text("내 것 2", encoding="utf-8")
    before = _tree(tmp_path)

    refused = _copy(bundle, place)

    assert refused.returncode == 1 and "바꾸지 않는다" in refused.stderr
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("unclear", ["mark_is_a_link", "mark_is_a_dangling_link", "out_is_a_dangling_link"])
def test_the_build_does_not_trust_a_linked_mark_either(tmp_path, unclear):
    """묶기(build-plugin.sh)의 출력 폴더도 같은 규칙이다: 표식이 링크면(끊어진 링크도) 남의 폴더이고, 출력 자리가 끊어진 링크여도 쓰지 않는다."""
    out, note = tmp_path / "out", tmp_path / "note.txt"
    note.write_text("남의 메모", encoding="utf-8")
    if unclear == "out_is_a_dangling_link":
        out.symlink_to(tmp_path / "gone", target_is_directory=True)
    else:
        out.mkdir()
        (out / "keep.txt").write_text("내 것", encoding="utf-8")
        (out / ".haven-plugin-build").symlink_to(note if unclear == "mark_is_a_link" else tmp_path / "gone")
    before = _tree(tmp_path)

    refused = _build(out)

    assert refused.returncode == 1 and "덮어쓰지 않는다" in refused.stderr
    assert _tree(tmp_path) == before
