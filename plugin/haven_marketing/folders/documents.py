"""프로젝트 폴더에서 읽을 글과 표. 제목·절 순서의 기준은 산출물 유형이다."""
from __future__ import annotations

import html
import re

from .. import exports
from ..calc import numbers
from ..contracts import performance_summary, store
from .results import local_time

# 기본 파이프라인의 작업으로 위치를 찾는다. 증분은 같은 유형 안에서 설계와 분석이 갈린다.
FORMATS = {
    "brief": ("브리프", "brief.create", {"goal": "목표", "period": "기간과 예산", "market": "시장", "constraints": "제약"}),
    "strategy": ("전략", "strategy.build", {
        "positioning": "포지셔닝", "kpis": "성과 지표와 기준선", "segments": "대상 고객", "messages": "메시지",
        "hypotheses": "가설", "not_doing": "하지 않을 일", "warnings": "주의 사항"}),
    "content_plan": ("콘텐츠 기획", "content.plan", {
        "purpose": "목적", "target": "대상", "angle_type": "선택한 관점", "stages": "구성 순서", "metric": "성과 지표",
        "format": "형식", "channel": "채널", "placement": "게재 위치", "cta": "행동 유도", "candidates": "후보", "scores": "평가"}),
    "research": ("리서치", "research.run", {
        "questions": "조사 질문", "summary": "요약", "facts": "사실", "inferences": "추론", "open_questions": "미확인"}),
    "media_plan": ("미디어 플랜", "mix.plan", {
        "period": "기간", "total_budget": "총예산", "currency": "통화", "rationale": "배분 근거",
        "allocation": "예산 배분", "forecast": "성과 예측", "channels": "채널별 가정과 출처"}),
    "design": ("홀드아웃 설계", "lift.design", {"channel": "채널", "design": "실험 설계", "params": "계산 조건"}),
    "performance_summary": ("성과 요약", "perf.summarize", {}),
    "incrementality": ("증분 분석", "lift.analyze", {
        "channel": "채널", "interpretation": "해석", "two_group": "두 집단 비교", "geo_did": "지역 전후 비교", "params": "계산 조건"}),
    "naming_table": ("네이밍 표", "tracking.build", {"rows": "단계별 이름"}),
    "utm_table": ("UTM 표", "tracking.build", {"rows": "추적 주소"}),
    "copy": ("카피", "copy.write", {
        "selected": "선택한 문안", "variants": "문안 후보", "format": "형식", "frame": "구성 방식",
        "channel": "채널", "placement": "게재 위치", "qa": "검사 결과", "excluded": "제외한 후보"}),
    "creative_brief": ("소재 브리프", "creative.brief", {
        "visual_direction": "시각 방향", "source_requirements": "원본 요건", "forbidden": "금지 사항",
        "template_ids": "사용할 틀", "selected": "선택한 문안"}),
    "asset": ("소재", "asset.compose", {}),
    "custom_result": ("내 작업", "custom.run", {}),
}

_LABELS = {
    "date": "날짜", "week_start": "시작일", "campaign": "캠페인",
    "statement": "목표 문장", "kpi": "성과 지표", "target": "대상·목표", "start": "시작일", "end": "종료일",
    "name": "이름", "category": "분류", "benefit": "혜택", "reason_to_believe": "근거", "description": "설명",
    "baseline": "기준선", "targeting": "타기팅", "value": "값", "key": "항목", "message": "메시지", "proof": "근거",
    "bid_strategy": "입찰 방식", "if": "조건", "then": "예상 결과", "measured_by": "측정 방법", "item": "항목",
    "reason": "이유", "reasons": "이유", "from": "기존 분류", "demoted": "미확인으로 바꾼 이유", "text": "내용",
    "quote": "인용", "fact_ids": "근거 사실", "idea": "아이디어", "angle_type": "관점", "fit": "적합성",
    "feasibility": "실현 가능성", "format": "형식", "placement": "게재 위치", "hook": "첫 문장", "body": "본문",
    "heading": "제목", "sections": "단락", "cta": "행동 유도", "code": "코드", "ok": "통과", "counts": "글자 수",
    "overlaps": "문안 유사도", "left": "비교 문안", "right": "상대 문안", "percent": "비율(%)", "field": "항목",
    "ci": "신뢰 구간", "df": "자유도", "ratio": "비율", "allowed": "허용 값",
    "fields": "항목", "index": "순번", "violations": "위반", "level": "단계", "creative_code": "소재 코드",
    "landing_url": "도착 주소", "final_url": "최종 주소", "channel": "채널", "channels": "채널별 근거",
    "currency": "통화", "total_budget": "총예산", "budget": "예산", "allocated": "배분액", "unallocated": "남은 예산",
    "share": "비중", "share_total": "비중 합계", "min_share": "최소 비중", "max_share": "최대 비중", "assumptions": "가정",
    "incrementality": "증분 계수", "source": "출처", "date_from": "시작일", "date_to": "종료일", "warnings": "주의 사항",
    "total": "합계", "rows": "채널별 내역", "spend": "지출", "impressions": "노출", "clicks": "클릭",
    "conversions": "전환", "revenue": "매출", "summary": "요약", "cautions": "유의 사항", "alpha": "유의 수준",
    "power": "검정력", "baseline_rate": "기준 전환율", "expected_rate": "예상 전환율", "daily_users": "일평균 사용자",
    "sample_per_group": "집단별 표본", "total_sample": "전체 표본", "days": "일수", "mde_absolute": "최소 감지 효과(절대)",
    "mde_relative": "최소 감지 효과(상대)", "design_days": "설계 일수", "observed_days": "관측 일수",
    "significant": "통계적 유의성", "p_value": "유의 확률", "rate_test": "실험군 전환율", "rate_control": "대조군 전환율",
    "rate_diff": "전환율 차이", "lift": "상승률", "incremental_conversions": "증분 전환", "incremental_revenue": "증분 매출",
    "incrementality_factor": "증분 계수", "test": "실험군", "control": "대조군", "pre": "전", "post": "후",
    "estimate": "추정치", "geos": "지역 수", "test_change": "실험군 변화", "control_change": "대조군 변화",
    "id": "번호", "kind": "종류", "segment_id": "대상 번호", "kpi_id": "지표 번호", "hypothesis_id": "가설 번호",
    "message_id": "메시지 번호", "evidence_ids": "출처", "evidence_id": "출처",
}
_METADATA = {"schema_version", "playbook_version", "contract_versions", "calculator", "calculators",
             "brief_id", "research_id", "strategy_id", "plan_id", "copy_id", "media_plan_id", "calc_evidence_id", "import_evidence_id"}


def text(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "예" if value else "아니요"
    if isinstance(value, float):
        return numbers.shown(value)
    plain = html.escape(str(value), quote=False)
    return re.sub(r"([\\|\[\]`*_])", r"\\\1", " ".join(plain.splitlines()))


def _label(key):
    for suffix, word in (("_low", " 하한"), ("_high", " 상한")):
        if key.endswith(suffix):
            return _label(key[:-len(suffix)]) + word
    return _LABELS.get(key, key.upper() if key in {"ctr", "cpm", "cvr", "aov", "cpa", "icpa", "iroas", "roas"}
                       else text(key))


def row(values) -> str:
    return "| " + " | ".join(text(value) for value in values) + " |"


def _lines(value, prefix=""):
    if isinstance(value, list):
        for i, item in enumerate(value, 1):
            if isinstance(item, dict):
                yield f"{prefix}{i}."
                yield from _lines(item, prefix + "    ")
            else:
                yield f"{prefix}- {text(item)}"
    elif isinstance(value, dict):
        for key, item in value.items():
            if item is None or item == []:
                continue
            if key in ("left", "right", "index") and isinstance(item, int):
                item = f"{item + 1}번"
            label = _label(key)
            if isinstance(item, (dict, list)):
                yield f"{prefix}- **{label}**"
                yield from _lines(item, prefix + "  ")
            else:
                yield f"{prefix}- **{label}** · {text(item)}"
    else:
        yield text(value)


def _review(review):
    if not review:
        return "검수 기록 없음"
    if not review["comment"]:
        return "의견 없음 — " + text((review["close_reason"] or {}).get("message") or "사유 기록 없음")
    verdict = "그대로 올림" if review["verdict"] == "pass" else "다시 요청"
    reason = f' ({text(review["refusal"])})' if review["refusal"] else ""
    return f'{verdict}{reason} — “{text(review["comment"])}”'


def performance_lines(data):
    output, interpretation = data["output"], data["interpretation"]
    yield from ["", f"{output['currency']} · 파일 {len(data['files'])}개", "", performance_summary.NOTICE,
                "", "## 해석", "", text(interpretation["summary"]), "", "## 주의할 점", ""]
    yield from _lines(interpretation["cautions"])
    if data["unused_files"]:
        yield from ["", "## 쓰지 않은 파일", ""]
        for item in data["unused_files"]:
            yield f"- {text(item['file_name'])} · {performance_summary.UNUSED_REASONS[item['reason']]}"
    metrics = list(output["total"])
    for heading, keys, items in [
        ("합계", [], [output["total"]]), ("매체별", ["channel"], output["rows"]),
        ("날짜별", ["date"], output["daily"]), ("주별", ["week_start"], output["weekly"]),
        ("캠페인별", ["channel", "campaign"], output["campaigns"]),
    ]:
        if items:
            columns = keys + metrics
            yield from ["", "## " + heading, "", row(map(_label, columns)), row(["---"] * len(columns))]
            for item in items:
                yield row(item[key] for key in columns)
    if output["warnings"]:
        yield from ["", "## 계산 경고", ""]
        channels = store.default("channel_vocab")["channels"]
        for warning in data["missing_days"]:
            channel = warning["channel"]
            label = channels.get(channel, {}).get("label", channel)
            metric = _label(warning["metric"]) + (" 수" if warning["metric"] in ("impressions", "clicks") else "")
            yield f"- {text(label)} · {metric} · {warning['missing_days']}일 비어 있음"
        groups = {"rows": "매체별", "daily": "날짜별", "weekly": "주별", "campaigns": "캠페인별", "total": "합계"}
        for warning in performance_summary.ratio_warnings(output, groups):
            yield f"- {groups[warning['group']]} · {_label(warning['metric'])} · 분모가 0이라 {warning['undefined_ratios']}건 계산할 수 없음"


def document(project, item, kind, data):
    title, _, sections = FORMATS[kind]
    lines = [f"# {text(item['title'])} · v{item['version']}", "", f"- 프로젝트 · {text(project)}",
             f"- 종류 · {title}", f"- 상태 · {item['label']} ({item['date']})",
             f"- 만든 에이전트 · {text(item['maker'])}", f"- CMO 검수 · {_review(item['review'])}"]
    if item.get("review_time"):
        lines.append(f"- 검수 시각 · {item['review_time']}")
    if kind == "performance_summary":
        return ("\n".join([*lines, *performance_lines(data), ""])).encode()
    if kind == "custom_result":
        lines[2:2] = [exports.BASIC_NOTICE, ""]
        for section in data["sections"]:
            lines += ["", "## " + text(section["title"]), "", *map(text, section["body"].splitlines())]
        lines += ["", "## 출처", "", *("- " + text(source) for source in data["sources"] or ["없음"])]
        return ("\n".join(lines) + "\n").encode()
    extra = {k: v for k, v in data.items() if k not in _METADATA and k not in sections}
    for key, heading in sections.items():
        value = data.get(key)
        if value is None or value == []:
            continue
        lines += ["", f"## {heading}", ""]
        if key == "rows":
            columns, rows = exports.table(kind, data)
            lines += [row([_LABELS.get(c, c) for c in columns]), row(["---"] * len(columns)), *map(row, rows)]
        elif key == "period" and kind == "brief":
            budget = extra.pop("budget")
            lines.append(f"{value['start']} ~ {value['end']} · {budget['amount']:,} {budget['currency']}")
        elif key == "selected":
            lines.append(f"{value + 1}번")
        else:
            lines.extend(_lines(value))
    if kind in {"design", "incrementality"}:
        for key in ("kind", "design", "two_group", "geo_did"):
            extra.pop(key, None)
    if extra:
        lines += ["", "## 기타", ""]
        for key, value in extra.items():
            lines += [f"**{_label(key)}**", "", *(_lines(value) if value != [] else ["없음"]), ""]
    return ("\n".join(lines) + "\n").encode()


def guides(meta, rows, filled_at, sections):
    name = text(meta["name"])
    when = f"마지막으로 채운 때 · {local_time(meta, filled_at)}"
    yield "읽어보기.md", (
        f"# {name}\n\n시장 · {text(meta['market'])} / 통화 · {text(meta['currency'])}\n\n"
        "목차에서 결과와 판을 찾으세요. 승인한 판과 사람의 승인 없이 끝나는 작업의 완료 판만 파일로 쌓입니다. "
        "표는 CSV로, 글은 마크다운으로, 소재는 이미지로 볼 수 있습니다.\n\n"
        + "".join(f"- {directory} · {', '.join(sorted(kinds))}\n" for directory, kinds in sorted(sections.items()))
        + "\n원본은 Haven 앱에 있습니다. 여기에서 고친 내용은 앱에 반영되지 않습니다.\n\n"
        f"{when}\n").encode()
    yield "목차.md", ("\n".join([f"# {name} · 목차", "", when, "",
                              row(["이름", "종류", "판", "상태", "만든 에이전트", "날짜", "파일"]),
                              row(["---"] * 7), *rows]) + "\n").encode()
