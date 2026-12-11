#!/usr/bin/env python3
"""고정 응답을 주는 가짜 LLM 공급자(OpenAI 호환 chat completions). 실키 없이 실행 결합을 검증한다.

  python3 scripts/fake-llm.py --port-file <파일> --log <요청 기록 .jsonl>

받은 요청 본문을 전부 기록한다. 기록의 `tools` 목록이 "작업자에게 어떤 도구가 보였는가"의 근거다.

응답 규칙(대화의 마지막 메시지로 정한다)
- 사용자 메시지에 `HAVEN_POC_START <플레이북> <프로젝트>` 가 있으면 haven_start 를 부른다.
- 사용자 메시지에 `HAVEN_POC_TERMINAL` 이 있으면 terminal 도구를 부른다(차단 확인용).
- 칸반 작업자(도구 목록에 haven_next 가 있음)의 첫 차례면 haven_next 를 부른다.
- 도구 결과가 judge 지시면 haven_submit 을 부르고, 반려면 다시 낸다.
- 그 밖에는 짧은 글로 끝낸다.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "haven-fake"


def _text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def decide(body: dict) -> dict:
    """요청을 보고 {"tool": (이름, 인자)} 또는 {"text": 글} 을 정한다."""
    tools = {tool["function"]["name"] for tool in body.get("tools") or [] if tool.get("type") == "function"}
    messages = body.get("messages") or []
    last = messages[-1] if messages else {}

    if last.get("role") == "tool":
        try:
            result = json.loads(_text(last))
        except ValueError:
            result = {}
        if not isinstance(result, dict):
            result = {}
        if result.get("status") == "running" and result.get("type") == "judge":
            return {"tool": ("haven_submit", {"result": {"title": "PoC 캠페인 이름"}})}
        if result.get("status") == "rejected":
            return {"tool": ("haven_submit", {"result": {"title": "PoC 캠페인 이름"}})}
        return {"text": f"끝. 마지막 도구 결과: {_text(last)[:400]}"}

    if last.get("role") == "user":
        text = _text(last)
        start = re.search(r"HAVEN_POC_START (\S+) (\S+)", text)
        if start:
            return {"tool": ("haven_start", {"playbook": start.group(1), "project": start.group(2), "args": {}})}
        if "HAVEN_POC_TERMINAL" in text:
            return {"tool": ("terminal", {"command": "echo haven-poc"})}
        if "haven_next" in tools:
            return {"tool": ("haven_next", {})}
    return {"text": "확인."}


def completion(body: dict, decision: dict) -> dict:
    message: dict = {"role": "assistant", "content": decision.get("text")}
    finish = "stop"
    if "tool" in decision:
        name, arguments = decision["tool"]
        message["tool_calls"] = [
            {
                "id": f"call_{time.time_ns()}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
            }
        ]
        finish = "tool_calls"
    return {
        "id": f"chatcmpl-{time.time_ns()}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model") or MODEL,
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def stream_chunks(full: dict) -> list[dict]:
    """한 번에 만든 응답을 스트리밍 조각으로 나눈다."""
    choice = full["choices"][0]
    delta = dict(choice["message"])
    if "tool_calls" in delta:
        delta["tool_calls"] = [{"index": index, **call} for index, call in enumerate(delta["tool_calls"])]
    base = {"id": full["id"], "object": "chat.completion.chunk", "created": full["created"], "model": full["model"]}
    return [
        {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": choice["finish_reason"]}]},
        {**base, "choices": [], "usage": full["usage"]},
    ]


class Handler(BaseHTTPRequestHandler):
    log_path: str = ""

    def log_message(self, *_args) -> None:  # 표준 오류에 접근 로그를 찍지 않는다
        return

    def _send_json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path.rstrip("/").endswith("/models"):
            self._send_json(200, {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "haven"}]})
        else:
            self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send_json(404, {"error": {"message": f"지원하지 않는 경로: {self.path}"}})
            return
        decision = decide(body)
        with open(self.log_path, "a", encoding="utf-8") as log:
            log.write(json.dumps({"path": self.path, "request": body, "decision": decision}, ensure_ascii=False) + "\n")
        full = completion(body, decision)
        if not body.get("stream"):
            self._send_json(200, full)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for chunk in stream_chunks(full):
            self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port-file", required=True)
    parser.add_argument("--log", required=True)
    options = parser.parse_args()
    Handler.log_path = options.log
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    with open(options.port_file, "w", encoding="utf-8") as port_file:
        port_file.write(str(server.server_address[1]))
    server.serve_forever()


if __name__ == "__main__":
    main()
