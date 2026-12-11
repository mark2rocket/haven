"""Aside·ego 브라우저를 그 CLI 의 REPL 로 읽는다. 보내는 것은 여기 적힌 고정 스크립트뿐이고 브라우저 에이전트를 부르지 않는다.

- 실행 파일은 연동 설정(`connectors.json` 의 `command`)이 정한다. 설정이 없으면 PATH 에서 찾는다.
- 새 탭을 열어 가드를 걸고 읽은 뒤 닫는다. 사용자가 열어 둔 탭은 건드리지 않는다.
- 로그인 세션이 실린 브라우저다. 프로젝트에서 이름으로 골랐을 때만 여기까지 온다(부록 K).
이전 빌드의 `browser/repl.py` 를 옮긴 것이다. 실제 Aside·ego 에 붙여 본 적은 이 노드에서 없다(가짜 CLI 로만 시험).
"""
from __future__ import annotations

import json
import shutil
import subprocess
from uuid import uuid4

from .. import hermes_host
from .core import FETCH_REQUESTS, PAGE_DATA, READ_RESOURCES, BrowserError, Gate, Page, PageError, page_guards

_SENTINEL = "HAVEN_RESEARCH_CAPTURE "


# Aside 의 REPL 은 로그인 세션이 실린 fetch 는 주지만 CDP 이벤트 흐름은 주지 않는다.
# 그래서 이동을 따라가지 않는 GET 한 번으로 읽고, 스크립트가 돌지 않는 마크업(template)에서 글과 링크만 옮긴다.
_ASIDE_READER = r"""
async (address) => {
    const response = await fetch(address, {method: "GET", redirect: "error"})
    if (response.redirected || !response.ok || new URL(response.url).origin !== new URL(address).origin)
        throw new Error("Aside research response refused")
    if (!response.headers.get("content-type")?.includes("text/html"))
        throw new Error("Aside research requires an HTML document")
    const html = (await response.text()).slice(0, 500000)
    const extract = (markup, source) => {
        const template = document.createElement("template")
        template.innerHTML = markup
        const title = template.content.querySelector("title")?.textContent ?? ""
        const kept = new Set(["A", "ARTICLE", "B", "BLOCKQUOTE", "BR", "CAPTION", "DD", "DIV", "DL", "DT",
            "EM", "FIGCAPTION", "FOOTER", "H1", "H2", "H3", "H4", "HEADER", "LI", "MAIN", "NAV", "OL", "P",
            "SECTION", "SMALL", "SPAN", "STRONG", "TABLE", "TBODY", "TD", "TH", "THEAD", "TR", "UL"])
        const removed = new Set(["HEAD", "TITLE", "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "FRAME", "IFRAME",
            "OBJECT", "EMBED", "FORM", "SVG", "MATH"])
        const links = []
        const copy = (node, parent) => {
            if (node.nodeType === Node.TEXT_NODE) {
                parent.append(document.createTextNode(node.textContent))
                return
            }
            if (node.nodeType !== Node.ELEMENT_NODE || removed.has(node.tagName) ||
                node.matches("[hidden], [aria-hidden=true]") ||
                /(?:display\s*:\s*none|visibility\s*:\s*hidden)/i.test(node.getAttribute("style") ?? "")) return
            const container = kept.has(node.tagName) ? document.createElement(node.tagName) : parent
            if (node.tagName === "A" && node.hasAttribute("href") && links.length < 200) {
                try {
                    const target = new URL(node.getAttribute("href"), source)
                    if (["http:", "https:"].includes(target.protocol)) links.push(target.href)
                } catch (error) {
                    if (!(error instanceof TypeError)) throw error
                }
            }
            for (const child of node.childNodes) copy(child, container)
            if (container !== parent) parent.append(container)
        }
        // template 의 내용은 실행되지 않는다. 글과 정해 둔 배치 태그만 실제 페이지로 옮긴다.
        document.body.replaceChildren()
        for (const node of template.content.childNodes) copy(node, document.body)
        document.title = title.slice(0, 300)
        return {url: source, title: document.title, text: document.body.innerText.slice(0, 16000), links, html: null}
    }
    const result = await cdp("Runtime.evaluate", {
        expression: "(" + extract.toString() + ")(" + JSON.stringify(html) + "," + JSON.stringify(response.url) + ")",
        returnByValue: true,
    })
    return result.result.value
}
"""


def _ego_reader() -> str:
    return f"""
async (address) => {{
    await cdp("Page.enable", {{}})
    await cdp("Page.setLifecycleEventsEnabled", {{enabled: true}})
    const frame = (await cdp("Page.getFrameTree", {{}})).frameTree.frame.id
    const origin = new URL(address).origin
    await cdp("Fetch.enable", {json.dumps(FETCH_REQUESTS)})
    let navigation, failure
    const loaded = new Set()
    void cdp("Page.navigate", {{url: address}})
        .then(reply => {{ navigation = reply }}, error => {{ failure = error }})
    const deadline = Date.now() + 20000
    while (Date.now() < deadline) {{
        for (const event of await tab.events()) {{
            const params = event.params
            if (event.method === "Page.lifecycleEvent" && params.name === "load") loaded.add(params.loaderId)
            if (event.method !== "Fetch.requestPaused") continue
            const target = new URL(params.request.url)
            const sameOrigin = target.origin === origin && !target.username && !target.password
            const passive = ["Document", ...{json.dumps(READ_RESOURCES)}].includes(params.resourceType)
            const requestId = params.requestId
            if (params.frameId === frame && params.request.method === "GET" && passive && sameOrigin)
                await cdp("Fetch.continueRequest", {{requestId}})
            else
                await cdp("Fetch.failRequest", {{requestId, errorReason: "BlockedByClient"}})
        }}
        if (failure) throw failure
        if (navigation?.errorText || navigation?.isDownload) throw new Error("Research navigation refused")
        if (loaded.has(navigation?.loaderId)) {{
            const read = await cdp("Runtime.evaluate", {{expression: {json.dumps(PAGE_DATA)}, returnByValue: true}})
            return read.result.value
        }}
        await new Promise(resolve => setTimeout(resolve, 20))
    }}
    throw new Error("Research page did not finish loading")
}}
"""


def _capture_script(url: str, screenshot: bool, read: str) -> str:
    return f"""
    for (const [method, params] of {json.dumps(page_guards())}) await cdp(method, params)
    const data = await ({read})({json.dumps(url)})
    if ({json.dumps(screenshot)}) data.png = (await cdp("Page.captureScreenshot", {{format: "png"}})).data
    output = data
"""


_ASIDE_SETUP = """
const tab = await openTab("about:blank")
const cdp = async (method, params) => {
    const reply = await tab._sendToTarget(method, params)
    if (reply?.error) throw new Error("CDP request refused")
    return reply?.id === undefined ? reply : reply.result
}
const navigate = (url) => tab.goto(url, {waitUntil: "load", timeout: 20000})
const close = () => closeTab(tab)
"""


def _ego_setup() -> str:
    return f"""
const task = await createTaskSpace("Haven {uuid4().hex[:10]}")
let tab
const cdp = async (method, params) => {{
    tab ??= await task.newPage()
    return tab.cdp(method, params)
}}
const navigate = (url) => tab.goto(url, {{waitUntil: "load", timeout: 20000}})
const close = () => task.close()
"""


COMMANDS = {"aside_browser": "aside", "ego_browser": "ego-browser"}  # 연동 → CLI 이름


def locate(connector_id: str, configured: list[str] | None) -> list[str] | None:
    """그 연동의 CLI 실행 인자. 설정한 것이 먼저고, 없으면 PATH 에서 찾는다. 실행하지 않는다."""
    if configured:
        return list(configured) if shutil.which(configured[0]) else None
    found = shutil.which(COMMANDS[connector_id])
    return [found] if found else None


def _run(args: list[str], stdin: str, timeout: int) -> object:
    try:
        result = subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=timeout, check=False,
                                env=hermes_host.browser_child_env())
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BrowserError("브라우저 CLI 를 실행하지 못했다") from error
    for line in reversed(result.stdout.splitlines()) if result.returncode == 0 else ():
        if line.startswith(_SENTINEL):
            try:
                return json.loads(line[len(_SENTINEL):])
            except json.JSONDecodeError:
                break
    if "research" in (result.stderr or "").lower():  # 고정 스크립트가 그 페이지를 거절했다(이동, HTML 아님, 시간 초과)
        raise PageError("페이지를 읽지 못했다(다른 출처로 가는 이동, HTML 이 아닌 응답, 또는 시간 초과)")
    raise BrowserError("브라우저가 완료 응답을 돌려주지 않았다. 브라우저가 떠 있는지와 로그인 상태를 확인한다")


def _source(setup: str, operation: str) -> str:
    """새 탭에서 고정 스크립트를 돌리고, 탭을 닫은 뒤에만 결과 한 줄을 낸다."""
    return f"""
{setup}
let output
try {{
{operation}
}} finally {{
    await close()
}}
console.log({_SENTINEL!r} + JSON.stringify(output))
"""


def ping(connector_id: str, command: list[str], *, timeout: int = 40) -> None:
    """연결 시험: 그 브라우저에 빈 탭을 열었다 닫는다. 응답이 없으면 BrowserError."""
    if connector_id == "aside_browser":
        _run([*command, "repl", _source(_ASIDE_SETUP, "output = {ok: true}")], "", timeout)
    else:
        _run([*command, "nodejs"], _source(_ego_setup(), "await cdp('Page.enable', {})\noutput = {ok: true}"), timeout)


class AsideBrowser:
    def __init__(self, command: list[str], gate: Gate, *, timeout: int = 40) -> None:
        self.command, self.gate, self.timeout = command, gate, timeout

    def open(self, url: str, *, screenshot: bool = False) -> Page:
        self.gate(url)
        source = _source(_ASIDE_SETUP, _capture_script(url, screenshot, _ASIDE_READER))
        return Page.capture(_run([*self.command, "repl", source], "", self.timeout), self.gate)


class EgoBrowser:
    def __init__(self, command: list[str], gate: Gate, *, timeout: int = 40) -> None:
        self.command, self.gate, self.timeout = command, gate, timeout

    def open(self, url: str, *, screenshot: bool = False) -> Page:
        self.gate(url)
        source = _source(_ego_setup(), _capture_script(url, screenshot, _ego_reader()))
        return Page.capture(_run([*self.command, "nodejs"], source, self.timeout), self.gate)
