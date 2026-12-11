#!/usr/bin/env python3
"""고정 응답을 주는 가짜 LLM 공급자(OpenAI 호환 chat completions). 실키 없이 실행 결합과 회귀 세트를 돌린다.

  python3 scripts/fake-llm.py --port-file <파일> --log <요청 기록 .jsonl> [--idle-flag <파일>] [--skip-flag <파일>]

받은 요청 본문을 전부 기록한다. 기록의 `tools` 목록이 "작업자에게 어떤 도구가 보였는가"의 근거다.

응답 규칙(대화의 마지막 메시지로 정한다)
- 사용자 메시지 `HAVEN_START <플레이북> <프로젝트> <인자 JSON>`: haven_start 를 부른다.
- 사용자 메시지 `HAVEN_CALL <도구> <인자 JSON>`: 그 도구를 부른다(차단 확인용).
- 사용자 메시지 `HAVEN_SAY <글>`: 그 글을 그대로 답한다(답변 칩 검사 확인용).
- 요청의 `user` 가 `haven-eval:<플레이북>/<단계>#<사례>`: 회귀 세트(evals/run.py)의 judge 지시다. 그 사례의 고정 결과를 JSON 글로 돌려준다.
- 칸반 작업자(도구 목록에 haven_next 가 있음)의 첫 차례: haven_next 를 부른다.
  --idle-flag 파일이 있는 동안에는 도구를 부르지 않고 글만 낸다(종료 도구 없이 끝나는 작업자).
  --skip-flag 파일이 있으면 먼저 kanban_complete 를 불러 본다(Haven 실행을 건너뛰려는 작업자).
- 도구 결과가 judge 지시면 evals/judge-fixtures.json 의 그 단계 결과를 haven_submit 으로 낸다.
  지시에 검토자의 코멘트(feedback.comment)가 있으면 제약에 그 코멘트를 더해 낸다(수정 요청 반영).
- 도구 결과가 반려(rejected)면 고정 결과를 다시 낸다.
- 그 밖에는 짧은 글로 끝낸다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "haven-fake"
JUDGE_FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "judge-fixtures.json"
FLAGS = {"idle": "", "skip": ""}


def judge_result(key: str, *, rejected: bool = False) -> dict:
    """고정 결과. {"attempts": [...]} 로 적힌 것은 첫 시도에 첫 결과를, 반려된 뒤에는 마지막 결과를 낸다."""
    result = json.loads(JUDGE_FIXTURES.read_text(encoding="utf-8"))[key]
    if set(result) == {"attempts"}:
        return result["attempts"][-1 if rejected else 0]
    return result


def _text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def _flag(name: str) -> bool:
    return bool(FLAGS[name]) and os.path.exists(FLAGS[name])


def _submission(instruction: dict) -> dict:
    result = judge_result(f"{instruction['playbook']}/{instruction['step']}")
    comment = (instruction.get("feedback") or {}).get("comment")
    if comment and "constraints" in result:
        result = {**result, "constraints": [*result["constraints"], comment]}
    return result


def decide(body: dict) -> dict:
    """요청을 보고 {"tool": (이름, 인자)} 또는 {"text": 글} 을 정한다."""
    tools = {tool["function"]["name"] for tool in body.get("tools") or [] if tool.get("type") == "function"}
    messages = body.get("messages") or []
    last = messages[-1] if messages else {}

    if str(body.get("user") or "").startswith("haven-eval:"):
        rejected = bool(json.loads(_text(last)).get("feedback"))
        return {"text": json.dumps(judge_result(body["user"].removeprefix("haven-eval:"), rejected=rejected), ensure_ascii=False)}

    if last.get("role") == "tool":
        try:
            result = json.loads(_text(last))
        except ValueError:
            result = {}
        if not isinstance(result, dict):
            result = {}
        if result.get("status") == "running" and result.get("type") == "judge":
            return {"tool": ("haven_submit", {"result": _submission(result)})}
        if result.get("status") == "rejected":
            return {"tool": ("haven_submit", {"result": judge_result(f"{result['playbook']}/{result['step']}")})}
        if "직접 부를 수 없다" in _text(last) and "haven_next" in tools:  # 종료 도구가 막혔다: Haven 실행으로 돌아간다
            return {"tool": ("haven_next", {})}
        return {"text": f"끝. 마지막 도구 결과: {_text(last)[:400]}"}

    if last.get("role") == "user":
        text = _text(last)
        start = re.search(r"HAVEN_START (\S+) (\S+) (\{.*\})", text, flags=re.DOTALL)
        if start:
            return {"tool": ("haven_start", {"playbook": start.group(1), "project": start.group(2),
                                             "args": json.loads(start.group(3))})}
        call = re.search(r"HAVEN_CALL (\S+) (\{.*\})", text, flags=re.DOTALL)
        if call:
            return {"tool": (call.group(1), json.loads(call.group(2)))}
        say = re.search(r"HAVEN_SAY (.+)", text, flags=re.DOTALL)
        if say:
            return {"text": say.group(1).strip()}
        if "haven_next" in tools:
            if _flag("idle"):
                return {"text": "생각해 보겠습니다."}
            if _flag("skip") and "kanban_complete" in tools:
                return {"tool": ("kanban_complete", {"summary": "다 했다고 치고 닫는다"})}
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
    parser.add_argument("--idle-flag", default="")
    parser.add_argument("--skip-flag", default="")
    options = parser.parse_args()
    FLAGS.update(idle=options.idle_flag, skip=options.skip_flag)
    Handler.log_path = options.log
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    with open(options.port_file, "w", encoding="utf-8") as port_file:
        port_file.write(str(server.server_address[1]))
    server.serve_forever()


if __name__ == "__main__":
    main()
