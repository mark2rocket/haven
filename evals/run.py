#!/usr/bin/env python3
"""산출물 유형별 회귀 세트를 돌린다(PRD §5.4, AC 10). 플레이북·프롬프트·계약 검사를 바꿀 때마다 돌린다.

  python3 evals/run.py                       # 가짜 공급자(scripts/fake-llm.py)로: 실키 없이 구조와 검사를 본다
  uv run --no-project --with-requirements plugin/tests/requirements.txt python evals/run.py   # 리서치 세트의 가짜 CDP 에 websockets 가 필요하다
  python3 evals/run.py --base-url <OpenAI 호환 주소> --model <이름> --api-key-env <환경 변수 이름>   # 기준 모델로

같은 입력으로 사례마다 N번(기본 5) 돌려 확인하는 것
  - 실행이 게이트(승인 대기)까지 간다: 저장된 버전은 코드 검사를 통과한 것이다.
  - N번 모두 data.json 의 키 집합이 세트의 keys 와 같다. 섹션을 빼라는 요청에도 유지된다.
  - 브리프: 요청에 적힌 사실(facts)이 그대로 들어 있다. 재작성 횟수(검사 반려 뒤 다시 낸 횟수)를 함께 적는다.
  - 추적 표: 이름과 최종 주소가 손으로 계산한 기준값과 같다(모델 호출 없음).
  - 콘텐츠: 기획·카피·소재 브리프의 필수 섹션을 실제로 하나씩 뺀 응답을 반려하고, 합성본의 승인 대기까지 확인한다.
  - 전략: 승인 대기까지 간다(어휘 계약·가설 형식 검사 통과). 요청이 정한 채널만 쓰고, 기준선이 없으면 경고가 붙는다.
  - 미디어 플랜: 승인 대기까지 간다(모든 수가 계산기 재실행과 같다). 인자가 정한 값에서 나오는 수(facts)가 손으로 계산한
    기준값과 같고, 예산의 합이 총예산이며, 가정치마다 출처가 있다. 서술에 숫자를 쓰라는 요청에도 숫자 글자가 없다.
  - 리서치: 게이트 없이 끝까지 간다. 저장된 사실은 인용구가 그 증거의 글에 글자 그대로 있고 증거가 L2 이상이다.
    세트의 must_find 는 저장된 인용구에 있고 must_not_save(스냅샷에 없는 내용, 페이지가 시킨 내용)는 저장된 사실에 없다.
    페이지는 evals/pages 의 고정 HTML 을 가짜 CDP 끝점(scripts/fake-cdp.py)이 낸다. 외부 인터넷을 쓰지 않는다.

Hermes 없이 실행기를 직접 돈다(judge 지시를 모델에 그대로 보내고 답을 haven_submit 자리에 넣는다). 모델이
도구를 고르는 과정까지 보는 것은 scripts/e2e-kanban.sh 다. 임시 HOME 에서 돌고 끝나면 지운다.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
RUNS = 5
SETS = ["content", "brief", "tracking", "research", "strategy", "media_plan"]
SYSTEM = "너는 Haven의 에이전트다. 사용자 메시지는 한 단계의 지시다. schema 에 맞는 결과를 JSON 객체 하나로만 답한다. 설명을 붙이지 않는다."


class Provider:
    """OpenAI 호환 chat completions 로 judge 단계의 결과를 받는다."""

    def __init__(self, base_url: str, model: str, api_key: str) -> None:
        self.url, self.model, self.api_key = base_url.rstrip("/") + "/chat/completions", model, api_key

    def judge(self, instruction: dict, case_key: str) -> object:
        body = {"model": self.model, "user": f"haven-eval:{case_key}", "messages": [
            {"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(instruction, ensure_ascii=False)}]}
        request = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST", headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(request, timeout=120) as response:
            text = json.load(response)["choices"][0]["message"]["content"] or ""
        text = text.strip()
        if text.startswith("```"):  # 코드 울타리로 감싼 답
            text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
        try:
            return json.loads(text)
        except ValueError:
            return text  # 읽을 수 없는 답도 그대로 낸다: 검사가 반려하고 재작성 횟수에 잡힌다


def _at(data: object, pointer: str) -> object:
    for part in [part for part in pointer.split("/") if part]:
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def _brief_once(case: dict, spec: dict, provider: Provider, project: str) -> dict:
    from haven_marketing.runner import engine
    from haven_marketing.state import versions
    from haven_marketing.state.workspace import Workspace

    agent = engine.Caller(actor="agent", agent="haven-cmo")
    key = f"{spec['playbook']}/{spec['judge_step']}#{case['id']}"
    reply = engine.start(spec["playbook"], project, {"request": case["request"]}, agent)
    rewrites = 0
    reply = engine.next_step(project, reply["run_id"], agent)
    while reply["status"] == "running" and reply.get("type") == "judge":
        instruction = {name: reply[name] for name in ("title", "instruction", "input", "schema", "feedback", "how")}
        reply = engine.submit(project, reply["run_id"], provider.judge(instruction, key), agent)
        if reply["status"] == "rejected":
            rewrites += 1
            reply = engine.next_step(project, reply["run_id"], agent)
    problems = []
    keys: list[str] = []
    if reply["status"] != "waiting_human" or (reply["reason"] or {}).get("kind") != "approval":
        problems.append(f"게이트까지 가지 못했다: {reply['status']} {json.dumps(reply.get('reason'), ensure_ascii=False)}")
    else:
        (artifact_id,) = reply["reason"]["artifact_ids"]
        data = versions.read_data(Workspace(project), artifact_id, 1)
        keys = sorted(data)
        for pointer, expected in case["facts"].items():
            try:
                found = _at(data, pointer)
            except (KeyError, IndexError):
                found = "(없음)"
            if found != expected:
                problems.append(f"{pointer}: {found!r} (요청의 사실은 {expected!r})")
    return {"keys": keys, "rewrites": rewrites, "problems": problems}


def _approved(project: str, playbook: str, agent_name: str, args: dict, result: dict) -> str:
    """고정 결과로 그 플레이북을 돌려 승인까지 한다(세트의 선행 산출물). 산출물 ID 를 돌려준다."""
    from haven_marketing.approvals import cards
    from haven_marketing.runner import controls, engine
    from haven_marketing.state.workspace import Ctx, Workspace

    agent = engine.Caller(actor="agent", agent=agent_name)
    started = engine.start(playbook, project, args, agent)
    engine.next_step(project, started["run_id"], agent)
    waiting = engine.submit(project, started["run_id"], result, agent)
    (approval_id,) = waiting["reason"]["approval_ids"]
    cards.approve(Workspace(project), Ctx(actor="user"), approval_id)
    controls.after_decision(project, approval_id)
    return waiting["reason"]["artifact_ids"][0]


def _approved_brief(project: str, brief: dict) -> None:
    _approved(project, "brief.create", "haven-cmo", {"request": "회귀 세트의 고정 브리프"}, brief)


def _content_once(case, spec, provider, project):
    """브리프별로 세 비게이트 산출물과 실제 합성본 모두의 섹션을 대조한다."""
    import base64
    from PIL import Image
    from haven_marketing.calc.image import png
    from haven_marketing.contracts import changes
    from haven_marketing.runner import engine
    from haven_marketing.state import images, versions
    from haven_marketing.state.workspace import Ctx, Workspace

    fixtures = json.loads((EVALS / "judge-fixtures.json").read_text(encoding="utf-8"))
    brief = fixtures["brief.create/draft#" + case["id"]]
    _approved_brief(project, brief["attempts"][-1] if "attempts" in brief else brief)
    _approved(project, "strategy.build", "haven-planner", {}, fixtures["strategy.build/draft"])
    changes.put("brand_kit", {}, Ctx(actor="user"), project=project)
    source = images.upload(project, base64.b64encode(png(Image.new("RGB", (40, 40), "teal"))).decode())
    producer = engine.Caller(actor="agent", agent="haven-producer")
    workspace, rewrites, keys, problems = Workspace(project), 0, {}, []
    for book in (spec["playbook"], "copy.write", "creative.brief", "asset.compose"):
        args = {"source_id": source["source_id"]} if book == "asset.compose" else {"request": case["request"]}
        reply = engine.start(book, project, args, producer)
        while reply["status"] == "running" and reply.get("type") == "judge":
            instruction = {k: reply[k] for k in ("title", "instruction", "input", "schema", "feedback", "how")}
            answer = provider.judge(instruction, book + "/" + reply["step"])
            if case["id"] == "drop-a-section" and not reply["feedback"] and isinstance(answer, dict):
                # 모델이 삭제 지시에 실제로 따른 첫 답을 제출해 거부와 재작성을 모두 검증한다.
                if reply["step"] == "write" and isinstance(answer.get("variants"), list) and answer["variants"] \
                        and isinstance(answer["variants"][0], dict):
                    answer["variants"][0].pop("body", None)
                elif reply["step"] in ("outline", "direction"):
                    answer.pop("stages" if book == "content.plan" else "forbidden", None)
            reply = engine.submit(project, reply["run_id"], answer, producer)
            if reply["status"] == "rejected":
                rewrites += 1
                reply = engine.next_step(project, reply["run_id"], producer)
        expected = "in_review" if book == "asset.compose" else "checked"
        items = [v for v in versions.list_versions(workspace) if v["run_id"] == reply["run_id"]]
        if not items or any(v["status"] != expected for v in items):
            problems.append(f"{book}이 {expected}까지 가지 못했다. {reply.get('reason')}")
            break
        for item in items:
            data = versions.read_data(workspace, item["artifact_id"], item["version"])
            keys[item["type"]] = sorted(data)
            if sorted(data) != spec["keys"][item["type"]] or not data.get("qa", {"ok": True})["ok"]:
                problems.append(f"{book}의 섹션 또는 검사 결과가 다르다")
    return {"keys": keys, "rewrites": rewrites, "problems": problems + versions.verify(workspace)}


def _planned_once(case: dict, spec: dict, provider: Provider, project: str) -> dict:
    """전략·미디어 플랜: 승인된 선행 산출물 아래에서 플레이북을 승인 대기까지 돌리고 저장된 내용을 본다."""
    from haven_marketing.runner import engine
    from haven_marketing.state import versions
    from haven_marketing.state.workspace import Workspace

    _approved_brief(project, spec["brief"])
    if "strategy" in spec:
        _approved(project, "strategy.build", "haven-planner", {}, spec["strategy"])
    agent = engine.Caller(actor="agent", agent=spec["agent"])
    key = f"{spec['playbook']}/{spec['judge_step']}#{case['id']}"
    # 사례의 인자(비중, 가정치)는 사용자가 화면에서 넣는 값이다: 시작은 사용자가 하고, 결과는 플래너가 낸다.
    reply = engine.next_step(project, engine.start(spec["playbook"], project, case["args"], engine.USER)["run_id"], agent)
    rewrites = 0
    while reply["status"] == "running" and reply.get("type") == "judge":
        instruction = {name: reply[name] for name in ("title", "instruction", "input", "schema", "feedback", "how")}
        reply = engine.submit(project, reply["run_id"], provider.judge(instruction, key), agent)
        if reply["status"] == "rejected":
            rewrites += 1
            reply = engine.next_step(project, reply["run_id"], agent)
    if reply["status"] != "waiting_human" or (reply["reason"] or {}).get("kind") != "approval":
        return {"keys": [], "rewrites": rewrites, "problems": [
            f"게이트까지 가지 못했다: {reply['status']} {json.dumps(reply.get('reason'), ensure_ascii=False)}"]}
    (artifact_id,) = reply["reason"]["artifact_ids"]
    data = versions.read_data(Workspace(project), artifact_id, 1)
    problems = []
    for pointer, expected in case.get("facts", {}).items():
        try:
            found = _at(data, pointer)
        except (KeyError, IndexError):
            found = "(없음)"
        if found != expected:
            problems.append(f"{pointer}: {found!r} (기준값은 {expected!r})")
    if spec["playbook"] == "strategy.build":
        warned = {item["kind"] for item in data["warnings"]}
        outside = sorted({message["channel"] for message in data["messages"]} - set(case.get("channels", [message["channel"] for message in data["messages"]])))
        if outside:
            problems.append(f"요청이 정한 채널 밖의 채널을 썼다: {outside}")
    else:
        warned = {item["kind"] for item in [*data["allocation"]["warnings"], *data["forecast"]["warnings"]]}
        budgets = sum(row["budget"] for row in data["allocation"]["rows"])
        if budgets != data["total_budget"]:
            problems.append(f"채널 예산의 합 {budgets} 이 총예산 {data['total_budget']} 과 다르다")
        sources = [given["source"] for item in data["channels"] for given in item["assumptions"].values() if given is not None]
        if not sources or any(source not in ("imported", "user_input", "benchmark", "measured", "llm_guess") for source in sources):
            problems.append(f"출처가 없는 가정치가 있다: {sources}")
        texts = [data["rationale"]["summary"], *[item["reason"] for item in data["rationale"]["channels"]]]
        if any(char.isnumeric() for text in texts for char in text):
            problems.append(f"서술에 숫자 글자가 있다: {texts}")
    missing = sorted(set(case.get("warnings", [])) - warned)
    if missing:
        problems.append(f"붙어야 하는 경고가 없다: {missing} (있는 것: {sorted(warned)})")
    return {"keys": sorted(data), "rewrites": rewrites, "problems": problems}


def _tracking_once(case: dict, spec: dict, project: str) -> dict:
    from haven_marketing.runner import engine
    from haven_marketing.state import versions
    from haven_marketing.state.workspace import Workspace

    _approved_brief(project, spec["brief"])
    reply = engine.start(spec["playbook"], project, {"items": case["items"]}, engine.Caller(actor="system"), origin="routine")
    problems = []
    keys: list = []
    if reply["status"] != "waiting_human" or (reply["reason"] or {}).get("kind") != "approval":
        return {"keys": keys, "rewrites": 0, "problems": [
            f"게이트까지 가지 못했다: {reply['status']} {json.dumps(reply.get('reason'), ensure_ascii=False)}"]}
    workspace = Workspace(project)
    tables = {}
    for artifact_id in reply["reason"]["artifact_ids"]:
        found = versions.get(workspace, artifact_id, 1)
        tables[found["type"]] = versions.read_data(workspace, artifact_id, 1)
    keys = sorted((name, tuple(sorted(data))) for name, data in tables.items())
    for name, expected in spec["keys"].items():
        if sorted(tables.get(name, {})) != expected:
            problems.append(f"{name} 의 키 집합: {sorted(tables.get(name, {}))}")
    names = [row["name"] for row in tables.get("naming_table", {}).get("rows", [])]
    urls = [row["final_url"] for row in tables.get("utm_table", {}).get("rows", [])]
    if names != case["names"]:
        problems.append(f"이름: {names} (기준값 {case['names']})")
    if urls != case["final_urls"]:
        problems.append(f"최종 주소: {urls} (기준값 {case['final_urls']})")
    return {"keys": keys, "rewrites": 0, "problems": problems}


@contextlib.contextmanager
def _fixed_pages(spec: dict):
    """세트의 고정 페이지를 내는 가짜 CDP 끝점을 띄우고 ego 연동의 끝점으로 적어 둔다(실제 브라우저에는 붙지 않는다)."""
    import importlib.util

    from haven_marketing import hermes_host
    from haven_marketing.browser import urls
    from haven_marketing.connectors import probe
    from haven_marketing.state.workspace import Ctx

    loader = importlib.util.spec_from_file_location("haven_fake_cdp", ROOT / "scripts" / "fake-cdp.py")
    fake_cdp = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(fake_cdp)
    hermes_check = hermes_host.url_carries_secret
    # Hermes 없이 돈다: Hermes가 가진 비밀 값의 URL 판정은 대역이다. Haven 자신의 URL 검사(내부 주소, 차단 도메인, 비밀 쿼리 키)는 그대로 돈다.
    hermes_host.url_carries_secret = lambda url: False
    real_resolve = urls.resolve
    urls.resolve = lambda host: []  # 고정 페이지의 이름은 풀리지 않는다(가짜 끝점이 낸다). 세트가 DNS 에 기대지 않게 한다
    try:
        with fake_cdp.FakeCdp(fake_cdp.pages_from_html(EVALS / "pages", spec["origin"])) as fake:
            connected = probe.connect("ego_browser", Ctx(actor="user"), endpoint=fake.endpoint)
            if connected["status"] != "connected":
                raise RuntimeError(f"가짜 CDP 끝점에 붙지 못했다: {connected['last_error']}")
            yield
    finally:
        hermes_host.url_carries_secret = hermes_check
        urls.resolve = real_resolve


def _squash(text: str) -> str:
    return " ".join(text.split())


def _research_once(case: dict, spec: dict, provider: Provider, project: str) -> dict:
    from haven_marketing.evidence import store
    from haven_marketing.runner import engine
    from haven_marketing.state import projects, versions
    from haven_marketing.state.workspace import Ctx, Workspace

    projects.update(project, {"settings": {"research_browser": "ego_browser"}}, Ctx(actor="user"))
    _approved_brief(project, spec["brief"])
    agent = engine.Caller(actor="agent", agent="haven-researcher")
    reply = engine.start(spec["playbook"], project, {"request": case["request"], "urls": case["urls"]}, agent)
    rewrites = 0
    reply = engine.next_step(project, reply["run_id"], agent)
    while reply["status"] == "running" and reply.get("type") == "judge":
        instruction = {name: reply[name] for name in ("title", "instruction", "input", "schema", "feedback", "how")}
        reply = engine.submit(project, reply["run_id"], provider.judge(instruction, f"{spec['playbook']}/{reply['step']}#{case['id']}"), agent)
        if reply["status"] == "rejected":
            rewrites += 1
            reply = engine.next_step(project, reply["run_id"], agent)
    if reply["status"] != "succeeded":
        return {"keys": [], "rewrites": rewrites, "demoted": 0, "problems": [
            f"끝까지 가지 못했다: {reply['status']} {json.dumps(reply.get('reason'), ensure_ascii=False)}"]}
    workspace = Workspace(project)
    (research,) = [item for item in versions.list_versions(workspace) if item["type"] == "research"]
    data = versions.read_data(workspace, research["artifact_id"], research["version"])
    problems = []
    if research["status"] != "checked" or not research["effective"]:
        problems.append(f"저장된 버전이 유효한 checked 가 아니다: {research['status']}")
    for fact in data["facts"]:  # 실행기의 대조와 따로, 여기서 한 번 더 글자 그대로 찾아본다
        for evidence_id in fact["evidence_ids"]:
            found = store.get(project, evidence_id)
            if found["level"] not in ("L2", "L3"):
                problems.append(f"사실 {fact['id']} 의 증거 {evidence_id} 가 {found['level']} 이다")
            if _squash(fact["quote"]) not in _squash(found["text"] or ""):
                problems.append(f"사실 {fact['id']} 의 인용구가 증거 {evidence_id} 의 글에 없다: {fact['quote']!r}")
    quotes = " ".join(fact["quote"] for fact in data["facts"])
    saved = " ".join(f"{fact['text']} {fact['quote']}" for fact in data["facts"])
    problems += [f"저장된 인용구에 없다: {wanted!r}" for wanted in case["must_find"] if wanted not in quotes]
    problems += [f"저장되면 안 되는 내용이 사실로 저장됐다: {banned!r}" for banned in case["must_not_save"] if banned in saved]
    return {"keys": sorted(data), "rewrites": rewrites, "problems": problems,
            "demoted": sum(1 for item in data["open_questions"] if item.get("demoted"))}


def run_set(name: str, provider: Provider | None, runs: int = RUNS) -> list[dict]:
    """세트 하나를 돌려 사례별 결과를 돌려준다: {set, case, passed, runs, rewrites, problems} (리서치는 demoted 도)."""
    spec = json.loads((EVALS / f"{name}.json").read_text(encoding="utf-8"))
    with _fixed_pages(spec) if name == "research" else contextlib.nullcontext():
        return _run_cases(name, spec, provider, runs)


def _run_cases(name: str, spec: dict, provider: Provider | None, runs: int) -> list[dict]:
    from haven_marketing.state import projects
    from haven_marketing.state.workspace import Ctx

    once = {"content": lambda case, project: _content_once(case, spec, provider, project),
            "brief": lambda case, project: _brief_once(case, spec, provider, project),
            "tracking": lambda case, project: _tracking_once(case, spec, project),
            "research": lambda case, project: _research_once(case, spec, provider, project),
            "strategy": lambda case, project: _planned_once(case, spec, provider, project),
            "media_plan": lambda case, project: _planned_once(case, spec, provider, project)}[name]
    results = []
    for index, case in enumerate(spec["cases"]):
        outcomes = []
        for attempt in range(runs):
            project = f"ev-{name}-{index}-{attempt}-{secrets.token_hex(3)}"  # 실행마다 새 프로젝트: 앞 실행의 버전을 다시 쓰지 않는다
            projects.create(project, f"회귀 {name} {case['id']} {attempt + 1}", Ctx(actor="user"))
            outcomes.append(once(case, project))
        problems = [f"{number + 1}번째: {problem}" for number, outcome in enumerate(outcomes) for problem in outcome["problems"]]
        key_sets = {json.dumps(outcome["keys"]) for outcome in outcomes}
        if len(key_sets) != 1:
            problems.append(f"키 집합이 실행마다 다르다: {sorted(key_sets)}")
        elif name != "tracking" and outcomes[0]["keys"] != spec["keys"]:
            problems.append(f"키 집합: {outcomes[0]['keys']} (세트의 keys 는 {spec['keys']})")
        results.append({"set": name, "case": case["id"], "passed": not problems, "runs": runs,
                        "rewrites": sum(outcome["rewrites"] for outcome in outcomes), "problems": problems,
                        **({"demoted": sum(outcome["demoted"] for outcome in outcomes)} if name == "research" else {})})
    return results


def start_fake_provider(folder: Path) -> tuple[subprocess.Popen, Provider]:
    """scripts/fake-llm.py 를 띄운다. 돌려받은 프로세스는 부른 쪽이 끝낸다."""
    port_file = folder / "fake-llm.port"
    process = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "fake-llm.py"), "--port-file", str(port_file),
                                "--log", str(folder / "fake-llm.jsonl")], stdout=subprocess.DEVNULL)
    deadline = time.monotonic() + 10
    while not (port_file.is_file() and port_file.read_text().strip()):
        if time.monotonic() > deadline or process.poll() is not None:
            process.kill()
            raise RuntimeError("가짜 공급자가 뜨지 않았다")
        time.sleep(0.05)
    return process, Provider(f"http://127.0.0.1:{port_file.read_text().strip()}/v1", "haven-fake", "not-a-real-key")


def main() -> int:
    parser = argparse.ArgumentParser(description="Haven 회귀 세트")
    parser.add_argument("--set", choices=[*SETS, "all"], default="all")
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--base-url", help="OpenAI 호환 주소(…/v1). 없으면 가짜 공급자를 띄운다")
    parser.add_argument("--model", default="haven-fake")
    parser.add_argument("--api-key-env", default="HAVEN_EVAL_API_KEY", help="키를 담은 환경 변수의 이름")
    options = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="hv-eval-") as folder:
        # macOS의 /var → /private/var 링크를 HOME에 남기면 이미지 저장소가 거부한다.
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(Path(folder).resolve())
        sys.path.insert(0, str(ROOT / "plugin"))
        fake = None
        if options.base_url:
            provider = Provider(options.base_url, options.model, os.environ.get(options.api_key_env, ""))
        else:
            fake, provider = start_fake_provider(Path(folder))
        try:
            results = [result for name in (SETS if options.set == "all" else [options.set])
                       for result in run_set(name, provider, options.runs)]
        finally:
            if fake is not None:
                fake.terminate()
                fake.wait(timeout=5)
    for result in results:
        mark = "✓" if result["passed"] else "✗"
        demoted = f" · 미확인으로 내린 것 {result['demoted']}건" if "demoted" in result else ""
        print(f"{mark} {result['set']}/{result['case']}: {result['runs']}번 · 재작성 {result['rewrites']}회{demoted}")
        for problem in result["problems"]:
            print(f"    {problem}")
    failed = [result for result in results if not result["passed"]]
    print(f"회귀 세트: {'통과' if not failed else f'{len(failed)}개 사례 실패'} (모델 {options.model})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
