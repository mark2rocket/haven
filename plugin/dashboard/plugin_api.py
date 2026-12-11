"""Haven REST·이벤트 API. Hermes가 `/api/plugins/haven-marketing/` 아래에 올린다(부록 F).

HTTP 인증은 Hermes가 한다(대시보드 세션 토큰 또는 게이트웨이 1회용 티켓). 이 파일에는 인증 코드가 없다.
WebSocket 은 Hermes의 HTTP 미들웨어를 거치지 않으므로 연결할 때 직접 확인한다.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

_PLUGIN_DIR = str(Path(__file__).resolve().parent.parent)
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

from haven_marketing import PLUGIN_NAME, compat, hermes_host, manifest  # noqa: E402
from haven_marketing.runner import poc  # noqa: E402
from haven_marketing.state import layout  # noqa: E402

router = APIRouter()

EVENT_POLL_SECONDS = 1.0
WS_POLICY_VIOLATION = 1008


@router.get("/health")
def health() -> dict:
    version = hermes_host.hermes_version()
    problems = compat.problems(version=version)
    return {
        "ok": not problems,
        "plugin": PLUGIN_NAME,
        "version": str(manifest()["version"]),
        "hermes": {"version": version.version, "commit": version.commit, "minimum": compat.minimum_version()},
        "haven_home": str(layout.haven_home()),
        "problems": problems,
    }


def _envelope(event_type: str, project_id: str, payload: dict) -> dict:
    """이벤트 봉투(부록 F)."""
    return {
        "type": event_type,
        "project_id": project_id,
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "payload": payload,
    }


@router.websocket("/events")
async def events(websocket: WebSocket) -> None:
    """이벤트 스트림 골격. M0은 실행 파일의 변화를 `run.updated` 로 보낸다.

    실행은 다른 프로세스(담당 프로필의 작업자)에서 돌 수 있어서 메모리 안의 큐가 아니라 파일을 본다.
    M1에서 상태 로그(state_log.jsonl)를 따라 읽는 방식으로 바꾸고 나머지 이벤트 유형을 더한다.
    """
    if not hermes_host.ws_authorized(websocket):
        await websocket.close(code=WS_POLICY_VIOLATION)
        return
    await websocket.accept()
    cursor = poc.now_ns()
    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=EVENT_POLL_SECONDS)
                if message["type"] == "websocket.disconnect":
                    return
            except asyncio.TimeoutError:
                pass
            cursor, runs = await asyncio.to_thread(poc.changed_runs, cursor)
            for run in runs:
                await websocket.send_json(
                    _envelope(
                        "run.updated",
                        run["project_id"],
                        {"run_id": run["id"], "status": run["status"], "current_step": run["current_step"]},
                    )
                )
    except WebSocketDisconnect:
        return
