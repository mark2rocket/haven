"""내 작업에서 에이전트가 채울 글과 출처. 사실·숫자·인용 내용은 판정하지 않는다."""
from .content import ID, META, TEXT, record

MAX_SECTIONS = 12
MAX_TITLE = 80
TITLE = {**TEXT, "maxLength": MAX_TITLE}
DRAFT = record(
    sections={"type": "array", "minItems": 1, "maxItems": MAX_SECTIONS,
              "items": record(title=TITLE, body={**TEXT, "maxLength": 4000})},
    sources={"type": "array", "maxItems": 48, "uniqueItems": True,
             "items": record(evidence_id=ID, section=TITLE)},
)
SCHEMA = record(**META, **DRAFT["properties"])
SUMMARY = "기본 검사만 했습니다. 틀의 항목과 출처가 이번 실행에서 실제로 연 페이지인지 확인했습니다. 내용·숫자는 검증되지 않았습니다."


def check_result(data, check):
    titles = {item["title"] for item in data["sections"]}
    if len(titles) != len(data["sections"]):
        check.fail("/sections", None, "duplicate", "항목 이름이 겹칩니다.", [])
    for i, source in enumerate(data["sources"]):
        if source["section"] not in titles:
            check.fail(f"/sources/{i}/section", None, "section", "출처가 뒷받침하는 항목이 없습니다.", [])
        page = check.evidence(source["evidence_id"]) if check.evidence else None
        if not page or page["source_type"] != "web_url" or not page["intact"] or page["level"] == "L0":
            check.fail(f"/sources/{i}/evidence_id", None, "evidence_missing", "저장된 웹 페이지를 확인할 수 없습니다.", [])
