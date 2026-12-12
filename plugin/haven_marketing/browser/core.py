"""읽기 전용 리서치 브라우저의 공통 부분(부록 K): 고정된 추출 식, 페이지 가드, 변경 불가 페이지.

에이전트는 URL 하나만 준다. 클릭·입력·스크립트 실행·다운로드는 어느 어댑터에도 없다.
이전 빌드의 `haven_marketing/browser/core.py` 를 옮긴 것이다.
"""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Callable, Protocol

from .urls import UrlBlocked

TIMEOUT = 20
MAX_TEXT = 16000
MAX_LINKS = 200
MAX_HTML = 500000
# 캡처는 이 식 하나로만 한다. 호출자는 자바스크립트를 주지 못한다.
PAGE_DATA = f"""(() => ({{
    url: location.href,
    title: document.title.slice(0, 300),
    text: (document.body?.innerText ?? "").slice(0, {MAX_TEXT}),
    links: Array.from(document.links).filter(a => a.getClientRects().length &&
        getComputedStyle(a).visibility === "visible").slice(0, {MAX_LINKS}).map(a => a.href),
    html: document.documentElement.outerHTML.slice(0, {MAX_HTML})
}}))()"""
# 본문 문서와, 같은 출처의 보이기만 하는 자원만 받는다.
READ_RESOURCES = ("Stylesheet", "Image", "Font")
FETCH_REQUESTS = {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]}

Gate = Callable[[str], object]  # URL 을 받아, 열면 안 되면 UrlBlocked 를 던진다(browser/urls.py)


class BrowserError(Exception):
    """연동 오류: 브라우저에 붙지 못했거나 브라우저가 응답하지 않는다(다시 해 볼 만하다)."""


class PageError(Exception):
    """그 페이지를 읽지 못했다(없는 페이지, 막힌 이동, 다운로드, HTML 이 아닌 응답). 브라우저는 멀쩡하다."""


def page_guards() -> tuple[tuple[str, dict], ...]:
    """새 탭에 거는 가드: 페이지 스크립트 실행 끔, 다운로드 거부, 서비스 워커 우회."""
    return (
        ("Network.enable", {}),
        ("Network.setBypassServiceWorker", {"bypass": True}),
        ("Emulation.setScriptExecutionDisabled", {"value": True}),
        ("Page.setDownloadBehavior", {"behavior": "deny"}),
    )


@dataclass(frozen=True)
class Page:
    """읽은 페이지. 만든 뒤에는 바뀌지 않는다. 글·제목·링크는 페이지가 정한 것이라 신뢰할 수 없는 데이터다."""

    url: str  # 캡처한 순간의 주소
    title: str
    text: str
    links: tuple[str, ...]
    html: str | None = None
    png: bytes | None = None

    @classmethod
    def capture(cls, data: object, gate: Gate) -> Page:
        """브라우저가 돌려준 값을 페이지로 만든다. 캡처한 주소를 관문으로 다시 본다(이동한 뒤의 주소)."""
        if not isinstance(data, dict):
            raise BrowserError("브라우저가 페이지 정보를 돌려주지 않았다")
        try:
            url, title, text, links = data["url"], data["title"], data["text"], data["links"]
            if not (isinstance(url, str) and isinstance(title, str) and isinstance(text, str) and isinstance(links, list)
                    and all(isinstance(link, str) for link in links)):
                raise TypeError("모양이 다르다")
            html = data.get("html")
            png = base64.b64decode(data["png"], validate=True) if data.get("png") else None
        except (KeyError, TypeError, binascii.Error) as error:
            raise BrowserError("브라우저가 페이지 읽기에 필요한 값을 돌려주지 않았다") from error
        try:
            gate(url)
        except UrlBlocked as blocked:
            raise PageError(f"페이지가 열 수 없는 주소로 옮겨 갔다: {blocked}") from blocked
        return cls(url, title[:300], text[:MAX_TEXT], tuple(links[:MAX_LINKS]),
                   html[:MAX_HTML] if isinstance(html, str) else None, png)


class Browser(Protocol):
    def open(self, url: str, *, screenshot: bool = False) -> Page: ...
