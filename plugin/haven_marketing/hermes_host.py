"""Hermes에 닿는 유일한 모듈.

Haven이 쓰는 Hermes 표면을 여기 한 곳에 모은다. Hermes 플러그인 API에는 안정성 선언이 없으므로,
고정 커밋을 올릴 때는 이 파일과 scripts/e2e-*.sh 만 다시 본다(구현 플랜 §9).

Hermes 모듈은 함수 안에서 가져온다. 단위 테스트는 Hermes 없이 돌기 때문이다.
"`공개`"는 Hermes의 hermes_cli/data/plugin_api.json 에 있는 표면, "`내부`"는 거기 없는 표면이다.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class HermesVersion:
    version: str | None  # 예: "1.0.2". 태그를 읽지 못하면 None
    commit: str | None


def hermes_version() -> HermesVersion:
    """내부: hermes_cli.version_info."""
    from hermes_cli.version_info import get_version_info

    info = get_version_info()
    version = info.base_version if info.base_version and info.base_version != "unknown" else None
    return HermesVersion(version=version, commit=info.commit)


def hermes_root() -> Path:
    """프로필과 무관한 Hermes 루트 홈(~/.hermes 또는 ~/.haven/runtime). 내부: hermes_constants."""
    from hermes_constants import get_default_hermes_root

    return Path(get_default_hermes_root())


def active_profile() -> str:
    """지금 도구를 부른 에이전트의 프로필 이름. 칸반 작업자, CLI 채팅(`hermes chat` 도 게이트웨이가 턴을 돈다),
    앱 채팅(`/api/ws`)에서 맞는 값을 주는 것을 확인했다(scripts/e2e-kanban.sh). 내부: hermes_cli.profiles."""
    from hermes_cli.profiles import get_active_profile_name

    return get_active_profile_name()


def last_message_times(profile: str, sessions: set[str]) -> dict[str, float]:
    """Hermes 1.0.2 내부. 세션 목록의 last_active에는 메시지가 없는 활동도 들어간다.
    프로필마다 한 번, 직접 연결된 세션의 표시 기록에서 본문 없이 시각만 읽는다.
    """
    import re
    import sqlite3
    from contextlib import closing

    if not sessions or not re.fullmatch(r"haven-[a-z0-9-]+", profile):
        return {}
    try:
        from persistence_assembly import profile_scope, store_location

        scope = profile_scope(profile)
        if scope.name != profile:
            return {}
        path = store_location(scope)
        if path is None or not path.is_file() or path.is_symlink():
            return {}
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            # 고정 버전의 persistence.core.conventions와 같은 유효 시각 범위만 집계한다.
            rows = db.execute(
                "SELECT ids.value, (SELECT MAX(timestamp) FROM messages WHERE session_id=ids.value"
                " AND (active=1 OR compacted=1) AND role IN ('user','assistant')"
                " AND typeof(timestamp) IN ('integer','real') AND timestamp BETWEEN 0 AND ?)"
                " FROM json_each(?) ids",
                (4_200_000_000, json.dumps(list(sessions))),
            )
            return {sid: stamp for sid, stamp in rows if stamp is not None}
    except (ImportError, OSError, sqlite3.Error, ValueError):
        # 저장소가 없거나 호환되지 않아도 연결 목록은 그대로 읽는다.
        return {}


def session_message(session_id: str | None, role: str) -> dict | None:
    """Hermes 1.0.2의 공개 읽기 인터페이스. 현재 프로필·세션 밖의 메시지는 읽지 않는다."""
    if not session_id:
        return None
    try:
        from persistence.conversation.messages import TranscriptRead, TranscriptView
        from persistence_assembly import open_persistence_reader, profile_scope

        latest = role == "user"
        with open_persistence_reader(profile_scope().profile_dir) as store:
            offset = 0
            while True:
                page = TranscriptRead(view=TranscriptView.DISPLAY, latest=latest, limit=16, offset=offset)
                rows = store.messages.read_transcript(session_id, page)
                for row in reversed(rows) if latest else rows:
                    if row.role != role or row.compressed_summary:
                        continue
                    # 도구만 부른 첫 응답이나 읽을 수 없는 원문을 다른 글로 대신하지 않는다.
                    if not isinstance(row.content, str) or not row.content.strip():
                        return None
                    ts = (datetime.fromtimestamp(row.timestamp, timezone.utc).isoformat(timespec="milliseconds")
                          if row.timestamp is not None else None)
                    return {"text": row.content, "ts": ts}
                if len(rows) < page.limit:
                    return None
                offset += len(rows)
    except Exception:
        # 세션 저장소 장애로 실행을 막거나 예외에 담긴 대화 내용을 기록하지 않는다.
        return None


def tool_names(toolsets: tuple[str, ...]) -> frozenset[str]:
    """도구셋 이름을 그 안의 도구 이름으로 푼다. 내부: tools.toolsets."""
    from tools.toolsets import resolve_toolset

    names: set[str] = set()
    for toolset in toolsets:
        resolved = resolve_toolset(toolset)
        if not resolved:
            raise LookupError(f"Hermes에 없는 도구셋: {toolset}")
        names.update(resolved)
    return frozenset(names)


def uncached_check(check: Callable[[], bool]) -> Callable[[], bool]:
    """도구 노출 검사(check_fn)의 결과를 캐시하지 않게 표시한다. 프로필마다 답이 달라서다.
    내부: tools.registry."""
    from tools.registry import no_cache_check_fn

    return no_cache_check_fn(check)


def kanban_worker_task() -> str | None:
    """디스패처가 띄운 작업자라면 맡은 카드의 ID. Hermes가 작업자 세션에 넣는 환경 변수다."""
    return (os.environ.get("HERMES_KANBAN_TASK") or "").strip() or None


def ws_authorized(websocket) -> bool:
    """플러그인 WebSocket 연결의 인증. Hermes는 WS 인증용 공개 함수를 주지 않아서
    기본 kanban 플러그인과 같은 내부 함수 쌍을 쓴다. 가져오지 못하면 거부한다.
    내부: hermes_cli.web_server_chat."""
    try:
        from hermes_cli import web_server_chat
    except ImportError:
        return False
    return bool(web_server_chat._ws_auth_ok(websocket)) and bool(web_server_chat._ws_request_is_allowed(websocket))


def url_carries_secret(url: str) -> bool:
    """Hermes가 가진 비밀 값(API 키, 토큰)이 그 URL 에 실렸는가. 내부: agent.redaction.url."""
    from agent.redaction.url import url_carries_secret as carries

    return bool(carries(url))


class ChromiumUnavailable(RuntimeError):
    """내장 Chromium 을 띄우지 못했다(내려받지 않았거나 실행 실패). 메시지는 Hermes의 안내다."""


def chromium_args() -> list[str]:
    """기동 인자 뒤에 Hermes가 덧붙이는 설정. 내부: browser.session_cloud."""
    from browser.session_cloud import chromium_args as configured

    return configured()


def launch_chromium(key: str, *, extra_args: tuple[str, ...] = ()) -> str:
    """Hermes가 받아 둔 Chromium 을 임시 프로필·헤드리스로 띄우고 CDP 끝점을 돌려준다. 같은 key 면 띄운 것을 다시 쓴다.
    자식 환경에는 자격 증명이 없다. 내부: browser.launcher, browser.session."""
    from browser.launcher import launch_chromium as launch
    from browser.session import build_browser_env

    browser, error = launch(key, headed=False, extra_args=extra_args, env=build_browser_env())
    if browser is None:
        raise ChromiumUnavailable(str(error or "내장 Chromium 을 시작할 수 없다"))
    return browser.cdp_url


def stop_chromium(key: str) -> None:
    """launch_chromium 으로 띄운 브라우저를 닫는다. 내부: browser.launcher."""
    from browser.launcher import stop_browser

    stop_browser(key)


def chromium_installed() -> bool:
    """내장 Chromium 이 디스크에 있는가. 내려받기를 시작하지 않는다. 내부: browser.launcher."""
    from browser import launcher

    return bool(launcher._resolve_executable())


def browser_child_env() -> dict:
    """브라우저 자식 프로세스의 환경(자격 증명 없음). 내부: browser.session."""
    from browser.session import build_browser_env

    return build_browser_env()


GUARD_SETTLE_SECONDS = 300.0  # Hermes 가 새 프로필에 기본 플러그인을 마저 까는 일을 기다리는 한도
GUARD_SERVE_SECONDS = 15.0  # 떠 있는 게이트웨이가 새 프로필을 싣기 시작할 때까지 다시 묻는 한도


def guard_verdict(settled: bool, answer: dict | None, reached: bool) -> str | None:
    """그 프로필에서 차단 훅이 돌 준비가 됐는가. 됐으면 None, 아니면 사유.
    settled: Hermes 의 기본 플러그인 설치가 끝났다. reached: 떠 있는 게이트웨이가 있다. answer: 그 게이트웨이의 `reload-plugins` 답."""
    from . import PLUGIN_NAME

    if not settled:
        return "Hermes가 기본 플러그인을 설치하는 일이 끝나지 않았다"
    if not reached:
        return None  # 떠 있는 게이트웨이가 없다. 다음에 뜰 때 프로필 설정대로 Haven 플러그인을 싣는다
    if not answer:
        return "떠 있는 게이트웨이가 플러그인을 다시 실었다는 답을 주지 않았다"
    if not answer.get("reloaded"):
        return f"떠 있는 게이트웨이가 이 프로필의 플러그인을 다시 싣지 않았다: {answer.get('error') or '사유 없음'}"
    hooks = {hook for row in answer.get("activations") or [] if isinstance(row, dict) and row.get("name") == PLUGIN_NAME
             for hook in (row.get("activated_now") or {}).get("hooks") or []}
    return None if "pre_tool_call" in hooks else "떠 있는 게이트웨이가 이 프로필에 Haven 차단 훅을 싣지 않았다"


def guard_surface() -> tuple[Callable[[float], bool], Callable[..., tuple[dict | None, bool]]]:
    """차단 훅 확인에 쓰는 Hermes 함수 둘: 다른 프로세스의 기본 플러그인 설치가 끝나기를 기다리기, 게이트웨이에 제어 동사 묻기.
    내부: hermes_cli.default_plugins.wait_out_other_pass, gateway.control_socket.query_gateway_control_checked."""
    from gateway.control_socket import query_gateway_control_checked
    from hermes_cli.default_plugins import wait_out_other_pass

    return wait_out_other_pass, query_gateway_control_checked


class ProfileHost:
    """Hermes 프로필 만들기·지우기. Hermes CLI(공개 계약)를 자식 프로세스로 부른다."""

    def __init__(self, root: Path | None = None):
        self._root = root

    def root(self) -> Path:
        if self._root is None:
            self._root = hermes_root()
        return self._root

    def profile_dir(self, name: str) -> Path:
        return self.root() / "profiles" / name

    def profile_exists(self, name: str) -> bool:
        return self.profile_dir(name).is_dir()

    def create_profile(self, name: str, description: str) -> None:
        # --no-alias: HERMES_HOME 밖(~/.local/bin/<이름>)에 래퍼를 만들지 않는다.
        self._profile_command("create", name, "--no-alias", "--description", description)

    def plugins_settled(self) -> bool:
        """Hermes 가 기본 플러그인을 뒤에서 마저 까는 일이 끝나기를 기다린다(한도 GUARD_SETTLE_SECONDS). 끝났으면 True."""
        return guard_surface()[0](GUARD_SETTLE_SECONDS)

    def guard_reason(self, name: str) -> str | None:
        """그 프로필에서 차단 훅이 돌 준비가 됐는지 확인한다. 됐으면 None, 아니면 사유(부록 F의 "훅이 비는 창").
        Hermes 는 프로필을 만든 뒤에도 기본 플러그인을 뒤에서 마저 깔고, 하나 깔 때마다 떠 있는 게이트웨이에 그 프로필의
        플러그인을 다시 싣게 한다. 다시 싣는 동안에는 훅이 불리지 않는다. 또 게이트웨이는 프로필 폴더가 생기자마자
        그때의 설정으로 플러그인을 싣기 때문에, Haven 이 뒤에 쓴 플러그인 연결은 다시 실어야 반영된다.
        그래서 설치가 끝난 뒤에(`plugins_settled`), 떠 있는 게이트웨이에 한 번 다시 싣게 하고 Haven 훅이 실렸다는 답을 받는다.
        이 확인이 곧 재적재 한 번이다: 부르는 쪽은 그 에이전트가 꺼져 있을 때만, Haven 잠금 안에서 부른다(그래서 여기서는
        설치를 기다리지 않는다). 내부: guard_surface 의 두 함수."""
        wait_out_other_pass, query_gateway_control_checked = guard_surface()
        settled = wait_out_other_pass(0)
        answer, reached = None, False
        deadline = time.monotonic() + GUARD_SERVE_SECONDS
        while settled:
            answer, reached = query_gateway_control_checked(
                self.root(), "reload-plugins", params={"home": str(self.profile_dir(name))}, timeout=30.0)
            if not reached or (answer or {}).get("reloaded") or time.monotonic() >= deadline:
                break
            time.sleep(1)  # 게이트웨이가 새 프로필 폴더를 아직 싣지 않았다
        return guard_verdict(settled, answer, reached)

    def delete_profile(self, name: str) -> None:
        try:
            self._profile_command("delete", name, "--yes")
        except RuntimeError:
            # 게이트웨이가 꺼져 있고 프로필에 세션 저장소가 있으면 Hermes 1.0.2는 폴더를 지우고도
            # "세션 신원 정리가 남았다"며 실패로 끝낸다. Hermes가 안내하는 재시도를 한 번 한다.
            if self.profile_exists(name):
                raise
            self._profile_command("purge-identity", name)

    def _profile_command(self, *args: str) -> None:
        result = _hermes_cli(self.root(), "profile", *args)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["사유 없음"]
            raise RuntimeError(f"hermes profile {' '.join(args)} 실패: {detail[0]}")


def profile_model(profile_dir: Path) -> str | None:
    """그 프로필이 쓰는 모델 이름(`config.yaml` 의 `model.default`, 공개 설정 키). 읽을 수 없으면 None."""
    from ruamel.yaml import YAML

    try:
        config = YAML(typ="safe").load((profile_dir / "config.yaml").read_text(encoding="utf-8")) or {}
    except Exception:  # 없는 파일, 깨진 YAML: 모른다
        return None
    model = config.get("model") if isinstance(config, dict) else None
    return model.get("default") if isinstance(model, dict) and isinstance(model.get("default"), str) else None


def default_soul() -> bytes | None:
    """Hermes 가 새 프로필의 SOUL.md 에 쓰는 기본 소개 글. 내부: hermes_cli.default_soul."""
    try:
        from hermes_cli.default_soul import DEFAULT_SOUL_MD
    except ImportError:  # 자리가 바뀐 Hermes: 기본 글인지 알 수 없으므로 어느 파일도 기본 글로 보지 않는다
        return None
    return DEFAULT_SOUL_MD.encode("utf-8")


CONTEXT_FILE_CHARS = 20_000  # 작은 모델에서도 Hermes 가 SOUL.md 를 자르지 않는 글자 수(agent.prompt_builder.CONTEXT_FILE_MAX_CHARS)


def context_file_limit(profile_dir: Path) -> int:
    """그 프로필에서 SOUL.md 가 잘리지 않는 글자 수. 공개 설정 키 `context_file_max_chars` 가 있으면 그 값이다."""
    from . import read_yaml

    try:
        value = read_yaml(profile_dir / "config.yaml").get("context_file_max_chars")
        return int(value) if isinstance(value, (int, float)) and value > 0 else CONTEXT_FILE_CHARS
    except Exception:  # 없는 파일, 깨진 YAML, 무한대
        return CONTEXT_FILE_CHARS


def _hermes_cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    """Hermes CLI(공개 계약)를 기본 프로필로 부른다."""
    import hermes_cli

    return subprocess.run(
        [sys.executable, "-m", "hermes_cli.main", "-p", "default", *args],
        cwd=Path(hermes_cli.__file__).resolve().parent.parent,
        env={**os.environ, "HERMES_HOME": str(root)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )


CARD_CREATOR = "haven"  # Haven 실행의 카드에 적는 만든 이(created_by). 실행과 잇는 줄이 붙기 전에도 Haven 카드임을 안다


class KanbanBoard:
    """Hermes 칸반(원본)에 카드를 만들고 상태를 바꾼다.

    카드 만들기·풀기·상태 읽기는 내부 모듈 hermes_cli.kanban_db 를 쓴다(공개 API 없음).
    작업자 자신의 막힘·완료는 Hermes의 칸반 도구를 그대로 부른다(공개: ctx.dispatch_tool).
    그래야 실행 소유 확인과 작업자 종료 처리가 Hermes 규칙대로 된다.
    """

    def __init__(self, dispatch_tool: Callable[..., str] | None = None):
        self._dispatch_tool = dispatch_tool

    def create_card(self, *, title: str, body: str, assignee: str, idempotency_key: str) -> str:
        from hermes_cli import kanban_db, kanban_db_connect

        with kanban_db_connect.connect_closing() as conn:
            return kanban_db.create_task(
                conn, title=title, body=body, assignee=assignee, created_by=CARD_CREATOR, idempotency_key=idempotency_key
            )

    def card_status(self, task_id: str) -> dict | None:
        from hermes_cli import kanban_db, kanban_db_connect

        def iso(epoch: int | None) -> str | None:
            return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds") if epoch else None

        with kanban_db_connect.connect_closing() as conn:
            task = kanban_db.get_task(conn, task_id)
            attempt = kanban_db.latest_run(conn, task_id) if task is not None and task.status == "running" else None
        if task is None:
            return None
        # heartbeat_at: 작업자의 마지막 활동. claimed_at: 지금 작업자가 카드를 잡은 때(끝난 시도면 None). 정체 판정이 쓴다.
        return {"status": task.status, "assignee": task.assignee, "block_kind": task.block_kind, "by_haven": task.created_by == CARD_CREATOR, "heartbeat_at": iso(getattr(task, "last_heartbeat_at", None)),
                "claimed_at": iso(attempt.started_at) if attempt is not None and attempt.ended_at is None else None}

    def reclaim_card(self, task_id: str, reason: str) -> bool:
        """정체 재시도(부록 C.1): 그 카드의 작업자를 끝내고 카드를 다시 `ready` 로 돌린다. 디스패처가 새 작업자를 띄운다.
        카드가 `running` 이 아니면 아무것도 하지 않고 False. 내부: kanban_db.reclaim_task(운영자 reclaim)."""
        from hermes_cli import kanban_db, kanban_db_connect

        with kanban_db_connect.connect_closing() as conn:
            return bool(kanban_db.reclaim_task(conn, task_id, reason=reason))

    def release_card(self, task_id: str) -> bool:
        """사람이 답한 뒤 카드를 다시 `ready`로 돌린다. 디스패처가 작업자를 새로 띄운다.

        같은 카드가 같은 사유로 두 번째 막히면 Hermes는 `blocked` 대신 `triage`로 보낸다
        (막힘 반복 차단, kanban_db.BLOCK_RECURRENCE_LIMIT). 그 카드는 `todo`를 거쳐 `ready`로 올린다.
        """
        from hermes_cli import kanban_db, kanban_db_connect

        with kanban_db_connect.connect_closing() as conn:
            if kanban_db.unblock_task(conn, task_id):
                return True
            if not kanban_db.specify_triage_task(conn, task_id, author="haven"):
                return False
            # 선행 카드가 없으면 Hermes가 `todo`를 곧바로 `ready`로 올리기도 한다. 아직 `todo`면 직접 올린다.
            if kanban_db.get_task(conn, task_id).status == "todo":
                kanban_db.promote_task(conn, task_id, actor="haven", reason="Haven 승인")
            return kanban_db.get_task(conn, task_id).status == "ready"

    def close_card(self, task_id: str, summary: str) -> bool:
        """작업자 밖에서 카드를 `done` 으로 닫는다(마지막 단계가 게이트인 실행의 승인, 취소).
        Hermes는 `triage` 카드를 바로 닫지 않으므로 `ready` 로 올린 뒤 닫는다. 살아 있는 작업자가 있어도 닫는다."""
        from hermes_cli import kanban_db, kanban_db_connect

        with kanban_db_connect.connect_closing() as conn:
            if kanban_db.complete_task(conn, task_id, summary=summary, force=True):
                return True
            task = kanban_db.get_task(conn, task_id)
            if task is None or task.status == "done":
                return task is not None
            if task.status == "triage":
                kanban_db.specify_triage_task(conn, task_id, author="haven")
            if kanban_db.get_task(conn, task_id).status == "todo":
                kanban_db.promote_task(conn, task_id, actor="haven", reason="Haven 실행 종료")
            return bool(kanban_db.complete_task(conn, task_id, summary=summary, force=True))

    def block_own_card(self, reason: str) -> None:
        """작업자 세션 안에서: 맡은 카드를 `blocked`(needs_input)로 바꾼다. 안 되면 KanbanError."""
        self._worker_tool("kanban_block", {"reason": reason, "kind": "needs_input"})

    def complete_own_card(self, summary: str) -> None:
        """작업자 세션 안에서: 맡은 카드를 `done`으로 바꾼다. 안 되면 KanbanError."""
        self._worker_tool("kanban_complete", {"summary": summary})

    def _worker_tool(self, name: str, args: dict) -> None:
        if self._dispatch_tool is None:
            raise KanbanError("작업자 세션 밖에서는 카드를 막거나 끝낼 수 없다")
        refusal = tool_refusal(self._dispatch_tool(name, args))
        if refusal is not None:
            raise KanbanError(f"{name}: {refusal}")
        # Hermes는 작업자가 끝날 때 "모델이 종료 도구를 직접 불렀는가"를 대화 기록에서 본다.
        # Haven이 대신 불렀으므로 그 기록이 없고, 그대로 두면 Hermes가 작업자를 두 번 더 재촉한다.
        # 카드가 실제로 바뀐 뒤에만, 이 작업자 프로세스(실행 1회용)에 한해 그 재촉을 끈다.
        # 내부: agent/kanban_stop.py 의 스위치.
        os.environ["HERMES_KANBAN_STOP_NUDGE"] = "0"


class KanbanError(RuntimeError):
    """Hermes 칸반이 카드 변경을 받아들이지 않았다."""


def tool_refusal(result: object) -> str | None:
    """Hermes 도구의 결과에서 거부 사유를 꺼낸다. 받아들였으면 None.
    Hermes 도구는 성공하면 `{"ok": true, …}`, 실패하면 `{"error": "…"}` 를 JSON 문자열로 준다."""
    try:
        body = json.loads(result) if isinstance(result, str) else result
    except ValueError:
        return f"읽을 수 없는 결과: {str(result)[:200]}"
    if not isinstance(body, dict):
        return f"읽을 수 없는 결과: {str(result)[:200]}"
    if body.get("error"):
        return str(body["error"])
    return None if body.get("ok") else f"성공 표시가 없는 결과: {str(result)[:200]}"


def _mask_oauth_log(record: logging.LogRecord) -> bool:
    # 고정판은 공급자가 반환한 본문을 예외 메시지와 traceback 양쪽에 넣을 수 있다.
    if record.module in {"oauth", "web_server_oauth"}:
        record.msg = "OAuth 요청 처리 (상세 정보 생략)"
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
    return True


def protect_login_logs() -> None:
    from .cli.model import managed_by_haven

    root = Path.home() / ".haven" / "runtime"
    if os.environ.get("HERMES_HOME") == str(root) and managed_by_haven(root):
        logging.getLogger("hermes_cli.web_server").addFilter(_mask_oauth_log)


def disconnect_provider(root: Path, provider: str) -> None:
    """내부: 대시보드 DELETE와 같은 경로. 프로필에서 부른 CLI도 루트에서만 끊는다."""
    from hermes_cli.auth import clear_provider_auth
    from hermes_constants import get_hermes_home

    if Path(get_hermes_home()).resolve() != root.resolve():
        raise RuntimeError("전용 Hermes 루트에서 계정 연결을 끊어야 한다")
    if provider == "nous":
        from hermes_cli.auth_nous import _clear_shared_nous_state, _nous_shared_store_path

        shared = _nous_shared_store_path()
        if shared != root / "shared/nous_auth.json" or shared.resolve() != shared:
            raise RuntimeError("전용 설치의 Nous 공유 인증 경로를 확인할 수 없다")
    clear_provider_auth(provider)
    if provider == "nous":
        # 대시보드 DELETE만으로는 남는다. Hermes logout과 같은 함수를 쓰되 실패를 확인한다.
        _clear_shared_nous_state("logout")
        if shared.exists():
            raise RuntimeError("Nous 공유 인증을 지우지 못했다")


def subscription_models(provider: str) -> list[str]:
    """내부: GET /api/model/options와 같은 생성기. 추천 기본값은 이용 권한의 증거가 아니다."""
    from hermes_cli.inventory import build_model_options_payload, load_picker_context

    payload = build_model_options_payload(load_picker_context())
    for row in payload["providers"]:
        if row.get("slug") == provider and row.get("authenticated") is not False:
            if row.get("free_tier_pending") or not isinstance(row.get("models"), list):
                return []
            unavailable = row.get("unavailable_models") or []
            return [name for name in row["models"] if name not in unavailable]
    return []


def check_subscription(provider: str, model: str, *, require_call: bool = False) -> str:
    """내부: 명시한 공급자의 어댑터만 사용한다. 자동 대체나 대화·도구·프로젝트 문맥은 없다."""
    # 고정판 보조 클라이언트에는 MiniMax 구독 전용 라우터가 없다.
    if provider == "minimax-oauth":
        if require_call:
            from agent.anthropic_adapter import build_anthropic_client
            from hermes_cli.auth_minimax import resolve_minimax_oauth_runtime_credentials

            runtime = resolve_minimax_oauth_runtime_credentials()
            client = build_anthropic_client(runtime["api_key"], runtime["base_url"], timeout=30, provider=provider)
            reply = client.messages.create(model=model, max_tokens=64, messages=[{"role": "user", "content": "ping"}])
            if reply.content:
                return "call"
            raise RuntimeError("시험 호출 실패")
        from hermes_cli.auth import get_minimax_oauth_auth_status

        if get_minimax_oauth_auth_status().get("logged_in"):
            return "status"
        raise RuntimeError("로그인 필요")

    from agent.auxiliary_client import resolve_provider_client

    client, resolved = resolve_provider_client(provider, model)
    if client and resolved:
        reply = client.chat.completions.create(
            model=resolved, messages=[{"role": "user", "content": "ping"}], timeout=30)
        if reply.choices and reply.choices[0].message.content:
            return "call"
    raise RuntimeError("시험 호출 실패")
