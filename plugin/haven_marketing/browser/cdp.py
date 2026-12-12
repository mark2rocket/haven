"""CDP 로 새 탭을 열어 읽는다. 끝점은 로컬 WebSocket 주소다(ego 의 CDP 끝점, 또는 Haven이 띄운 내장 Chromium).

탭마다 가드를 걸고, 요청은 하나씩 멈춰 세워 같은 출처의 GET 문서·스타일·그림·글꼴만 보낸다.
다른 출처로 가는 이동과 하위 요청은 여기서 끊긴다.
응답마다 브라우저가 실제로 붙은 주소(`remoteIPAddress`)를 본다: 내부 주소에서 온 응답이 하나라도 있거나 문서가 어디서
왔는지 알 수 없으면 내용을 읽지 않는다(관문의 이름 풀이 뒤에 답이 바뀌는 DNS 재바인딩, 브라우저만의 이름 풀이 규칙).
내장 브라우저는 관문이 확인한 주소에만 붙도록 띄운다(`--host-resolver-rules`): 바뀐 답으로는 요청이 나가지 않는다. 이전 빌드의 `browser/cdp.py` 를 옮긴 것이다.
"""
from __future__ import annotations

import json
from collections import deque
from time import monotonic
from typing import Callable
from urllib.parse import urlsplit

from .. import hermes_host
from .core import FETCH_REQUESTS, PAGE_DATA, READ_RESOURCES, TIMEOUT, BrowserError, Gate, Page, PageError, page_guards
from . import urls
from .urls import UrlBlocked, internal_ip


class _Connection:
    def __init__(self, socket) -> None:
        self.socket = socket
        self.sequence = 0
        self.events: deque[dict] = deque(maxlen=512)
        self.allowed: Callable[[dict], bool] | None = None
        self.internal_responses: list[str] = []  # 내부 주소에서 온 응답의 URL
        self.documents: list[str] = []  # 공개 주소에서 온 문서 응답의 프레임 ID

    def send(self, method: str, params: dict, session_id: str = "") -> int:
        self.sequence += 1
        request = {"id": self.sequence, "method": method, "params": params}
        if session_id:
            request["sessionId"] = session_id
        self.socket.send(json.dumps(request))
        return self.sequence

    def call(self, method: str, params: dict, session_id: str = "") -> dict:
        sequence = self.send(method, params, session_id)
        deadline = monotonic() + TIMEOUT
        while True:
            incoming = self.receive(deadline)
            if incoming.get("id") == sequence:
                if "error" in incoming:
                    raise BrowserError(f"브라우저가 {method} 요청을 거부했다")
                return incoming["result"]
            if incoming.get("method") == "Page.lifecycleEvent":
                self.events.append(incoming)

    def receive(self, deadline: float) -> dict:
        while True:
            message = json.loads(self.socket.recv(timeout=max(0, deadline - monotonic())))
            if message.get("method") in ("Network.responseReceived", "Network.requestWillBeSent"):
                self._note_response(message["params"])
            if message.get("method") != "Fetch.requestPaused":
                return message
            paused = message["params"]
            params = {"requestId": paused["requestId"]}
            # 내부 주소에서 온 응답을 본 뒤에는 그 탭의 요청을 더 보내지 않는다.
            if self.allowed is not None and not self.internal_responses and self.allowed(paused):
                self.send("Fetch.continueRequest", params, message["sessionId"])
            else:
                self.send("Fetch.failRequest", {**params, "errorReason": "BlockedByClient"}, message["sessionId"])

    def _note_response(self, params: dict) -> None:
        """응답(과 이동 응답)이 어느 주소에서 왔는지 적는다."""
        response = params.get("response") or params.get("redirectResponse")
        if not isinstance(response, dict):
            return
        address = response.get("remoteIPAddress")
        if address and internal_ip(address):
            self.internal_responses.append(str(response.get("url")))
        elif address and params.get("type") == "Document" and "redirectResponse" not in params:
            self.documents.append(params.get("frameId"))

    def wait_for_document(self, session_id: str, loader_id: str) -> None:
        deadline = monotonic() + TIMEOUT
        while True:
            event = self.events.popleft() if self.events else self.receive(deadline)
            params = event.get("params", {})
            if (event.get("method") == "Page.lifecycleEvent" and event.get("sessionId") == session_id
                    and params.get("loaderId") == loader_id and params.get("name") == "load"):
                return


def _origin(url: str) -> tuple[str, str | None, int]:
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def _allowed(paused: dict, frame: str, origin: tuple[str, str | None, int], gate: Gate) -> tuple[str, str | None, int] | None:
    """보내도 되는 요청이면 그 뒤로 지킬 출처를, 아니면 None 을 준다. 출처는 그대로이거나, 문서가 같은 호스트의
    http(80)에서 https(443)로 올라간 경우에만 그 https 출처로 바뀐다(사이트가 주소를 https 로 옮겨 주는 흔한 이동)."""
    request = paused["request"]
    if paused["frameId"] != frame or request["method"] != "GET":
        return None
    if paused["resourceType"] not in ("Document", *READ_RESOURCES):
        return None
    try:
        gate(request["url"])
        target = _origin(request["url"])
    except (UrlBlocked, ValueError):
        return None
    upgrade = paused["resourceType"] == "Document" and origin == ("http", target[1], 80) and target == ("https", target[1], 443)
    return target if target == origin or upgrade else None


def check_endpoint(endpoint: object) -> str:
    """CDP 끝점은 이 컴퓨터의 WebSocket 주소여야 한다."""
    parsed = urlsplit(endpoint) if isinstance(endpoint, str) else None
    try:
        local = (parsed is not None and parsed.scheme == "ws" and parsed.hostname in {"127.0.0.1", "::1", "localhost"}
                 and bool(parsed.port) and parsed.username is None and not parsed.query and not parsed.fragment)
    except ValueError:
        local = False
    if not local:
        raise ValueError("CDP 끝점은 이 컴퓨터의 WebSocket 주소(ws://127.0.0.1:포트/…)여야 한다")
    return endpoint  # type: ignore[return-value]


def ping(endpoint: str) -> None:
    """연결 시험: 빈 탭을 열었다 닫는다. 붙지 못하면 BrowserError."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    try:
        with connect(check_endpoint(endpoint), open_timeout=TIMEOUT, close_timeout=2, proxy=None) as socket:
            connection = _Connection(socket)
            target = connection.call("Target.createTarget", {"url": "about:blank"})["targetId"]
            connection.call("Target.closeTarget", {"targetId": target})
    except (TimeoutError, OSError, WebSocketException) as error:
        raise BrowserError("브라우저(CDP)에 붙지 못했다") from error


class CdpBrowser:
    def __init__(self, endpoint: str, gate: Gate) -> None:
        self.endpoint = check_endpoint(endpoint)
        self.gate = gate

    def open(self, url: str, *, screenshot: bool = False) -> Page:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect

        self.gate(url)
        try:
            with connect(self.endpoint, open_timeout=TIMEOUT, close_timeout=2, max_size=10_000_000, proxy=None) as socket:
                connection = _Connection(socket)
                target = connection.call("Target.createTarget", {"url": "about:blank"})["targetId"]
                try:
                    return self._capture(connection, target, url, screenshot)
                finally:
                    connection.call("Target.closeTarget", {"targetId": target})
        except (TimeoutError, OSError, WebSocketException) as error:
            raise BrowserError("브라우저(CDP)에 붙지 못했거나 페이지가 제때 열리지 않았다") from error

    def _capture(self, connection: _Connection, target: str, url: str, screenshot: bool) -> Page:
        session = connection.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        for method, params in page_guards():
            connection.call(method, params, session)
        connection.call("Page.enable", {}, session)
        connection.call("Page.setLifecycleEventsEnabled", {"enabled": True}, session)
        frame = connection.call("Page.getFrameTree", {}, session)["frameTree"]["frame"]["id"]
        origin = [_origin(url)]

        def allowed(paused: dict) -> bool:
            kept = _allowed(paused, frame, origin[0], self.gate)
            origin[0] = kept or origin[0]
            return kept is not None

        connection.allowed = allowed
        connection.call("Fetch.enable", FETCH_REQUESTS, session)
        navigation = connection.call("Page.navigate", {"url": url}, session)
        if navigation.get("errorText") or navigation.get("isDownload") or not navigation.get("loaderId"):
            raise PageError("페이지를 열 수 없다(없는 페이지, 다른 출처로 가는 이동, 또는 다운로드)")
        connection.wait_for_document(session, navigation["loaderId"])
        if connection.internal_responses:
            raise PageError("페이지가 내부 주소에서 왔다(공개 이름이 내부 주소로 이어졌다). 내용을 읽지 않았다")
        if frame not in connection.documents:
            raise PageError("브라우저가 이 문서를 어느 주소에서 받았는지 알려 주지 않았다. 내용을 읽지 않았다")
        result = connection.call("Runtime.evaluate", {"expression": PAGE_DATA, "returnByValue": True}, session)
        data = result["result"].get("value")
        if not isinstance(data, dict):
            raise PageError("페이지에서 보이는 내용을 읽을 수 없다")
        if screenshot:
            data["png"] = connection.call("Page.captureScreenshot", {"format": "png"}, session)["data"]
        return Page.capture(data, self.gate)


def _pin(host: str, lookup: Callable[[str], list[str]]) -> tuple[str, ...]:
    """그 이름을 지금 확인한 공개 주소 하나에 묶는 Chromium 인자. 주소 표기에는 필요 없다."""
    if any(arg.split("=", 1)[0].lstrip("-") in ("host-resolver-rules", "host-rules") for arg in hermes_host.chromium_args()):
        raise UrlBlocked("resolver_conflict", "브라우저 설정이 주소 고정과 충돌한다")
    if urls.literal_address(host) is not None:
        return ()
    addresses = urls.public_addresses(host, lookup)
    if not addresses:
        raise UrlBlocked("unresolved", "고정할 공개 주소를 찾지 못했다")
    address = next((found for found in addresses if ":" not in found), addresses[0])
    return (f"--host-resolver-rules=MAP {host} {f'[{address}]' if ':' in address else address}",)


class BuiltinBrowser:
    """Haven이 띄우는 내장 Chromium. 임시 프로필로 뜨고 로그인 세션이 없다. 쓰고 나면 닫는다."""

    def __init__(self, key: str, gate: Gate, *, lookup: Callable[[str], list[str]] | None = None) -> None:
        self.key = key
        self.gate = gate
        self.lookup = lookup or urls.resolve
        self._browser: CdpBrowser | None = None
        self._args: tuple[str, ...] = ()

    def open(self, url: str, *, screenshot: bool = False) -> Page:
        host = self.gate(url)
        args = _pin(host, self.lookup)
        if self._browser is not None and args != self._args:
            self.close()  # 다른 주소에 고정해 띄운 브라우저는 다시 쓰지 않는다
        if self._browser is None:
            self._browser, self._args = CdpBrowser(hermes_host.launch_chromium(self.key, extra_args=args), self.gate), args
        return self._browser.open(url, screenshot=screenshot)

    def close(self) -> None:
        if self._browser is not None:
            hermes_host.stop_chromium(self.key)
            self._browser = None
