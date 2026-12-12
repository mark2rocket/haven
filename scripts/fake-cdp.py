#!/usr/bin/env python3
"""가짜 CDP 끝점: 정해 둔 페이지를 돌려주는 로컬 WebSocket 서버. 실제 브라우저 없이 리서치 어댑터를 시험한다.

  python3 scripts/fake-cdp.py --port-file <파일> --pages <pages.json> [--log <기록 .jsonl>]
  python3 scripts/fake-cdp.py --port-file <파일> --html-dir <폴더> --origin <http://호스트> [--log <기록 .jsonl>]

--html-dir 는 폴더의 고정 HTML 파일들을 `<origin>/<파일 이름>` 주소의 페이지로 낸다(회귀 세트의 가짜 페이지, evals/pages).

pages.json 은 `{ "<URL>": { "title", "text", "links"[], "html"?, "final_url"?, "redirect"?, "download"?, "requests"[]? } }` 다.
- `redirect`: 그 URL 로 가는 이동을 낸다(요청을 한 번 더 멈춰 세운다).
- `final_url`: 캡처한 순간의 주소를 다르게 돌려준다(이동한 뒤의 주소 검사용).
- `requests`: 문서 뒤에 페이지가 내는 하위 요청 `[{ "url", "method"?, "type"? }]`.
목록에 없는 URL 은 열리지 않는다(net::ERR_NAME_NOT_RESOLVED).

받은 CDP 호출과, 멈춰 세운 요청마다 클라이언트가 보낸 결정(continue/fail)을 기록한다.
테스트는 이 파일을 모듈로 읽어 `FakeCdp` 를 같은 프로세스에서 띄운다.
"""
from __future__ import annotations

import argparse
import base64
import json
import threading
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"haven-fake-cdp").decode("ascii")
FRAME = "frame-1"
SESSION = "session-1"
PUBLIC_IP = "93.184.215.14"  # 응답이 왔다고 알리는 기본 주소(공개 대역)


class _Page(HTMLParser):
    """고정 HTML 에서 제목, 보이는 글, 링크를 뽑는다(브라우저의 고정 추출 식이 내는 것의 대역)."""

    _BLOCKS = {"p", "h1", "h2", "h3", "li", "div", "tr", "br", "title"}

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url, self.title, self.links, self._chunks, self._inside = url, "", [], [""], []

    def handle_starttag(self, tag, attrs):
        self._inside.append(tag)
        if tag == "a" and dict(attrs).get("href"):
            self.links.append(urljoin(self.url, dict(attrs)["href"]))
        if tag in self._BLOCKS:
            self._chunks.append("")

    def handle_endtag(self, tag):
        while self._inside and self._inside.pop() != tag:
            pass
        if tag in self._BLOCKS:
            self._chunks.append("")

    def handle_data(self, data):
        if "title" in self._inside:
            self.title += data.strip()
        elif not {"script", "style", "head"} & set(self._inside):
            self._chunks[-1] += data

    def text(self) -> str:
        return "\n".join(" ".join(chunk.split()) for chunk in self._chunks if chunk.strip())


def pages_from_html(folder: str | Path, origin: str) -> dict[str, dict]:
    """폴더의 *.html 을 `<origin>/<파일 이름>` 주소의 페이지 목록으로."""
    pages = {}
    for path in sorted(Path(folder).glob("*.html")):
        url = f"{origin.rstrip('/')}/{path.name}"
        source = path.read_text(encoding="utf-8")
        parsed = _Page(url)
        parsed.feed(source)
        pages[url] = {"title": parsed.title, "text": parsed.text(), "links": parsed.links, "html": source}
    return pages


class FakeCdp:
    """`with FakeCdp(pages) as fake:` 로 띄운다. `fake.endpoint` 가 CDP 끝점이다."""

    def __init__(self, pages: dict[str, dict], log_path: str | None = None) -> None:
        self.pages = pages
        self.calls: list[tuple[str, dict]] = []  # (메서드, 인자)
        self.decisions: list[tuple[str, str]] = []  # (멈춰 세운 요청의 URL, "continue" | "fail")
        self._log_path = log_path
        self._lock = threading.Lock()
        self._server = serve(self._serve, "127.0.0.1", 0)
        self.port = self._server.socket.getsockname()[1]
        self.endpoint = f"ws://127.0.0.1:{self.port}/devtools/browser/fake"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> FakeCdp:
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._server.shutdown()
        self._thread.join(timeout=5)

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls]

    def _record(self, kind: str, entry: dict) -> None:
        with self._lock:
            if kind == "call":
                self.calls.append((entry["method"], entry["params"]))
            else:
                self.decisions.append((entry["url"], entry["decision"]))
            if self._log_path:
                with open(self._log_path, "a", encoding="utf-8") as log:
                    log.write(json.dumps({"kind": kind, **entry}, ensure_ascii=False) + "\n")

    def _serve(self, socket) -> None:
        state = {"request": 0, "url": None}

        def reply(message: dict, result: dict) -> None:
            socket.send(json.dumps({"id": message["id"], "result": result}))

        def pause(url: str, method: str = "GET", kind: str = "Document", frame: str = FRAME) -> bool:
            """요청 하나를 멈춰 세우고 클라이언트의 결정을 기다린다. 보내라고 하면 True."""
            state["request"] += 1
            request_id = f"request-{state['request']}"
            socket.send(json.dumps({"method": "Fetch.requestPaused", "sessionId": SESSION, "params": {
                "requestId": request_id, "frameId": frame, "resourceType": kind, "request": {"url": url, "method": method}}}))
            while True:
                answer = json.loads(socket.recv())
                self._record("call", {"method": answer["method"], "params": answer.get("params", {})})
                if answer["method"] in ("Fetch.continueRequest", "Fetch.failRequest") and answer["params"]["requestId"] == request_id:
                    decision = "continue" if answer["method"] == "Fetch.continueRequest" else "fail"
                    self._record("decision", {"url": url, "decision": decision})
                    reply(answer, {})
                    return decision == "continue"
                reply(answer, {})

        def received(url: str, spec: dict, kind: str = "Document") -> None:
            """보낸 요청의 응답 알림. 붙은 주소는 `remote_ip`(기본은 공개 주소, None 이면 알리지 않는다)."""
            address = spec.get("remote_ip", PUBLIC_IP)
            socket.send(json.dumps({"method": "Network.responseReceived", "sessionId": SESSION, "params": {
                "frameId": spec.get("frame", FRAME), "type": kind,
                "response": {"url": url, **({"remoteIPAddress": address} if address else {})}}}))

        def navigate(message: dict) -> None:
            url = message["params"]["url"]
            page = self.pages.get(url)
            hops = [url]
            while page is not None and page.get("redirect"):
                hops.append(page["redirect"])
                page = self.pages.get(page["redirect"])
            if not all(pause(hop) for hop in hops):
                return reply(message, {"frameId": FRAME, "loaderId": "loader-blocked", "errorText": "net::ERR_BLOCKED_BY_CLIENT"})
            if page is None:
                return reply(message, {"frameId": FRAME, "loaderId": "loader-missing", "errorText": "net::ERR_NAME_NOT_RESOLVED"})
            if page.get("download"):
                return reply(message, {"frameId": FRAME, "isDownload": True})
            state["url"] = hops[-1]
            reply(message, {"frameId": FRAME, "loaderId": "loader-1"})
            for hop, target in zip(hops, hops[1:]):  # 이동 응답은 다음 요청의 알림에 실려 온다
                address = self.pages[hop].get("remote_ip", PUBLIC_IP)
                socket.send(json.dumps({"method": "Network.requestWillBeSent", "sessionId": SESSION, "params": {
                    "frameId": FRAME, "type": "Document", "request": {"url": target},
                    "redirectResponse": {"url": hop, **({"remoteIPAddress": address} if address else {})}}}))
            received(hops[-1], page)
            for extra in page.get("requests", []):
                if pause(extra["url"], extra.get("method", "GET"), extra.get("type", "Image"), extra.get("frame", FRAME)):
                    received(extra["url"], extra, extra.get("type", "Image"))
            socket.send(json.dumps({"method": "Page.lifecycleEvent", "sessionId": SESSION,
                                    "params": {"frameId": FRAME, "loaderId": "loader-1", "name": "load"}}))

        try:
            while True:
                message = json.loads(socket.recv())
                method, params = message["method"], message.get("params", {})
                self._record("call", {"method": method, "params": params})
                if method == "Target.createTarget":
                    reply(message, {"targetId": "target-1"})
                elif method == "Target.attachToTarget":
                    reply(message, {"sessionId": SESSION})
                elif method == "Page.getFrameTree":
                    reply(message, {"frameTree": {"frame": {"id": FRAME}}})
                elif method == "Page.navigate":
                    navigate(message)
                elif method == "Runtime.evaluate":
                    page = self.pages.get(state["url"]) or {}
                    reply(message, {"result": {"type": "object", "value": {
                        "url": page.get("final_url", state["url"]), "title": page.get("title", ""), "text": page.get("text", ""),
                        "links": page.get("links", []), "html": page.get("html", f"<html><body>{page.get('text', '')}</body></html>")}}})
                elif method == "Page.captureScreenshot":
                    reply(message, {"data": PNG})
                elif method == "Target.closeTarget":
                    reply(message, {"success": True})
                else:
                    reply(message, {})
        except ConnectionClosed:
            return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port-file", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pages")
    source.add_argument("--html-dir")
    parser.add_argument("--origin", help="--html-dir 의 페이지들이 놓일 주소 (예: http://research.haven-evals.example)")
    parser.add_argument("--log", default=None)
    options = parser.parse_args()
    if options.html_dir and not options.origin:
        parser.error("--html-dir 에는 --origin 이 있어야 한다")
    pages = (pages_from_html(options.html_dir, options.origin) if options.html_dir
             else json.loads(Path(options.pages).read_text(encoding="utf-8")))
    with FakeCdp(pages, options.log) as fake:
        Path(options.port_file).write_text(str(fake.port), encoding="utf-8")
        threading.Event().wait()


if __name__ == "__main__":
    main()
