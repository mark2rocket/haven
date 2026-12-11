"""Haven REST 의 공통 부분: 실패를 `{ "error" }` 로 바꾸는 경로 클래스, 본문 읽기, 칸반 손잡이.

경로는 묶음별 모듈이 `new_router()` 로 만든 라우터에 달고, Hermes가 읽는 진입 파일(plugin/dashboard/plugin_api.py)이 모은다.
여기서 하는 쓰기는 전부 사람이 화면에서 한 일이다(`actor=user`).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from .. import calc, hermes_host
from ..contracts import artifact_types, store
from ..state import log
from ..state.workspace import Ctx, StateError

logger = logging.getLogger("haven_marketing")

USER = Ctx(actor="user")


def board() -> hermes_host.KanbanBoard:
    """작업자 밖에서 쓰는 칸반(카드 풀기·닫기·상태 읽기)."""
    return hermes_host.KanbanBoard()


def error(status: int, message: str, **more) -> JSONResponse:
    return JSONResponse({"error": message, **more}, status_code=status)


class BadRequest(ValueError):
    """형식이 틀린 요청(400)."""


def refusal(failure: Exception) -> JSONResponse:
    """코어의 거부와 틀린 요청을 HTTP 응답으로 바꾼다. 본문은 언제나 `{ "error": 사유, … }` 다(부록 F)."""
    if isinstance(failure, RequestValidationError):  # 깨진 JSON, 객체가 아닌 본문, 숫자가 아닌 버전 번호
        where = "; ".join(f"{'/'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in failure.errors())
        return error(400, f"요청의 형식이 맞지 않는다 ({where})")
    if isinstance(failure, artifact_types.ContractViolation):
        return error(422, str(failure), violations=failure.violations)
    if isinstance(failure, (store.ContractError, calc.CalcError)):
        return error(422, str(failure), problems=failure.problems)
    if isinstance(failure, StateError):  # RunError 포함
        return error(404 if str(failure).startswith("없는 ") else 409, str(failure))
    if isinstance(failure, ValueError):  # 형식이 맞지 않는 ID·본문
        return error(400, str(failure))
    if isinstance(failure, hermes_host.KanbanError):
        return error(409, str(failure))
    if isinstance(failure, log.LogCorrupt):
        return error(500, str(failure))
    # 그 밖은 Haven 쪽의 오류다. 틀린 요청(400)으로 바꾸지 않는다.
    logger.exception("Haven REST 처리 중 오류", exc_info=failure)
    return error(500, f"Haven 내부 오류: {type(failure).__name__}")


class HavenRoute(APIRoute):
    """모든 경로의 실패를 한 곳에서 `{ "error" }` 로 바꾼다. 요청 검증은 처리 함수보다 먼저 일어나므로 경로에서 잡는다."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def handler(request: Request):
            try:
                return await handle(request)
            except Exception as failure:
                return refusal(failure)

        return handler


def new_router() -> APIRouter:
    return APIRouter(route_class=HavenRoute)


class _Object(dict):
    def __missing__(self, key: str):
        raise BadRequest(f"본문에 빠진 항목: {key}")


def as_object(body: object) -> dict:
    """본문 객체. 없는 항목을 읽으면 틀린 요청(400)이다."""
    if not isinstance(body, dict):
        raise BadRequest("본문은 JSON 객체여야 한다")
    return _Object(body)
