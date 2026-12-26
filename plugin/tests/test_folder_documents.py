"""실제 플레이북으로 만든 판의 파일과 목차를 확인한다."""
import csv
from pathlib import Path

from conftest import approved_brief
from planning import approved_strategy
from test_assets import import_batch
from test_content import FIXTURES, produce
from test_custom_pipelines import CREATE
from test_lift_playbooks import TWO_GROUP, analysed, approved_plan, imported
from test_review import DRAFT, ITEMS, PASS, REDO, USER, decide, worker

from haven_marketing import enums, exports, folders, pipeline_definitions, playbooks
from haven_marketing.approvals import cards
from haven_marketing.evidence import store
from haven_marketing.folders import DIRECTORIES, documents
from haven_marketing.runner import engine
from haven_marketing.state import layout, versions


def folder():
    folders.wait()
    return Path.home() / "Haven/Acme 가을 캠페인"


def test_all_types_match_the_installed_playbooks():
    kinds = set(documents.FORMATS) - {"design"}
    assert len(kinds) == 11 and kinds | {"custom_result"} == set(enums.values("artifact_type"))
    for kind, (_, task, _) in documents.FORMATS.items():
        assert ("incrementality" if kind == "design" else kind) in playbooks.find(task).produces
        assert task in DIRECTORIES
    assert DIRECTORIES["asset.compose"] == DIRECTORIES["asset.import"]


def test_custom_pipeline_and_unfamiliar_fields(acme):
    pipeline_definitions.create(CREATE)
    opened = engine.start("brief.create", "acme", {"request": "첫 출시", "title": "../CON:표|제\n목"},
                          engine.USER, pipeline=CREATE["name"])
    waiting = engine.submit("acme", opened["run_id"], DRAFT, engine.USER)
    cards.approve(acme, USER, waiting["reason"]["approval_ids"][0])
    doc = (folder() / "1 기획/브리프 v1.md").read_text()
    assert "의견 없음" in doc and "검수 작업자를 띄우지" in doc
    assert not (folder() / CREATE["name"]).exists()
    assert "1 기획" in (folder() / "읽어보기.md").read_text()
    item = dict(title="제목", version=1, label="완료", date="2026-12-24", maker="기록 없음", review=None)
    extra = documents.document("프로젝트", item, "research", {"추가 질문": {"메모": "후속 조사"}}).decode()
    assert "## 기타" in extra and "후속 조사" in extra


def test_only_last_successful_ungated_version(acme, board):
    strategy = approved_strategy(acme)
    opened = engine.start("content.plan", "acme", {"strategy_id": strategy}, engine.USER, board=board)
    rid = opened["run_id"]

    def write(purpose):
        caller = worker(board, opened["kanban_task_id"], "haven-content")
        reply = engine.next_step("acme", rid, caller, board)
        while reply["status"] == "running":
            answer = FIXTURES["content.plan/" + reply["step"]]
            if reply["step"] == "outline":
                answer = {**answer, "purpose": purpose}
            reply = engine.submit("acme", rid, answer, caller, board)
        assert reply["status"] == "reviewing"
        return engine.get("acme", rid)

    root = folder() / "1 기획"
    first = write("돌려보낼 내용")
    assert not list(root.glob("콘텐츠*"))
    decide(board, first, "redo", REDO)
    second = write("완료된 내용")
    assert not list(root.glob("콘텐츠*"))
    decide(board, second, "pass", PASS)
    folders.wait()
    plan, = root.glob("콘텐츠*")
    assert plan.name == "콘텐츠 기획 v2.md"
    assert "완료된 내용" in plan.read_text() and PASS in plan.read_text() and REDO not in plan.read_text()
    assert "## 가설" in (root / "전략 v1.md").read_text()
    produce(acme, "copy.write")
    produce(acme, "creative.brief")
    production = folder() / "4 컨텐츠 제작"
    assert "## 문안 후보" in (production / "카피 v1.md").read_text()
    assert "## 시각 방향" in (production / "소재 브리프 v1.md").read_text()


def test_only_approved_images_in_partial_batch(api, acme):
    a, b = import_batch(api)["reason"]["approval_ids"]
    api.post(f"/approvals/{a}/approve")
    directory = folder() / "4 컨텐츠 제작/소재"
    first, = directory.iterdir()
    assert first.name == "소재 v1.png"
    assert first.read_bytes() == (layout.version_dir("acme", "asset", "cr0001", 1) / "image.png").read_bytes()
    api.post(f"/approvals/{b}/approve")
    folders.wait()
    assert (directory / "소재 (2) v1.png").exists()


def test_tracking_pair_and_lift_split(acme, api):
    approved_plan(acme)
    run = engine.start("tracking.build", "acme", {"items": ITEMS}, engine.USER)
    for card in run["reason"]["approval_ids"]:
        api.post(f"/approvals/{card}/approve")
    media = folder() / "3 미디어믹스"
    assert "## 예산 배분" in (media / "미디어 플랜 v1.md").read_text()
    for label in ("네이밍 표", "UTM 표"):
        path = media / f"{label} v1.csv"
        with path.open(encoding="utf-8-sig") as stream:
            header, data = csv.reader(stream)
        assert "creative_code" in header and "meta" in data
        assert "meta" in path.with_suffix(".md").read_text()
    done = engine.start("lift.design", "acme", {"channel": "meta", "baseline_rate": 0.05, "mde_relative": 0.2,
                                                "daily_users": 2000}, engine.USER)
    assert done["status"] == "succeeded"
    folders.wait()
    assert "## 실험 설계" in (media / "홀드아웃 설계 v1.md").read_text()
    assert analysed(imported(TWO_GROUP, "lift_two_group"))["status"] == "succeeded"
    assert "## 두 집단 비교" in (folder() / "5 분석/증분 분석 v1.md").read_text()


def test_logged_in_quote_does_not_reach_markdown(acme):
    approved_brief(acme)
    quote = "회원에게만 공개된 문장입니다. 지난달 광고비 합계는 3,400,000원이고 전환은 120건이다."
    url = "https://example.com/report"
    evidence = store.save_page("acme", USER, url=url, final_url=url, title="보고서", text=quote, links=[],
                               via="aside", sensitive=True)["evidence_id"]
    assert store.match_claim("acme", USER, evidence, quote, None)["matched"]
    run = engine.start("research.run", "acme", {"request": "조사"}, engine.USER)
    caller = engine.Caller(actor="agent", agent="haven-researcher")
    reply = engine.submit("acme", run["run_id"], {"questions": ["구매자는?"], "urls": []}, caller)
    assert reply["step"] == "extract"
    result = {"facts": [{"id": "f1", "text": quote, "quote": quote, "evidence_ids": [evidence]}],
              "inferences": [], "open_questions": []}
    assert engine.submit("acme", run["run_id"], result, caller)["status"] == "succeeded"
    doc = (folder() / "2 리서치/리서치 v1.md").read_text()
    assert quote not in doc and exports.WITHHELD_QUOTE in doc
    research, = [item for item in versions.list_versions(acme) if item["type"] == "research"]
    assert versions.read_data(acme, research["artifact_id"])["facts"][0]["quote"] == quote


def test_private_quote_in_review_and_index_and_readable_source(acme, board, api):
    approved_brief(acme)
    quote = "회원만 보는 광고비는 3,400,000원이고 전환은 120건이다. 지난달 회원 자료다."
    url = "https://example.com/report"
    evidence = store.save_page("acme", USER, url=url, final_url=url, title="회원 보고서", text=quote, links=[],
                               via="aside", sensitive=True)["evidence_id"]
    run = engine.start("research.run", "acme", {"request": "조사"}, engine.USER, board=board)
    caller = worker(board, run["kanban_task_id"], "haven-researcher")
    rid = run["run_id"]
    engine.next_step("acme", rid, caller, board)
    engine.submit("acme", rid, {"questions": [quote], "urls": []}, caller, board)
    fact = {"id": "f1", "text": quote, "quote": quote, "evidence_ids": [evidence]}
    engine.submit("acme", rid, {"facts": [fact], "inferences": [], "open_questions": []}, caller, board)
    decide(board, engine.get("acme", rid), "pass", "확인함 " + quote.replace(" ", "   "))
    api.post("/folders/refill")
    doc = (folder() / "2 리서치/리서치 v1.md").read_text()
    assert "3,400,000" not in doc + (folder() / "목차.md").read_text()
    assert "로그인 세션으로 읽은 인용구가 들어 있어 사본에 적지 않는다. 앱에서 본다" in doc
    assert "그대로 올림" in doc and "회원 보고서" in doc and url in doc and evidence not in doc


def test_only_final_version_of_old_successful_run_without_reviews(acme, monkeypatch):
    from haven_marketing.state.workspace import Ctx

    approved_strategy(acme)

    def before_reviews(project, run, *args):
        # 검수 도입 전처럼 같은 실행에서 두 판의 검사만 통과한 뒤 완료한다.
        aid, = [v["artifact_id"] for v in versions.list_versions(acme) if v["run_id"] == run["id"]]
        ctx = Ctx(actor="agent", agent="haven-content", run_id=run["id"])
        versions.save_draft(acme, ctx, artifact_id=aid, artifact_type="content_plan", data=versions.read_data(acme, aid))
        versions.mark_checked(acme, ctx, aid, 2)
        return False

    monkeypatch.setattr(engine.review, "hold", before_reviews)
    produce(acme, "content.plan")
    docs = list(folder().rglob("콘텐츠 기획*.md"))
    assert [p.name for p in docs] == ["콘텐츠 기획 v2.md"]
    assert "검수 기록 없음" in docs[0].read_text()


def test_sample_index_only_lists_files_with_copies(home, hermes):
    from haven_marketing import sample
    from haven_marketing.state import projects

    slug = sample.create()
    folders.refresh(slug)
    dest = home / "Haven" / projects.load(slug)["name"]
    index = (dest / "목차.md").read_text()
    assert "아직 사본 없음" not in index
    assert "승인" not in index and "완료" in index
    copies = [p for p in dest.rglob("*") if p.is_file() and p.parent != dest]
    assert copies and all(str(p.relative_to(dest)) in index for p in copies)
