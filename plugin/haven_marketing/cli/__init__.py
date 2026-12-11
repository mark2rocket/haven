"""`hermes haven` 명령: setup · update · doctor · uninstall."""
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
    doctor.add_argument("--reindex", action="store_true", help="인덱스 DB를 파일과 state_log 에서 다시 만든다")
    commands.add_parser("uninstall", help="Haven이 Hermes에 쓴 것만 되돌린다")
    approve = commands.add_parser("poc-approve", help="(M0 PoC) 게이트에서 멈춘 실행을 승인해 이어 가게 한다")
    approve.add_argument("project")
    approve.add_argument("run_id")


# 종료 코드: 1 점검 실패·Hermes 명령 실패, 2 Hermes 버전 미달, 3 같은 이름의 남의 프로필,
#           4 설치 기록이 다른 Hermes 홈의 것, 5 설정 파일을 안전하게 고칠 수 없음
def dispatch(args: argparse.Namespace) -> None:
    """Hermes가 부르는 처리 함수. 실패는 한 줄 사유와 종료 코드로 알린다."""
    from ..runner.poc import RunError
    from ..state.log import LogCorrupt
    from . import install_record, provision

    try:
        code = _run(args)
    except provision.ProfileConflict as conflict:
        code = _fail(3, conflict)
    except provision.WrongHermesHome as wrong_home:
        code = _fail(4, wrong_home)
    except install_record.ConfigConflict as conflict:
        code = _fail(5, conflict)
    except (RuntimeError, RunError, LogCorrupt) as failure:  # Hermes 명령 실패, 실행 상태 오류, 깨진 상태 로그
        code = _fail(1, failure)
    if code:
        raise SystemExit(code)


def _fail(code: int, reason: Exception) -> int:
    print(f"✗ {reason}", file=sys.stderr)
    return code


def _run(args: argparse.Namespace) -> int:
    from .. import compat, hermes_host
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

    if command == "poc-approve":
        from ..runner import poc

        print(json.dumps(poc.approve_gate(args.project, args.run_id, hermes_host.KanbanBoard()), ensure_ascii=False))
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
