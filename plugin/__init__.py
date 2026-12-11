"""Hermes 플러그인 진입점: haven-marketing.

Hermes는 이 폴더를 플러그인으로 읽고 register(ctx) 를 부른다.
`haven_marketing` 패키지를 한 이름으로만 가져오게 하려고 플러그인 폴더를 sys.path 에 넣는다
(프로필마다 링크로 걸려 있어도 실제 경로는 하나다).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

_PLUGIN_DIR = str(Path(__file__).resolve().parent)
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

log = logging.getLogger("haven_marketing")


def register(ctx) -> None:
    from haven_marketing import LOCKED_TOOLSETS, cli, compat, hermes_host
    from haven_marketing.hooks.tool_guard import make_tool_guard
    from haven_marketing.roster import load_roster
    from haven_marketing.runner import agent_tools

    # `hermes haven doctor` 는 호환되지 않는 Hermes 에서도 떠야 원인을 알려 줄 수 있다.
    if callable(getattr(ctx, "register_cli_command", None)):
        ctx.register_cli_command(
            name="haven", help=cli.HELP, setup_fn=cli.setup_parser, handler_fn=cli.dispatch, description=cli.HELP
        )

    problems = compat.problems(ctx)
    if problems:
        # 호환되지 않으면 도구와 훅을 올리지 않는다(부록 G).
        log.warning("haven-marketing 을 올리지 않는다: %s (`hermes haven doctor` 로 확인)", "; ".join(problems))
        return

    roster = load_roster()
    ctx.register_hook(
        "pre_tool_call",
        make_tool_guard(hermes_host.active_profile, roster.profile_names(), hermes_host.tool_names(LOCKED_TOOLSETS)),
    )
    agent_tools.register(ctx, roster)
