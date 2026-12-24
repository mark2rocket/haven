"""배타적 이름 변경까지 거부하는 볼륨에서의 사본 공개와 중단 복구."""
import ctypes
import errno
import os
import subprocess
import sys

import pytest
from conftest import approved_brief
from test_folders import NAME, folder, state

from haven_marketing import folders
from haven_marketing.folders import storage


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS의 hdiutil로 만든 격리 디스크 이미지")
@pytest.mark.parametrize("filesystem", ["ExFAT", "MS-DOS FAT32"])
def test_volume_handles_approval_and_competing_user_file(acme, api, home, filesystem, monkeypatch):
    image = home / "사본.dmg"
    volume = home / "외장"
    volume.mkdir()

    def run(*args):
        subprocess.run(["hdiutil", *args], check=True, capture_output=True, text=True, timeout=60)

    run("create", "-size", "100m", "-fs", filesystem, "-volname", "HVTEST", "-layout", "NONE", str(image))
    run("attach", str(image), "-nobrowse", "-noautoopen", "-mountpoint", str(volume))
    try:
        assert volume.is_mount()
        root = volume / "Haven"
        api.put("/folders", {"root": str(root)})
        approved_brief(acme)
        assert not state(api)["last_error"] and state(api)["file_count"] == 3
        directory = root / NAME / "1 기획"
        assert "승인됨" in (directory / "브리프 v1.md").read_text()
        target = directory / "브리프 (2) v1.md"
        link = os.link

        def race(src, dest, **kwargs):
            if dest == target.name:
                target.write_text("사용자 글")
            return link(src, dest, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(storage.os, "link", race)
            approved_brief(acme)
            folders.wait()
        api.post("/folders/refill")
        assert target.read_text() == "사용자 글"
        assert state(api)["last_error"] or str(target.relative_to(root / NAME)) in state(api)["preserved"]
        target.unlink()
        api.post("/folders/refill")
        assert "승인됨" in target.read_text()
    finally:
        folders.follow.stop()
        folders.wait()
        run("detach", str(volume))


def refuse_both(monkeypatch):
    def unsupported(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "지원하지 않음")

    def fail(*args):
        ctypes.set_errno(errno.ENOTSUP)
        return -1

    class Library:
        renameatx_np = renameat2 = staticmethod(fail)

    monkeypatch.setattr(storage.os, "link", unsupported)
    monkeypatch.setattr(ctypes, "CDLL", lambda *args, **kwargs: Library())


@pytest.mark.parametrize("change", ["none", "user", "missing", "different", "symlink", "unrecorded", "ready"])
def test_reclaim_needs_intent_empty_file_and_matching_temp(acme, api, monkeypatch, change):
    folders.follow.stop()
    target = folder() / "1 기획/브리프 v1.md"
    original = os.replace
    interrupted = []

    def fail(src, dest, **kwargs):
        if dest == target.name:
            interrupted.append(target.parent / src)
            raise OSError(errno.EIO, "선점 직후 중단")
        return original(src, dest, **kwargs)

    with monkeypatch.context() as patch:
        refuse_both(patch)
        patch.setattr(storage.os, "replace", fail)
        patch.setattr(folders, "schedule", lambda slug: None)
        approved_brief(acme)
        folders.refresh("acme")
    temp, = interrupted
    assert temp.is_file() and target.read_bytes() == b""
    if change == "user":
        target.write_text("사용자 수정")
    elif change == "symlink":
        target.unlink()
        target.symlink_to(folder() / "메모")
    elif change in {"unrecorded", "ready"}:
        from haven_marketing.state import layout

        intent, = layout.folder_records_dir().rglob("*.pending")
        if change == "ready":
            # 임시 파일만 완성했고 최종 이름을 선점하기 전이면 빈 파일은 사용자 것이다.
            data = intent.read_text()
            assert data.endswith(" claim")
            intent.write_text(data.removesuffix(" claim") + " ready")
        else:
            intent.unlink()
    elif change == "missing":
        temp.unlink()
    elif change == "different":
        temp.write_text("해시가 달라진 임시 파일")
    api.post("/folders/refill")
    if change == "none":
        assert "승인됨" in target.read_text() and not temp.exists()
    else:
        assert "1 기획/브리프 v1.md" in state(api)["preserved"]
        if change == "symlink":
            assert target.is_symlink() and not (folder() / "메모").exists()
        else:
            assert target.read_text() == ("사용자 수정" if change == "user" else "")
        if change == "different":
            assert temp.read_text() == "해시가 달라진 임시 파일"
        target.unlink()
        api.post("/folders/refill")
        assert "승인됨" in target.read_text()


@pytest.mark.parametrize("swap,readonly", [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize("resume", [False, True])
def test_recheck_reserved_file_immediately_before_replacement(acme, api, monkeypatch, swap, readonly, resume):
    folders.follow.stop()
    target = folder() / "1 기획/브리프 v1.md"
    original = os.open
    opens = 0

    def edit_after_claim(name, flags, *args, **kwargs):
        nonlocal opens
        handle = original(name, flags, *args, **kwargs)
        if name == target.name:
            opens += 1
            # 중단 복구 시 첫 열기는 내용 대조, 두 번째가 최종 교체용이다.
            if resume and opens == 1:
                return handle
            if swap:
                target.unlink()
                target.touch(exist_ok=False)
            else:
                target.write_text("직접 작성")
        return handle

    monkeypatch.setattr(folders, "schedule", lambda slug: None)
    approved_brief(acme)
    if resume:
        replace = os.replace

        def interrupt(src, dest, **kwargs):
            if dest == target.name:
                raise OSError(errno.EIO, "선점 직후 중단")
            return replace(src, dest, **kwargs)

        with monkeypatch.context() as patch:
            refuse_both(patch)
            patch.setattr(storage.os, "replace", interrupt)
            folders.refresh("acme")
        assert target.read_text() == ""
    with monkeypatch.context() as patch:
        refuse_both(patch)
        patch.setattr(storage.os, "open", edit_after_claim)
        if readonly:
            def cannot_cancel(*args):
                raise PermissionError("앱 기록이 읽기 전용으로 바뀜")

            patch.setattr(folders.records.Intent, "cancel", cannot_cancel)
        folders.refresh("acme")
    assert target.read_text() == ("" if swap else "직접 작성")
    assert state(api)["last_error"] and "1 기획/브리프 v1.md" in state(api)["preserved"]
    api.post("/folders/refill")
    assert target.read_text() == ("" if swap else "직접 작성")
    assert "1 기획/브리프 v1.md" in state(api)["preserved"]
    target.unlink()
    api.post("/folders/refill")
    assert "승인됨" in target.read_text() and not state(api)["last_error"]


def test_empty_user_file_wins_race_without_becoming_a_reservation(acme, api, monkeypatch):
    target = folder() / "1 기획/브리프 v1.md"
    original = os.open

    def collide(name, flags, *args, **kwargs):
        if name == target.name and flags & os.O_CREAT:
            target.touch(exist_ok=False)
        return original(name, flags, *args, **kwargs)

    with monkeypatch.context() as patch:
        refuse_both(patch)
        patch.setattr(storage.os, "open", collide)
        approved_brief(acme)
        folders.wait()
    api.post("/folders/refill")
    assert target.read_bytes() == b"" and "1 기획/브리프 v1.md" in state(api)["preserved"]
    target.unlink()
    api.post("/folders/refill")
    assert "승인됨" in target.read_text()


def test_interrupted_partial_write_cleans_only_recorded_temp(acme, api, monkeypatch):
    target = folder() / "1 기획"
    target.mkdir()
    mine = target / (".haven-" + "b" * 24)
    mine.write_text("내가 만든 파일")
    write, unlink = os.write, os.unlink

    def stop_mid_write(fd, content):
        if isinstance(content, memoryview):
            write(fd, content[:7])
            raise OSError(errno.EIO, "쓰기 중단")
        return write(fd, content)

    def no_cleanup(name, *args, **kwargs):
        if str(name).startswith(".haven-"):
            raise OSError(errno.EIO, "정리 전 종료")
        return unlink(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(folders, "schedule", lambda slug: None)
        approved_brief(acme)
        patch.setattr(storage.os, "write", stop_mid_write)
        patch.setattr(storage.os, "unlink", no_cleanup)
        folders.refresh("acme")
    partial, = set(target.glob(".haven-*")) - {mine}
    assert partial.stat().st_size == 7
    api.post("/folders/refill")
    assert not partial.exists() and mine.read_text() == "내가 만든 파일"
