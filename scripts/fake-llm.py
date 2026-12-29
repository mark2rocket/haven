#!/usr/bin/env python3
"""고정 응답을 주는 가짜 LLM 공급자(OpenAI 호환 chat completions). 실키 없이 실행 결합과 회귀 세트를 돌린다.

  python3 scripts/fake-llm.py --port-file <파일> --log <요청 기록 .jsonl> [--idle-flag <파일>] [--skip-flag <파일>] [--hang-flag <파일>] [--key <키>]

받은 요청 본문을 전부 기록한다. 기록의 `tools` 목록이 "작업자에게 어떤 도구가 보였는가"의 근거다.
--key 를 주면 실제 공급자처럼 그 키(Authorization: Bearer <키>)가 없는 요청을 401 로 거부하고, 기록에 `key_ok` 를 남긴다(키 자체는 적지 않는다).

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
  고정 결과에 `open` 이 있으면 먼저 그 주소들을 haven_research_open 으로 하나씩 연다(리서처가 출처를 더 읽는 것).
  결과 안의 `@source:<주소>` 는 지시의 출처나 방금 연 페이지의 증거 ID 로 바꿔 낸다.
  --hang-flag 파일이 있는 동안에는 judge 지시에 답하지 않고 요청을 붙잡아 둔다(응답 없는 모델: 정체 판정 확인용).
  파일에 단계 키를 적으면(줄마다 하나) 그 단계의 judge 지시만 붙잡는다(작업 보드의 열 확인용). 비어 있으면 모두 붙잡는다.
  E2E_PIPELINE_PROJECT 가 있으면 파이프라인의 위임 문장(브리프·리서치)을 받은 CMO가 그 프로젝트에 haven_start 를 부른다.
- 도구 결과가 반려(rejected)면 고정 결과를 다시 낸다.
- CMO 검수 세션(도구 목록에 haven_review_read 가 있음): 첫 차례에 haven_review_read 를 부르고, 받은 자료의 round 번째
  판정을 --review-plan 파일(공백으로 나눈 pass|redo|idle, 없거나 모자라면 pass)에서 골라 haven_review_submit 으로 낸다.
  idle 이면 도구를 부르지 않고 글만 낸다(판정 없이 끝나는 검수 세션). hang 이면 파일의 그 자리가 hang 인 동안 응답을 붙잡았다가
  바뀐 자리의 판정(pass|redo)을 낸다(한도를 넘긴 뒤 늦게 도착하는 판정). 의견 글은 REVIEW_COMMENTS 한 곳에 있다.
  judge 지시의 feedback 에 검수 의견(review_comment)이 있으면 제약에 그 의견을 더해 낸다(다시 요청 반영).
- 그 밖에는 짧은 글로 끝낸다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socketserver
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "haven-fake"
JUDGE_FIXTURES = Path(__file__).resolve().parent.parent / "evals" / "judge-fixtures.json"
FLAGS = {"idle": "", "skip": "", "hang": "", "review": ""}
# 검수 세션이 내는 의견 글(e2e 가 작업자에게 나간 요청 본문에서 이 글을 찾는다).
REVIEW_COMMENTS = {
    "pass": "원문의 대상·기간·예산과 할인 문구 금지를 결과와 대조했고 맞습니다. 그대로 올립니다.",
    "redo": "핵심 메시지가 원문의 '할인 문구 금지'를 지키는지 문장마다 분명히 해 주세요. 원래 요청은 그대로입니다.",
}
SOURCE = "@source:"
HANG_LIMIT_SECONDS = 900


def _fixture(key: str) -> dict:
    return json.loads(JUDGE_FIXTURES.read_text(encoding="utf-8"))[key]


def judge_result(key: str, *, rejected: bool = False) -> dict:
    """고정 결과. {"attempts": [...]} 로 적힌 것은 첫 시도에 첫 결과를, 반려된 뒤에는 마지막 결과를 낸다."""
    result = _fixture(key)
    if set(result) == {"open", "result"}:
        result = result["result"]
    if set(result) == {"attempts"}:
        return result["attempts"][-1 if rejected else 0]
    return result


def judge_opens(key: str) -> list[str]:
    """결과를 내기 전에 작업자가 더 열 주소들."""
    fixture = _fixture(key)
    return list(fixture["open"]) if set(fixture) == {"open", "result"} else []


def bind(value, sources: dict[str, str]):
    """`@source:<주소>` 를 그 주소를 읽어 만든 증거의 ID 로 바꾼다. 읽지 못한 주소는 그대로 둔다(검사가 반려한다)."""
    if isinstance(value, list):
        return [bind(item, sources) for item in value]
    if isinstance(value, dict):
        return {key: bind(item, sources) for key, item in value.items()}
    if isinstance(value, str) and value.startswith(SOURCE):
        return sources.get(value.removeprefix(SOURCE), value)
    return value


def sources_of(instruction: dict) -> dict[str, str]:
    """judge 지시에 실린 출처: 주소 → 증거 ID."""
    listed = (instruction.get("input") or {}).get("sources") or []
    return {source["url"]: source["evidence_id"] for source in listed if isinstance(source, dict) and source.get("evidence_id")}


def _text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def _flag(name: str) -> bool:
    return bool(FLAGS[name]) and os.path.exists(FLAGS[name])


def _held(messages: list[dict]) -> bool:
    """깃발 파일이 있고, 비어 있거나 지금 judge 지시의 단계가 적혀 있으면 붙잡는다."""
    if not _flag("hang"):
        return False
    try:
        steps = set(open(FLAGS["hang"], encoding="utf-8").read().split())
    except OSError:
        return False
    if not steps:
        return True
    instruction, _, _ = _pending_judge(messages)
    return instruction is not None and instruction.get("step") in steps


# 파이프라인의 위임 문장(haven_marketing/pipeline_definitions.py 의 request) → 시작할 플레이북. 화면의 "위임하기"가 채운 그대로 보낸다.
PIPELINE_REQUESTS = {"기획을 위해 브리프부터 시작해 주세요.": "brief.create", "경쟁사와 대상 고객을 조사해 주세요.": "research.run"}


def review_verdict(round_: int) -> str:
    try:
        plan = open(FLAGS["review"], encoding="utf-8").read().split() if FLAGS["review"] else []
    except OSError:
        plan = []
    return plan[round_ - 1] if 0 < round_ <= len(plan) else "pass"


def _submission(instruction: dict) -> dict:
    result = judge_result(f"{instruction['playbook']}/{instruction['step']}")
    feedback = instruction.get("feedback") or {}
    comment = feedback.get("comment") or feedback.get("review_comment")
    if comment and "constraints" in result:
        result = {**result, "constraints": [*result["constraints"], comment]}
    return result


def _tool_result(message: dict) -> dict:
    try:
        result = json.loads(_text(message))
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}


def _pending_judge(messages: list[dict]) -> tuple[dict | None, dict[str, str], set[str]]:
    """대화에서 가장 최근의 judge 지시와, 그 뒤에 연 페이지(주소 → 증거 ID), 열어 본 주소들."""
    opened: dict[str, str] = {}
    tried: set[str] = set()
    for message in reversed(messages):
        if message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                if call.get("function", {}).get("name") == "haven_research_open":
                    tried.add(json.loads(call["function"].get("arguments") or "{}").get("url"))
        if message.get("role") != "tool":
            continue
        result = _tool_result(message)
        if result.get("status") == "running" and result.get("type") == "judge":
            return result, opened, tried
        if result.get("evidence_id") and result.get("url"):
            opened.setdefault(result["url"], result["evidence_id"])
    return None, opened, tried


def _work(instruction: dict, opened: dict[str, str], tried: set[str]) -> dict:
    """judge 지시에 할 일: 더 열 주소가 남았으면 연다. 다 열었으면 결과를 낸다."""
    for url in judge_opens(f"{instruction['playbook']}/{instruction['step']}"):
        if url not in tried:
            return {"tool": ("haven_research_open", {"project": (instruction.get("input") or {}).get("project"), "url": url})}
    return {"tool": ("haven_submit", {"result": bind(_submission(instruction), {**sources_of(instruction), **opened})})}


def decide(body: dict) -> dict:
    """요청을 보고 {"tool": (이름, 인자)} 또는 {"text": 글} 을 정한다."""
    tools = {tool["function"]["name"] for tool in body.get("tools") or [] if tool.get("type") == "function"}
    messages = body.get("messages") or []
    last = messages[-1] if messages else {}

    if str(body.get("user") or "").startswith("haven-eval:"):
        instruction = json.loads(_text(last))
        result = judge_result(body["user"].removeprefix("haven-eval:"), rejected=bool(instruction.get("feedback")))
        return {"text": json.dumps(bind(result, sources_of(instruction)), ensure_ascii=False)}

    if last.get("role") == "tool" and "haven_review_read" in tools:
        result = _tool_result(last)
        if result.get("review_id") and result.get("instruction"):
            verdict = review_verdict(int(result.get("round") or 1))
            if verdict == "idle":
                return {"text": "검수를 잠시 미룹니다."}
            if verdict == "hang":  # 응답 없는 검수 모델: 계획 파일이 바뀔 때까지 붙잡았다가 바뀐 판정을 늦게 낸다
                return {"tool": ("haven_review_submit", {"verdict": "pass", "comment": REVIEW_COMMENTS["pass"],
                                                         "read_token": result.get("read_token")}),
                        "hold_round": int(result.get("round") or 1)}
            return {"tool": ("haven_review_submit", {"verdict": verdict, "comment": REVIEW_COMMENTS[verdict],
                                                     "read_token": result.get("read_token")})}
        return {"text": f"검수 끝. 마지막 도구 결과: {_text(last)[:400]}"}

    if last.get("role") == "tool":
        result = _tool_result(last)
        if os.getenv("E2E_DASHBOARD_PROJECT") and result.get("playbook") == "perf.summarize" and result.get("status") == "queued":
            return {"text": "퍼포먼스 에이전트에게 성과 요약을 맡겼습니다."}
        if os.getenv("E2E_TASK_PROJECT") and result.get("playbook") == "custom.run" and result.get("status") == "queued":
            return {"text": "요청하신 작업을 담당 에이전트에게 맡겼습니다."}
        if result.get("playbook") == "tracking.build" and result.get("status") == "queued":
            return {"text": "퍼포먼스 에이전트에게 네이밍과 UTM 표를 맡겼습니다."}
        if result.get("playbook") in PIPELINE_REQUESTS.values() and result.get("status") == "queued":
            return {"text": "요청하신 일을 담당 에이전트에게 맡겼습니다."}
        instruction, opened, tried = _pending_judge(messages)
        if result.get("status") == "running" and result.get("type") == "judge":
            return _work(result, {}, set())
        if result.get("status") == "rejected":
            again = judge_result(f"{result['playbook']}/{result['step']}", rejected=True)
            return {"tool": ("haven_submit", {"result": bind(again, {**sources_of(instruction or {}), **opened})})}
        if instruction is not None and tried and "haven_research_open" in tools and (
                result.get("url") in tried or "haven_research_open" in _text(last)):
            return _work(instruction, opened, tried)  # 페이지를 열어 본 결과(읽었거나 거부됐다): 지시로 돌아간다
        if "직접 부를 수 없다" in _text(last) and "haven_next" in tools:  # 종료 도구가 막혔다: Haven 실행으로 돌아간다
            return {"tool": ("haven_next", {})}
        return {"text": f"끝. 마지막 도구 결과: {_text(last)[:400]}"}

    if last.get("role") == "user":
        text = _text(last)
        if "가을 신제품 광고의 추적 표" in text:
            if "haven_next" in tools:
                return {"text": "구매 전환을 기준으로 네이밍과 UTM 표를 만들겠습니다.", "tool": ("haven_next", {})}
            item = {"level": "campaign", "tokens": {"brand": "haven", "channel": "naver",
                    "objective": "conv", "date": "261215"}, "landing_url": "https://haven.example/launch",
                    "utm_source": "naver", "utm_medium": "cpc"}
            return {"tool": ("haven_start", {"project": "autumn", "playbook": "tracking.build",
                                             "args": {"items": [item]}})}
        if "haven_review_read" in tools:
            return {"tool": ("haven_review_read", {})}
        if "어떤 기준으로 이름을 지었나요" in text:
            return {"text": "브랜드, 채널, 목표, 날짜 순으로 캠페인 이름을 정했습니다."}
        if "haven_next" in tools:
            if _flag("idle"):
                return {"text": "생각해 보겠습니다."}
            if _flag("skip") and "kanban_complete" in tools:
                return {"tool": ("kanban_complete", {"summary": "다 했다고 치고 닫는다"})}
            if "프로젝트의 가을 신제품 브리프를 써 주세요" not in text and "HAVEN_START tracking.build" not in text:
                return {"tool": ("haven_next", {})}
            reply = "추적 표를 요청하셨군요. 네이밍과 UTM을 만들겠습니다." if "HAVEN_START tracking.build" in text else (
                "할인 문구 없이 가을 신제품을 소개하는 요청으로 이해했습니다. 브리프를 작성하겠습니다.")
            return {"text": reply, "tool": ("haven_next", {})}
        if "별개위임, 안내 링크" in text and os.getenv("E2E_LINK_PROJECT"):
            return {"tool": ("haven_start", {"playbook": "brief.create", "project": os.environ["E2E_LINK_PROJECT"],
                                             "args": {"request": "링크를 넣은 브리프"}})}
        period = re.search(r"(\d{4}-\d{2}-\d{2})부터 (\d{4}-\d{2}-\d{2})까지 성과 요약을 부탁합니다[.]", text)
        if period and os.getenv("E2E_DASHBOARD_PROJECT"):
            return {"tool": ("haven_start", {"playbook": "perf.summarize", "project": os.environ["E2E_DASHBOARD_PROJECT"],
                                             "args": {"date_from": period[1], "date_to": period[2]}})}
        task = re.search(r"「([^」]+)」 작업을 시작해 주세요[.]", text)
        if task and os.getenv("E2E_TASK_PROJECT"):
            return {"tool": ("haven_start", {"playbook": "custom.run", "project": os.environ["E2E_TASK_PROJECT"],
                                             "args": {"task": task[1]}})}
        custom = re.search(r"「([^」]+)」 파이프라인으로 브리프 만들기부터 시작해 주세요[.]", text)
        if custom and os.getenv("E2E_PIPELINE_PROJECT"):
            return {"tool": ("haven_start", {"playbook": "brief.create", "project": os.environ["E2E_PIPELINE_PROJECT"],
                                             "pipeline": custom[1], "args": {"request": custom[0]}})}
        asked = next(((sentence, book) for sentence, book in PIPELINE_REQUESTS.items() if sentence in text), None)
        if asked and os.getenv("E2E_PIPELINE_PROJECT"):
            return {"tool": ("haven_start", {"playbook": asked[1], "project": os.environ["E2E_PIPELINE_PROJECT"],
                                             "args": {"request": asked[0]}})}
        brief = re.search(r"(e2e[0-9]+) 프로젝트의 가을 신제품 브리프를 써 주세요", text)
        if brief:
            return {"tool": ("haven_start", {"playbook": "brief.create", "project": brief[1],
                                             "args": {"request": "가을 신제품 전환 캠페인, 할인 문구 금지"}})}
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
    key: str = ""
    models = [MODEL]
    reject_model = None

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
            self._send_json(200, {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "haven"}
                                                               for m in self.models]})
        else:
            self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send_json(404, {"error": {"message": f"지원하지 않는 경로: {self.path}"}})
            return
        key_ok = not self.key or self.headers.get("Authorization") == f"Bearer {self.key}"
        decision = decide(body) if key_ok else {"refused": "key"}
        with open(self.log_path, "a", encoding="utf-8") as log:
            entry = {"path": self.path, "request": body, "decision": decision, **({"key_ok": key_ok} if self.key else {})}
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if self.reject_model and body.get("model") == self.reject_model:
            self._send_json(403, {"error": {"message": "model refused"}})
            return
        if not key_ok:
            self._send_json(401, {"error": {"message": "invalid api key"}})
            return
        action = decision.get("tool", ("",))[0]
        # 내 작업의 두 번째 요청은 시작 판 손상을 재현하기 위해 첫 읽기 전에 잠시 멈춘다.
        if action in ("haven_submit", "haven_research_open") or (action == "haven_next" and os.getenv("E2E_TASK_PROJECT")):
            waited = 0.0
            while _held(body.get("messages") or []) and waited < HANG_LIMIT_SECONDS:  # 응답 없는 모델. 깃발을 지우면 이어서 답한다
                time.sleep(0.2)
                waited += 0.2
        if "hold_round" in decision:
            waited = 0.0
            while review_verdict(decision["hold_round"]) == "hang" and waited < HANG_LIMIT_SECONDS:
                time.sleep(0.5)
                waited += 0.5
            released = review_verdict(decision["hold_round"])  # 풀어 준 계획의 판정을 늦게 낸다(pass 또는 redo)
            if released in ("pass", "redo"):
                name, arguments = decision["tool"]
                decision = {**decision, "tool": (name, {**arguments, "verdict": released, "comment": REVIEW_COMMENTS[released]})}
        full = completion(body, decision)
        try:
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
        except (BrokenPipeError, ConnectionResetError):  # 붙잡아 둔 사이에 작업자가 끝났다
            return


class Server(ThreadingHTTPServer):
    def server_bind(self) -> None:
        """표준 HTTPServer 는 묶을 때 호스트 이름을 역방향 조회한다(socket.getfqdn). 조회가 느린 기기(CI 러너)에서는
        그 사이에 띄우는 쪽의 기다림이 끝난다. 이름이 필요 없으므로 조회 없이 묶는다."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port-file", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--idle-flag", default="")
    parser.add_argument("--skip-flag", default="")
    parser.add_argument("--hang-flag", default="")
    parser.add_argument("--review-plan", default="", help="검수 세션의 판정 순서 파일(pass|redo|idle)")
    parser.add_argument("--key", default="")
    parser.add_argument("--model", action="append", help="목록에 넣을 이름. 여러 번 줄 수 있다")
    parser.add_argument("--reject-model", help="목록에는 있지만 시험 호출이 거부되는 모델")
    options = parser.parse_args()
    Handler.models = options.model or [MODEL]
    Handler.reject_model = options.reject_model
    FLAGS.update(idle=options.idle_flag, skip=options.skip_flag, hang=options.hang_flag, review=options.review_plan)
    Handler.log_path = options.log
    Handler.key = options.key
    server = Server(("127.0.0.1", 0), Handler)
    with open(options.port_file, "w", encoding="utf-8") as port_file:
        port_file.write(str(server.server_address[1]))
    server.serve_forever()


if __name__ == "__main__":
    main()
