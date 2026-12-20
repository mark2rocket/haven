"""`hermes haven` 명령: setup · update · doctor · uninstall · model · sample, 그리고 인자만으로 실행을 시작하는 run."""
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

    setup = commands.add_parser("setup", help="프로필 4개와 설정을 만들고 샘플 프로젝트를 넣는다")
    add_setup_options(setup)
    setup.add_argument("--no-sample", action="store_true", help="샘플 프로젝트를 만들지 않는다")
    model = commands.add_parser("model", help="Haven 전용 Hermes(Path A)의 모델 연결을 쓴다. 키는 환경 변수 HAVEN_MODEL_API_KEY 로 준다")
    model.add_argument("--base-url", help="OpenAI 호환 끝점 주소 (예: https://openrouter.ai/api/v1)")
    model.add_argument("--model", help="모델 이름")
    model.add_argument("--no-check", action="store_true", help="시험 호출 없이 쓴다")
    mode = model.add_mutually_exclusive_group()
    mode.add_argument("--assign", help="에이전트 ID별 모델 이름 JSON")
    mode.add_argument("--key-models", action="store_true", help="연결 전 키로 조회한 모델 이름 목록")
    mode.add_argument("--provider", help="승인한 구독의 공급자 ID")
    mode.add_argument("--cancel-login", help="중단한 로그인의 공급자 ID")
    mode.add_argument("--begin", help="로그인을 시작할 공급자 ID")
    mode.add_argument("--disconnect", action="store_true", help="계정 연결을 끊고 설정을 지운다")
    mode.add_argument("--status", action="store_true", help="지금 적힌 연결을 JSON 으로 보인다(키는 있는지만)")
    sample = commands.add_parser("sample", help="샘플 프로젝트만 넣는다(아직 넣지 않았을 때). Haven 앱이 부른다")
    sample.add_argument("--skip", action="store_true", help="만들지 않고, 앞으로도 넣지 않기로 적는다")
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
    from .. import compat, hermes_host
    from ..contracts.store import ContractError
    from ..roster import load_roster
    from ..state.log import LogCorrupt
    from ..state.workspace import StateError
    from . import doctor, provision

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

    if command == "model":
        import os

        from . import model

        if args.assign is not None:
            from .. import team_models

            if args.base_url is not None or args.model is not None or args.no_check:
                raise ValueError("에이전트별 변경은 --assign만 받습니다.")
            print(json.dumps(team_models.assign(profiles, json.loads(args.assign)), ensure_ascii=False))
            return 0
        if args.key_models:
            model.installation(profiles)
            print(json.dumps(model.key_models(os.environ.get("HAVEN_MODEL_BASE_URL", ""),
                                              os.environ.get(model.KEY_ENV, "").strip())))
            return 0
        if args.status:
            print(json.dumps(model.status(profiles), ensure_ascii=False))
            return 0
        if args.begin:
            model.begin(profiles, args.begin)
            return 0
        if args.cancel_login:
            model.cancel_login(profiles, args.cancel_login)
            return 0
        if args.disconnect:
            model.disconnect(profiles)
            return 0
        name = args.model if args.model is not None else os.environ.get("HAVEN_MODEL_NAME", "")
        if args.provider:
            written, verified = model.subscribe(profiles, load_roster(), args.provider, name)
            print(json.dumps({"verified": verified, "count": len(written)}))
            return 0
        url = args.base_url if args.base_url is not None else os.environ.get("HAVEN_MODEL_BASE_URL", "")
        written = model.connect(profiles, load_roster(), base_url=url, model=name,
                                api_key=os.environ.get(model.KEY_ENV, ""), check=not args.no_check)
        print(f"모델 연결을 썼다: 설정 파일 {len(written)}개")
        return 0

    if command == "sample":
        from .. import sample

        if args.skip:
            sample.skip()
            print("샘플 프로젝트: 넣지 않기로 적었다")
            return 0
        made = sample.create()  # 만들지 못하면 사유 한 줄과 종료 코드 1(dispatch)
        print(f"샘플 프로젝트: {made}" if made else "샘플 프로젝트: 넣을 것이 없다")
        return 0

    if command == "run":
        from ..runner import engine

        run_args = json.loads(args.args_file.read_text(encoding="utf-8")) if args.args_file else json.loads(args.run_args)
        # 사람이 아니라 예약·스크립트가 부르는 진입점이다. 승인은 여기서 되지 않는다: 게이트에서 멈추고 카드가 뜬다.
        reply = engine.start(args.playbook, args.project, run_args, engine.Caller(actor="system"), origin=args.origin,
                             board=hermes_host.KanbanBoard())
        print(json.dumps(reply, ensure_ascii=False))
        return 0

    problems = compat.problems()
    if problems:
        for problem in problems:
            print(f"✗ {problem}")
        return 2
    options = provision.SetupOptions(skills_dir=args.skills_dir, dispatch_interval=args.dispatch_interval)
    try:
        report = provision.setup(profiles, None, options, update=command == "update")
    except provision.MissingInstallation as missing:
        print(missing)
        return 1
    for line in report.lines:
        print(line)
    if command == "setup" and not getattr(args, "no_sample", False):
        from .. import sample

        try:
            made = sample.create()
        except (StateError, ContractError, LogCorrupt, ValueError) as failed:  # 샘플이 없어도 설치는 끝난 것이다
            print(f"! 샘플 프로젝트를 만들지 못했다: {failed}")
        else:
            if made:
                print(f"샘플 프로젝트: {made}")
    return 0
