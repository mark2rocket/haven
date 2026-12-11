"""`hermes haven …` 의 종료 코드와 오류 출력."""
from __future__ import annotations

import argparse

import pytest

from haven_marketing import cli, hermes_host
from haven_marketing.cli import install_record, provision
from haven_marketing.cli.provision import SetupOptions
from haven_marketing.roster import load_roster
from conftest import FakeProfiles


def _run(command: str, **extra) -> int:
    args = argparse.Namespace(**{"haven_command": command, "skills_dir": None, "dispatch_interval": None, "json": False, "reindex": False, **extra})
    try:
        cli.dispatch(args)
    except SystemExit as exit_:
        return exit_.code
    return 0


@pytest.fixture
def use(monkeypatch, hermes):
    """CLI가 쓰는 Hermes 프로필 저장소를 가짜로 바꾼다."""

    def choose(profiles) -> None:
        monkeypatch.setattr(hermes_host, "ProfileHost", lambda: profiles)

    return choose


def test_setup_then_uninstall_exit_zero(profiles, use, capsys):
    use(profiles)
    assert _run("setup") == 0
    assert "프로필 생성: haven-cmo" in capsys.readouterr().out
    assert _run("uninstall") == 0


def test_a_foreign_profile_is_exit_3_with_one_line(profiles, use, capsys):
    use(profiles)
    profiles.create_profile("haven-planner", "사용자 프로필")
    assert _run("setup") == 3
    assert capsys.readouterr().err.startswith("✗ 같은 이름의 프로필이 이미 있고")


def test_uninstall_in_another_hermes_home_is_exit_4_and_changes_nothing(profiles, use, home, capsys):
    provision.setup(profiles, load_roster(), SetupOptions())
    other = FakeProfiles(home / "other-hermes")
    other.create_profile("haven-planner", "사용자 프로필")
    use(other)

    assert _run("uninstall") == 4

    error = capsys.readouterr().err
    assert "다른 Hermes 홈의 것" in error and "Traceback" not in error
    assert other.profile_exists("haven-planner")
    assert install_record.load_state() is not None


def test_a_config_that_cannot_be_edited_safely_is_exit_5(profiles, use, capsys):
    use(profiles)
    (profiles.root() / "config.yaml").write_text("plugins:\n  enabled: google\n", encoding="utf-8")
    assert _run("setup") == 5
    assert "목록이 아니다" in capsys.readouterr().err


def test_a_failing_hermes_command_is_exit_1_with_its_reason(profiles, use, capsys):
    use(profiles)

    def refuse(name, description):
        raise RuntimeError("hermes profile create haven-cmo 실패: disk full")

    profiles.create_profile = refuse
    assert _run("setup") == 1
    assert capsys.readouterr().err.strip() == "✗ hermes profile create haven-cmo 실패: disk full"


def test_update_without_a_record_points_at_setup(profiles, use, capsys):
    use(profiles)
    assert _run("update") == 1
    assert "hermes haven setup" in capsys.readouterr().out


def test_doctor_reindex_rebuilds_the_index_from_the_log(profiles, use, capsys):
    from conftest import delete_index, dump_index
    from haven_marketing.state import layout, projects
    from haven_marketing.state.workspace import Ctx

    use(profiles)
    projects.create("acme", "Acme", Ctx(actor="user"))
    live = dump_index()
    delete_index()
    stray = layout.version_dir("acme", "brief", "art_x", 1)
    stray.mkdir(parents=True)

    assert _run("doctor", reindex=True) == 0

    output = capsys.readouterr().out
    assert "acme: 로그 1줄" in output and "artifacts/brief/art_x/v1" in output
    assert dump_index() == live and stray.is_dir()


def test_doctor_reindex_reports_a_damaged_log_as_exit_1(profiles, use, capsys):
    from haven_marketing.state import layout, projects
    from haven_marketing.state.workspace import Ctx

    use(profiles)
    projects.create("acme", "Acme", Ctx(actor="user"))
    layout.state_log_file("acme").write_text("{broken}\n", encoding="utf-8")
    assert _run("doctor", reindex=True) == 1
    assert "읽을 수 없다" in capsys.readouterr().err


# ---- run: 인자만으로 실행을 시작한다(루틴·예약의 진입점) ----


def _json(capsys) -> dict:
    import json

    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


ITEMS = [{"level": "campaign", "tokens": {"brand": "acme", "channel": "meta", "objective": "conv", "date": "261215"},
          "landing_url": "https://acme.example/fall", "utm_source": "meta", "utm_medium": "paid_social"}]


def test_run_starts_a_routine_run_from_arguments_that_stops_at_the_gate_with_routine_cards(profiles, use, acme, board, capsys, monkeypatch, tmp_path):
    """AC14(c2): `hermes haven run` 은 대화 없이 인자만으로 돈다. 승인은 하지 않는다: 게이트에서 멈추고 출처가 routine 인 카드가 뜬다."""
    import json

    from conftest import approved_brief

    from haven_marketing.approvals import cards
    from haven_marketing.runner import inbox

    use(profiles)
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    approved_brief(acme)
    args_file = tmp_path / "args.json"
    args_file.write_text(json.dumps({"items": ITEMS}), encoding="utf-8")

    # 실제 인자 해석기를 거친다: `hermes haven run tracking.build --project acme --args-file <파일>` (origin 의 기본값은 routine)
    parser = argparse.ArgumentParser()
    cli.setup_parser(parser)
    parsed = parser.parse_args(["run", "tracking.build", "--project", "acme", "--args-file", str(args_file)])
    assert parsed.origin == "routine"
    cli.dispatch(parsed)

    reply = _json(capsys)
    assert (reply["status"], reply["step"], reply["kanban_task_id"]) == ("waiting_human", "approve", None)
    assert board.cards == {}  # judge 단계가 없는 루틴은 칸반 카드도, 모델 호출도 없다
    opened = [cards.get(acme, approval_id) for approval_id in reply["reason"]["approval_ids"]]
    assert [(card["status"], card["origin"]) for card in opened] == [("pending", "routine"), ("pending", "routine")]
    assert [(item["tag"], item["origin"]) for item in inbox.items("acme")] == [("approval", "routine"), ("approval", "routine")]

    # judge 단계가 있는 플레이북은 담당 에이전트의 카드에 실린다.
    cli.dispatch(parser.parse_args(["run", "brief.create", "--project", "acme", "--args", '{"request": "분기 브리프"}']))
    queued = _json(capsys)
    assert queued["status"] == "queued" and board.cards[queued["kanban_task_id"]]["assignee"] == "haven-cmo"


def test_run_refusals_are_exit_1_with_one_line(profiles, use, acme, board, capsys, monkeypatch):
    use(profiles)
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    assert _run("run", playbook="tracking.build", project="acme", run_args='{"items": []}', args_file=None, origin="routine") == 1
    assert "인자가 맞지 않는다" in capsys.readouterr().err
    assert _run("run", playbook="tracking.build", project="acme", run_args="{nope", args_file=None, origin="routine") == 1
    assert capsys.readouterr().err.startswith("✗ ")
