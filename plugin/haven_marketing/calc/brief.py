"""원문에 단일 값으로 명시된 예산·기간만 브리프와 대조한다. 승인이나 실행은 막지 않는다."""
from __future__ import annotations

import re
from datetime import date


def differences(original: dict | None, draft: dict) -> list[dict]:
    if not original or original["truncated"]:
        return []
    lines = [line.strip() for line in original["text"].splitlines()]
    found = []

    def compare(field, requested, actual):
        if actual is not None and actual != requested:
            found.append({"field": field, "requested": requested, "actual": actual})

    budgets = [line for line in lines if line.startswith("예산")]
    budget = draft.get("budget") or {}
    if len(budgets) == 1 and budget.get("currency") == "KRW":
        match = re.fullmatch(r"예산\s*:\s*([0-9]{1,18})\s*원", budgets[0])
        if match:
            compare("budget.amount", int(match[1]), budget.get("amount"))

    periods = [line for line in lines if line.startswith("기간")]
    if len(periods) == 1:
        day = r"([0-9]{4}-[0-9]{2}-[0-9]{2})"
        match = re.fullmatch(rf"기간\s*:\s*{day}\s*~\s*{day}", periods[0])
        if match:
            try:
                if date.fromisoformat(match[1]) <= date.fromisoformat(match[2]):
                    period = draft.get("period") or {}
                    compare("period.start", match[1], period.get("start"))
                    compare("period.end", match[2], period.get("end"))
            except ValueError:
                pass
    return found
