"""부록(docs/haven-mvp-prd-contracts.md)을 읽는 도우미. 잠금 테스트와 표 기반 상태 테스트가 함께 쓴다."""
from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
APPENDIX = (DOCS / "haven-mvp-prd-contracts.md").read_text(encoding="utf-8")


def section(heading: str, text: str = APPENDIX) -> str:
    """그 제목부터 같은 깊이 이상의 다음 제목 전까지."""
    level = len(heading) - len(heading.lstrip("#"))
    start = text.index(heading)
    following = re.search(rf"^#{{1,{level}}} ", text[start + len(heading):], flags=re.MULTILINE)
    return text[start:start + len(heading) + following.start()] if following else text[start:]


def table_rows(text: str) -> list[list[str]]:
    """마크다운 표의 본문 줄들을 칸으로 나눈다(머리 줄과 구분 줄 제외)."""
    lines = [line for line in text.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


def transition(cell: str) -> tuple[frozenset[str], str]:
    """`a`·`b` `→ c` 또는 `a → c` 모양의 칸을 (출발 상태들, 도착 상태)로."""
    left, right = cell.replace("`", "").split("→")
    return frozenset(part.strip() for part in left.split("·")), right.split("+")[0].strip()


def values(listing: str) -> list[str]:
    """`a | b | c`, a|b|c, `a`, `b` 모양의 나열을 값 목록으로. null 은 Enum 값이 아니다."""
    return [item for item in (part.strip() for part in re.split(r"[|,]", listing.replace("`", ""))) if item and item != "null"]
