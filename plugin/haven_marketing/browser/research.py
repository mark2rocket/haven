"""리서치 도구 `open` 의 본체(부록 K): 권한 확인 → 브라우저 선택 → URL 관문 → 읽기 → 증거 저장.

에이전트 도구(`haven_research_open`)와 플레이북의 `call` 단계가 같은 함수를 쓴다. 권한은 부를 때마다 권한표에서 읽는다.
거부(권한 없음, 막힌 URL)는 그 프로젝트의 로그에 `tool.denied` 줄로 남는다.
"""
from __future__ import annotations

from contextlib import contextmanager
from functools import cache
from html import unescape
import re
from typing import Callable, Iterator
from uuid import uuid4

from .. import connectors, hermes_host
from ..connectors import access, registry
from ..evidence import store as evidence
from ..state import log, projects
from ..state.workspace import Ctx, StateError, Workspace
from . import cdp, repl, urls
from .core import Browser, BrowserError, Gate, Page, PageError

TOOL = "haven_research_open"
BUILTIN = "builtin_chromium"
SYSTEM = Ctx(actor="system")


class Refused(StateError):
    """이 호출은 거부됐고 로그에 남았다. reason: no_access | not_yet | 관문의 사유(blocked_domain, internal, …)."""

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


class ConnectorDown(StateError):
    """쓸 수 있는 브라우저가 없다(고른 연동도, 내장 브라우저도 안 된다). 사용자가 연동 화면에서 다시 연결해야 한다."""


def chosen(project: str) -> tuple[str, str | None]:
    """그 프로젝트에서 쓸 브라우저 연동과, 고른 것 대신 내장 브라우저를 쓰게 된 까닭(없으면 None)."""
    wanted = registry.check_browser_choice((projects.load(project).get("settings") or {}).get("research_browser", registry.AUTO))
    if wanted in (registry.AUTO, BUILTIN):
        return BUILTIN, None
    status = registry.get(wanted)["status"]
    return (wanted, None) if status == "connected" else (BUILTIN, f"{wanted}: {status}")


def gate_for(connector_id: str, lookup: Callable[[str], list[str]] | None = None) -> Gate:
    """그 연동의 URL 관문. 이름 풀이의 답은 이 관문 안에서 다시 쓴다(하위 요청마다 DNS 를 묻지 않는다).
    CLI 로 읽는 연동(Aside·ego)은 브라우저가 붙은 주소를 볼 수 없으므로 풀리지 않는 이름도 막는다."""
    domains = registry.domains(connector_id)
    block = [*domains["block"], *domains["default_block"]]
    must_resolve = connector_id == BUILTIN or not registry.get(connector_id)["endpoint"]
    lookup = lookup or cache(urls.resolve)
    return lambda url: urls.check(url, allow=domains["allow"], block=block, carries_secret=hermes_host.url_carries_secret,
                                  lookup=lookup, must_resolve=must_resolve)


@contextmanager
def browser_for(connector_id: str, gate: Gate, lookup: Callable[[str], list[str]]) -> Iterator[Browser]:
    """그 연동의 어댑터. 내장 브라우저는 쓰고 나면 닫는다."""
    if connector_id == BUILTIN:
        builtin = cdp.BuiltinBrowser(f"haven-research:{uuid4().hex}", gate, lookup=lookup)
        try:
            yield builtin
        finally:
            builtin.close()
        return
    record = registry.get(connector_id)
    if record["endpoint"]:
        yield cdp.CdpBrowser(record["endpoint"], gate)
        return
    command = repl.locate(connector_id, record["command"])
    if command is None:
        raise BrowserError(f"{record['title']} 의 CLI({repl.COMMANDS[connector_id]})를 찾을 수 없다")
    yield (repl.AsideBrowser if connector_id == "aside_browser" else repl.EgoBrowser)(command, gate)


def _deny(project: str, ctx: Ctx, session_id: str | None, reason: str, connector_id: str, url: object, message: str) -> Refused:
    with Workspace(project).write(ctx) as tx:
        tx.emit("tool.denied", {"kind": "tool", "id": TOOL}, result="refused",
                detail={"session_id": session_id, "reason": reason, "connector_id": connector_id,
                        "url": url if isinstance(url, str) else None})
    return Refused(message, reason)


def require_solo_read(project: str, ctx: Ctx, agent: str) -> None:
    """카드를 만들기 전에 실제 사용할 브라우저 권한을 확인한다. 읽을 때에도 다시 확인한다."""
    connector_id, _ = chosen(project)
    try:
        access.require_read(agent, connector_id)
    except access.AccessDenied as denied:
        message = f"1인 모드에서는 CMO 에이전트에게 웹 읽기 권한이 필요하다. {denied}"
        raise _deny(project, ctx, None, denied.reason, connector_id, None, message) from denied


def _mark(connector_id: str, status: str, error: str | None = None) -> None:
    """연동을 쓰다가 알게 된 상태를 적는다. 연결 여부가 바뀌면 감사 줄을 남긴다."""
    before = registry.get(connector_id)["status"]
    registry.update(connector_id, status=status, last_error=error, last_checked_at=log.now(),
                    **({"last_used_at": log.now()} if status == "connected" else {}))
    if (before == "connected") != (status == "connected"):
        connectors.record(SYSTEM, "connector.connected" if status == "connected" else "connector.disconnected",
                          {"kind": "connector", "id": connector_id}, {"status": status, "via": "use", "error": error})


def _read(connector_id: str, url: str, screenshot: bool) -> Page:
    """그 연동으로 한 번 읽는다. 읽으면서 알게 된 연동의 상태를 적는다. 연동 오류는 BrowserError 다."""
    lookup = cache(urls.resolve)
    gate = gate_for(connector_id, lookup)
    gate(url)
    try:
        with browser_for(connector_id, gate, lookup) as browser:
            page = browser.open(url, screenshot=screenshot)
    except PageError:
        _mark(connector_id, "connected")  # 그 페이지만 못 읽었다. 브라우저는 멀쩡하다
        raise
    except hermes_host.ChromiumUnavailable as missing:
        _mark(connector_id, "needs_setup", str(missing))
        raise BrowserError(str(missing)) from missing
    except BrowserError as down:
        _mark(connector_id, "error", str(down))
        raise
    _mark(connector_id, "connected")
    return page


def _secret_link(link: str) -> bool:
    """페이지에 걸린 링크에 비밀 값이 실렸는가. 판정하지 못한 링크(읽을 수 없는 주소, 판정 오류)는 실린 것으로 본다:
    링크 하나 때문에 읽기가 실패하지 않고, 판정하지 못한 주소가 증거에 남지도 않는다."""
    try:
        return urls.has_secret(link, hermes_host.url_carries_secret)
    except Exception:
        return True


# 보이지 않는 상대 링크나 200개 이후의 링크도 원문에는 남을 수 있다.
_QUERY_URL = re.compile(r"""[^\s<>"']+""")


def _safe_text(value: str) -> str:
    if "?" not in value:
        return value
    return _QUERY_URL.sub(lambda m: log.MASK if "?" in m[0] and _secret_link(unescape(m[0])) else m[0], value)


def open_page(project: str, url: object, ctx: Ctx, *, agent: str | None, session_id: str | None = None,
              session_started: str | None = None, in_session: bool = False, screenshot: bool = False) -> dict:
    """URL 하나를 읽어 증거로 저장하고, 신뢰할 수 없는 데이터로 표시한 내용을 돌려준다.

    agent 는 로스터의 에이전트 ID(권한표의 행)다. in_session 은 에이전트 세션의 호출인가(플레이북의 call 단계는 아니다):
    세션의 호출이면 session_started 뒤에 받은 권한은 통하지 않고, 시작을 모르면 바뀐 적 있는 권한은 통하지 않는다.
    거부는 Refused(로그에 남는다), 쓸 브라우저가 없으면 ConnectorDown, 그 페이지만 못 읽었으면 L0 증거와 `error` 를 돌려준다."""
    connector_id, fallback = chosen(project)
    for attempt in (connector_id, BUILTIN):
        # 권한은 실제로 쓰는 연동마다 본다: 대신 쓰는 내장 브라우저의 권한도 있어야 한다.
        try:
            access.require_read(agent, attempt, session_started=session_started, in_session=in_session)
        except access.AccessDenied as denied:
            raise _deny(project, ctx, session_id, denied.reason, attempt, url, str(denied)) from denied
        entry = registry.entry(attempt)
        try:
            page = _read(attempt, url, screenshot)
        except urls.UrlBlocked as blocked:
            raise _deny(project, ctx, session_id, blocked.reason, attempt, url, f"이 URL 은 열 수 없다: {blocked}") from blocked
        except PageError as unreadable:
            failed = evidence.save_failure(project, ctx, url=url, via=entry.via, error=str(unreadable))
            return {"evidence_id": failed["evidence_id"], "level": failed["level"], "url": url, "via": entry.via,
                    "error": f"페이지를 읽지 못했다: {unreadable}"}
        except BrowserError as down:
            if attempt == BUILTIN:  # 내장 브라우저가 안 되면 로그인 세션 브라우저로 넘어가지 않는다
                raise ConnectorDown(f"리서치 브라우저를 쓸 수 없다: {down}. 연동 화면에서 다시 연결한다.") from down
            fallback = f"{attempt}: {down}"
            continue
        # 페이지의 링크 가운데 비밀 값이 실린 것(로그인 세션의 토큰 링크 등)은 증거와 모델 입력에 남기지 않는다.
        links = [link for link in page.links if not _secret_link(link)]
        title, text = _safe_text(page.title), _safe_text(page.text)
        omit = (len(links) != len(page.links) or text != page.text or title != page.title
                or (page.html is not None and _safe_text(page.html) != page.html))
        saved = evidence.save_page(project, ctx, url=url, final_url=page.url, title=title, text=text,
                                   links=links, via=entry.via, sensitive=entry.login_session, html=None if omit else page.html,
                                   png=None if omit else page.png, fallback=fallback)
        return {"evidence_id": saved["evidence_id"], "level": saved["level"], "url": url, "final_url": page.url, "via": entry.via,
                "sensitive": entry.login_session, "fallback": fallback,
                "content": evidence.untrusted(page.url, title=title, text=text, links=links)}
    raise AssertionError("닿지 않는다")  # pragma: no cover
