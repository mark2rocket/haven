"""`hermes haven` 명령: setup · update · doctor · uninstall, 그리고 인자만으로 실행을 시작하는 run."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HELP = "Haven 마케팅 레이어 설치·점검·제거"


def setup_parser(parser: argparse.ArgumentParser) -> None:
    """Hermes가 `hermes haven` 하위 파서를 넘겨준다(ctx.register_cli_command 의 setup_fn)."""
    commands = parser.add_subparsers(dest="haven_command", required=True)

    def add_setup_options(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--skills-dir", type=Path, help="등록할 스킬 폴더 (기본: 배포된 기본 스킬 팩)")
        sub.add_argument(
            "--dispatch-interval", type=int, metavar="초", help="칸반 디스패처 주기. Haven 전용 설치(Path A)에서 줄인다"
        )

    add_setup_options(commands.add_parser("setup", help="프로필 4개와 설정을 만든다"))
    add_setup_options(commands.add_parser("update", help="프로필과 설정을 현재 플러그인 버전에 맞춘다"))
    doctor = commands.add_parser("doctor", help="Hermes 버전, 플러그인, 프로필을 점검한다")
    doctor.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력한다")
    doctor.add_argument("--reindex", action="store_true", help="인덱스 DB를 state_log 에서 다시 만든다")
    commands.add_parser("uninstall", help="Haven이 Hermes에 쓴 것만 되돌린다")
    run = commands.add_parser("run", help="인자만으로 플레이북 실행을 시작한다 (루틴·예약 실행의 진입점)")
    run.add_argument("playbook", help="플레이북 ID (예: tracking.build)")
    run.add_argument("--project", required=True, help="프로젝트 슬러그")
    run.add_argument("--args", dest="run_args", default="{}", help="플레이북 인자(JSON)")
    run.add_argument("--args-file", type=Path, help="플레이북 인자가 든 JSON 파일")
    run.add_argument("--origin", choices=("user", "routine", "proactive"), default="routine",
                     help="실행의 출처. 게이트의 승인 카드에 남는다 (기본: routine)")


# 종료 코드: 1 점검 실패·Hermes 명령 실패, 2 Hermes 버전 미달, 3 같은 이름의 남의 프로필,
#           4 설치 기록이 다른 Hermes 홈의 것, 5 설정 파일을 안전하게 고칠 수 없음
def dispatch(args: argparse.Namespace) -> None:
    """Hermes가 부르는 처리 함수. 실패는 한 줄 사유와 종료 코드로 알린다."""
    from ..contracts.store import ContractError
    from ..state.log import LogCorrupt
    from ..state.workspace import StateError
    from . import install_record, provision

    try:
        code = _run(args)
    except provision.ProfileConflict as conflict:
        code = _fail(3, conflict)
    except provision.WrongHermesHome as wrong_home:
        code = _fail(4, wrong_home)
    except install_record.ConfigConflict as conflict:
        code = _fail(5, conflict)
    except (RuntimeError, StateError, ContractError, LogCorrupt, ValueError) as failure:  # Hermes 명령 실패, 거부된 실행·상태, 깨진 로그
        code = _fail(1, failure)
    if code:
        raise SystemExit(code)


def _fail(code: int, reason: Exception) -> int:
    print(f"✗ {reason}", file=sys.stderr)
    return code


def _run(args: argparse.Namespace) -> int:
    from .. import compat, hermes_host, playbooks
    from ..roster import load_roster
    from . import doctor, install_record, provision

    profiles = hermes_host.ProfileHost()
    command = args.haven_command

    if command == "doctor" and args.reindex:
        from ..state import index

        report = index.reindex()
        if args.json:
            print(json.dumps(report, ensure_ascii=False))
        else:
            for project, lines in report["projects"].items():
                print(f"✓ {project}: 로그 {lines}줄에서 인덱스를 다시 만들었다")
            for folder in report["unlogged_folders"]:
                print(f"! 로그에 없는 버전 폴더(쓰다 끊긴 흔적): {folder}")
            for project in report["forgotten"]:
                print(f"! 폴더가 사라진 프로젝트의 인덱스 행을 지웠다: {project}")
        return 0

    if command == "doctor":
        checks = doctor.run_checks(profiles, load_roster())
        if args.json:
            print(json.dumps([check.__dict__ for check in checks], ensure_ascii=False))
        else:
            for check in checks:
                print(f"{'✓' if check.ok else '✗'} {check.name}: {check.detail}")
        return 0 if all(check.ok for check in checks) else 1

    if command == "uninstall":
        for line in provision.uninstall(profiles).lines:
            print(line)
        return 0

    if command == "run":
        from ..runner import engine

        run_args = json.loads(args.args_file.read_text(encoding="utf-8")) if args.args_file else json.loads(args.run_args)
        playbook = playbooks.find(args.playbook)
        assignee = load_roster().by_id(playbook.agent).profile if playbook else None
        # 사람이 아니라 예약·스크립트가 부르는 진입점이다. 승인은 여기서 되지 않는다: 게이트에서 멈추고 카드가 뜬다.
        reply = engine.start(args.playbook, args.project, run_args, engine.Caller(actor="system"), origin=args.origin,
                             board=hermes_host.KanbanBoard(), assignee=assignee)
        print(json.dumps(reply, ensure_ascii=False))
        return 0

    problems = compat.problems()
    if problems:
        for problem in problems:
            print(f"✗ {problem}")
        return 2
    if command == "update" and install_record.load_state() is None:
        print("설치 기록이 없다. 먼저 `hermes haven setup` 을 실행한다.")
        return 1
    options = provision.SetupOptions(skills_dir=args.skills_dir, dispatch_interval=args.dispatch_interval)
    report = provision.setup(profiles, load_roster(), options)
    for line in report.lines:
        print(line)
    return 0
