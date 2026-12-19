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
    if command == "model":
        extra = {"assign": None, "key_models": False, **extra}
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
    profiles.create_profile("haven-performance", "사용자 프로필")
    assert _run("setup") == 3
    assert capsys.readouterr().err.startswith("✗ 같은 이름의 프로필이 이미 있고")


def test_uninstall_in_another_hermes_home_is_exit_4_and_changes_nothing(profiles, use, home, capsys):
    provision.setup(profiles, load_roster(), SetupOptions())
    other = FakeProfiles(home / "other-hermes")
    other.create_profile("haven-performance", "사용자 프로필")
    use(other)

    assert _run("uninstall") == 4

    error = capsys.readouterr().err
    assert "다른 Hermes 홈의 것" in error and "Traceback" not in error
    assert other.profile_exists("haven-performance")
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


def test_solo_cli_run_keeps_its_owner_after_reindex_and_resume_in_team_mode(profiles, use, acme, board, capsys, monkeypatch):
    import json

    from conftest import approved_brief, delete_index

    from haven_marketing import settings
    from haven_marketing.runner import controls, engine
    from haven_marketing.runner.reconcile import reconcile
    from haven_marketing.state import index

    use(profiles)
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    approved_brief(acme)
    settings.save_global({"team_mode": "solo"})
    assert _run("run", playbook="tracking.build", project="acme", run_args=json.dumps({"items": ITEMS}),
                args_file=None, origin="user") == 0
    queued = _json(capsys)
    task = queued["kanban_task_id"]
    assert board.cards[task]["assignee"] == "haven-cmo"
    board.close_card(task, "외부 종료")
    settings.save_global({"team_mode": "team"})
    delete_index()
    index.reindex()
    assert reconcile(board)[0]["status"] == "interrupted"
    resumed = controls.resume("acme", queued["run_id"], board)
    assert resumed["kanban_task_id"] != task
    assert board.cards[resumed["kanban_task_id"]]["assignee"] == "haven-cmo"
    assert engine.get("acme", queued["run_id"])["agent"] == "cmo"


def test_run_refusals_are_exit_1_with_one_line(profiles, use, acme, board, capsys, monkeypatch):
    use(profiles)
    monkeypatch.setattr(hermes_host, "KanbanBoard", lambda dispatch_tool=None: board)
    assert _run("run", playbook="tracking.build", project="acme", run_args='{"items": []}', args_file=None, origin="routine") == 1
    assert "인자가 맞지 않는다" in capsys.readouterr().err
    assert _run("run", playbook="tracking.build", project="acme", run_args="{nope", args_file=None, origin="routine") == 1
    assert capsys.readouterr().err.startswith("✗ ")


def test_setup_puts_the_sample_project_in_once_and_can_be_told_not_to(profiles, use, capsys):
    """PRD §2.2: 설치하면 샘플 프로젝트가 들어 있다. 다시 setup 해도 하나뿐이고, --no-sample 이면 만들지 않는다."""
    from haven_marketing.state import projects

    use(profiles)
    assert _run("setup", no_sample=True) == 0 and projects.list_all() == []
    assert _run("setup") == 0 and "샘플 프로젝트: sample" in capsys.readouterr().out
    assert _run("setup") == 0 and "샘플 프로젝트" not in capsys.readouterr().out
    assert [meta["slug"] for meta in projects.list_all()] == ["sample"]


def test_setup_that_cannot_make_the_sample_finishes_without_a_half_made_one_and_tries_again_next_time(profiles, use, capsys, monkeypatch):
    """샘플을 만들다 실패해도 설치는 끝난다. 덜 만든 샘플은 화면에 나오는 자리에 없고, 다음 setup 이 다시 만든다."""
    from haven_marketing import sample
    from haven_marketing.state import layout, projects
    from haven_marketing.state.workspace import StateError

    use(profiles)
    answer = sample._answer

    def failing(project, playbook, *args, **kwargs):
        if playbook == "research.run":
            raise StateError("자료가 검사를 통과하지 못했다")
        return answer(project, playbook, *args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(sample, "_answer", failing)
        assert _run("setup") == 0 and "! 샘플 프로젝트를 만들지 못했다: 자료가 검사를 통과하지 못했다" in capsys.readouterr().out
    assert projects.list_all() == [] and not layout.workspace_dir("sample").exists()
    assert _run("setup") == 0 and "샘플 프로젝트: sample" in capsys.readouterr().out
    assert [meta["slug"] for meta in projects.list_all()] == ["sample"]


def test_the_sample_command_puts_it_in_reports_a_failure_as_exit_1_and_can_record_a_skip(profiles, use, capsys, monkeypatch):
    """`hermes haven sample`: Haven 앱이 샘플만 넣을 때 부른다(부록 A). 실패는 한 줄 사유와 종료 코드 1, --skip 은 더 시도하지 않게 적는다."""
    from haven_marketing import sample
    from haven_marketing.state import layout, projects
    from haven_marketing.state.workspace import StateError

    use(profiles)
    assert _run("setup", no_sample=True) == 0
    capsys.readouterr()

    def failing(*args, **kwargs):
        raise StateError("샘플 자료가 검사를 통과하지 못했다")

    with monkeypatch.context() as patched:
        patched.setattr(sample, "_answer", failing)
        with pytest.raises(SystemExit) as stopped:
            cli.dispatch(argparse.Namespace(haven_command="sample", skip=False))
    assert stopped.value.code == 1 and "✗ 샘플 자료가 검사를 통과하지 못했다" in capsys.readouterr().err
    assert projects.list_all() == [] and not layout.sample_mark().exists()

    assert _run("sample", skip=False) == 0 and "샘플 프로젝트: sample" in capsys.readouterr().out
    assert [meta["slug"] for meta in projects.list_all()] == ["sample"]
    assert _run("sample", skip=False) == 0 and "넣을 것이 없다" in capsys.readouterr().out

    layout.sample_mark().unlink()
    assert _run("sample", skip=True) == 0 and '"skipped"' in layout.sample_mark().read_text(encoding="utf-8")


def _model(monkeypatch, key: str | None = "sk-test", **extra) -> int:
    if key is None:
        monkeypatch.delenv("HAVEN_MODEL_API_KEY", raising=False)
    else:
        monkeypatch.setenv("HAVEN_MODEL_API_KEY", key)
    return _run("model", **{"base_url": "http://127.0.0.1:9/v1", "model": "some-model", "no_check": True, "status": False,
                          "begin": None, "cancel_login": None, "disconnect": False, "provider": None, **extra})


def test_the_model_connection_is_written_only_into_a_runtime_haven_manages(profiles, use, capsys, monkeypatch):
    """PRD §2.2: Path A에서는 Haven이 런타임의 설정 파일에 모델과 키를 직접 쓴다. 사용자의 Hermes(Path B)에는 쓰지 않는다."""
    import json

    from haven_marketing import read_yaml

    use(profiles)
    assert _run("setup", no_sample=True) == 0
    root = profiles.root() / "config.yaml"
    before = root.read_bytes()
    assert _model(monkeypatch) == 1 and "Haven 전용 설치가 아니다" in capsys.readouterr().err
    assert root.read_bytes() == before

    (profiles.root() / ".managed").write_text("haven\n", encoding="utf-8")
    assert _model(monkeypatch, key=None) == 1 and root.read_bytes() == before, "키가 없으면 쓰지 않는다"
    assert _model(monkeypatch, base_url="ftp://example.com") == 1 and root.read_bytes() == before
    monkeypatch.setenv("HAVEN_MODEL_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("HAVEN_MODEL_NAME", "from-environment")
    assert _model(monkeypatch, base_url=None, model=None) == 0
    saved = read_yaml(root)["model"]
    assert (saved["base_url"], saved["default"]) == ("https://test.invalid/v1", "from-environment")
    assert _model(monkeypatch) == 0
    out = capsys.readouterr().out
    assert "설정 파일 5개" in out and "sk-test" not in out, "키는 출력에 나오지 않는다"
    for config in (root, *(profiles.profile_dir(name) / "config.yaml" for name in load_roster().profile_names())):
        assert read_yaml(config)["model"] == {"default": "some-model", "provider": "custom", "base_url": "http://127.0.0.1:9/v1",
                                              "api_key": "sk-test"}
    assert _run("model", base_url=None, model=None, no_check=True, status=True) == 0
    assert json.loads(capsys.readouterr().out) == {
        "managed": True, "base_url": "http://127.0.0.1:9/v1", "model": "some-model",
        "has_key": True, "method": "key", "provider": "custom",
    }


def test_a_connection_that_fails_the_trial_call_is_not_written(profiles, use, capsys, monkeypatch):
    """flow.md §1: 키는 시험 호출로 확인한다. 확인하지 못한 연결은 쓰지 않는다."""
    import http.server
    import json
    import threading

    sent: list[dict] = []
    refusal = [b'{"error": "bad key"}']

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            ok = self.headers.get("Authorization") == "Bearer sk-good"
            body = b'{"choices": []}' if ok else refusal[0]
            self.send_response(200 if ok else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        use(profiles)
        assert _run("setup", no_sample=True) == 0
        (profiles.root() / ".managed").write_text("haven\n", encoding="utf-8")
        root = profiles.root() / "config.yaml"
        before = root.read_bytes()
        url = f"http://127.0.0.1:{server.server_port}/v1"
        assert _model(monkeypatch, key="sk-bad", base_url=url, no_check=False) == 1
        refused = capsys.readouterr().err
        assert "HTTP 401" in refused and "bad key" not in refused and "sk-bad" not in refused
        assert root.read_bytes() == before
        # 키를 되돌려 보내는 공급자: 오류 글의 길이 한도나 읽기 한도에 키가 걸려 잘려도 앞부분이 남지 않는다.
        echoed = "sk-bad-" + "0123456789abcdef" * 4
        for body in ("x" * 180 + echoed, " " * (4096 - 10) + echoed + " tail", "again " + echoed + " twice " + echoed):
            refusal[0] = body.encode("utf-8")
            assert _model(monkeypatch, key=echoed, base_url=url, no_check=False) == 1, body[:40]
            refused = capsys.readouterr().err
            assert "HTTP 401" in refused and "sk-b" not in refused and "0123" not in refused, refused
        assert root.read_bytes() == before
        assert _model(monkeypatch, key="sk-good", base_url=url, no_check=False) == 0 and root.read_bytes() != before
        # 공급자마다 이름이 다른 선택 인자(길이 제한 등)는 보내지 않는다: 멀쩡한 키가 거부되지 않게.
        assert all(set(body) == {"model", "messages"} for body in sent)
    finally:
        server.shutdown()
