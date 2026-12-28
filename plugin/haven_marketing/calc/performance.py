"""가져온 성과의 기간별·매체별·캠페인별 지표(부록 L)."""
from collections import defaultdict
from datetime import date, timedelta

from ..contracts.store import ContractSet
from . import CalcError, Calculator, mix


def day(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except ValueError:
        pass
    raise CalcError(["날짜는 YYYY-MM-DD 형식이어야 합니다."])


def check_period(start: str | None, end: str | None):
    if start is not None:
        day(start)
    if end is not None:
        day(end)
    if start and end and start > end:
        raise CalcError(["시작일이 종료일보다 늦습니다."])


def overview(payload: dict, contracts: ContractSet) -> dict:
    start, end = payload.get("date_from"), payload.get("date_to")
    check_period(start, end)
    total = mix.Observations()
    channels = defaultdict(mix.Observations)
    days = defaultdict(mix.Observations)
    weeks = defaultdict(mix.Observations)
    campaigns = defaultdict(mix.Observations)
    for row in payload["rows"]:
        key = row["date"]
        parsed = day(key)
        if (start and key < start) or (end and key > end):
            continue
        total.add(row)
        channels[row["channel"]].add(row)
        days[key].add(row)
        weeks[(parsed - timedelta(days=parsed.weekday())).isoformat()].add(row)
        if row.get("campaign"):
            campaigns[row["channel"], row["campaign"]].add(row)
    if not days:
        raise CalcError(["기간에 해당하는 성과 자료가 없습니다."])

    warnings = []

    def metrics(group, path):
        return group.metrics(path, warnings, report_missing=True)

    ranked = sorted(campaigns.items(), key=lambda item: item[1].sums["spend"], reverse=True)
    return {
        "currency": payload["currency"], "period": {"date_from": min(days), "date_to": max(days)},
        "total": metrics(total, "/total"),
        "rows": [{"channel": k, **metrics(g, f"/rows/{i}")} for i, (k, g) in enumerate(channels.items())],
        "daily": [{"date": k, **metrics(g, f"/daily/{i}")} for i, (k, g) in enumerate(sorted(days.items()))],
        "weekly": [{"week_start": k, **metrics(g, f"/weekly/{i}")} for i, (k, g) in enumerate(sorted(weeks.items()))],
        "campaigns": [{"channel": channel, "campaign": name, **metrics(g, f"/campaigns/{i}")}
                      for i, ((channel, name), g) in enumerate(ranked)],
        "warnings": warnings,
    }


def _object(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _groups(**keys) -> dict:
    return {"type": "array", "items": _object({**keys, **mix.ACTUAL_ROW})}


_DATE = {"type": "string", "format": "date"}
_PERIOD = {"date_from": _DATE, "date_to": _DATE}
_CHANNEL = mix.ACTUALS_ROW_INPUT["properties"]["channel"]
_ROW = {**mix.ACTUALS_ROW_INPUT, "required": [*mix.ACTUALS_ROW_INPUT["required"], "date"],
        "properties": {**mix.ACTUALS_ROW_INPUT["properties"], "date": _DATE, "campaign": {"type": ["string", "null"]}}}
_CURRENCY = mix._CURRENCY
CALCULATORS = (
    Calculator(
        "perf.overview", "1.0.0", "가져온 성과 요약",
        {"type": "object", "required": ["currency", "rows"], "additionalProperties": False,
         "properties": {"currency": _CURRENCY, **_PERIOD, "rows": {"type": "array", "items": _ROW, "minItems": 1}}},
        _object({"currency": _CURRENCY, "period": _object(_PERIOD), "total": _object(mix.ACTUAL_ROW),
                 "rows": _groups(channel=_CHANNEL), "daily": _groups(date=_DATE), "weekly": _groups(week_start=_DATE),
                 "campaigns": _groups(channel=_CHANNEL, campaign={"type": "string"}), "warnings": mix.WARNINGS}),
        overview,
    ),
)
