"""파이프라인 정의와 내 지침의 저장·실행·조회 계약."""
import pytest

from haven_marketing import pipelines, playbooks
from haven_marketing.cli import provision
from haven_marketing.state import layout
from haven_marketing.state.workspace import StateError


def test_playbooks_belong_to_exactly_one_pipeline():
    members = [key for pipe in pipelines.DEFINITIONS.values() for key in pipe.playbooks]
    assert sorted(members) == playbooks.ids()


def test_revision_history_survives_update_and_reinstall(profiles):
    options = provision.SetupOptions()
    provision.setup(profiles, None, options)
    assert pipelines.history("research") == []
    assert pipelines.save("research", "가" * 2000)["revision"] == 1
    for bad in ("가" * 2001, 1, None):
        with pytest.raises(ValueError):
            pipelines.save("research", bad)
    assert pipelines.save("research", " \n") == {"revision": 2, "text": ""}
    provision.setup(profiles, None, options, update=True)
    provision.uninstall(profiles)
    provision.setup(profiles, None, options)
    assert pipelines.save("research", "다시")["revision"] == 3
    assert pipelines.history("research") == ["가" * 2000, "", "다시"]
    assert pipelines.history("planning") == []


def test_invalid_history_is_not_overwritten(home):
    pipelines.save("media", "첫 판")
    path = layout.pipeline_file("media")
    path.write_text("[", encoding="utf-8")
    with pytest.raises(StateError):
        pipelines.save("media", "둘째 판")
    assert path.read_bytes() == b"["
    path.unlink()
    path.symlink_to(home / "outside")
    with pytest.raises(StateError):
        pipelines.save("media", "다시")
    assert not (home / "outside").exists()
