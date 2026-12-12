"""부록 L. 매체 글자 수와 브랜드 대조에 서로 다른 정규화를 쓴다."""
from itertools import combinations
from unicodedata import name, normalize as unicode_form

from ..contracts.content import ID, TEXT, record
from ..playbooks import FIXED
from . import Calculator, VIOLATIONS

EVIDENCE = {"type": "array", "items": ID, "maxItems": 8, "uniqueItems": True}
LINE = record(text=TEXT, evidence_ids=EVIDENCE)
SHORT = record(hook=LINE, body=LINE, cta=record(code=TEXT, evidence_ids=EVIDENCE))
LONG_BODY = record(text={**TEXT, "maxLength": 20000}, evidence_ids=EVIDENCE)
LONG = record(sections={"type": "array", "minItems": 1, "maxItems": 12,
                        "items": record(heading=LINE, body=LONG_BODY)})
VARIANTS = {"type": "array", "minItems": 1, "maxItems": 10, "items": {"oneOf": [SHORT, LONG]}}
INPUT = record(channel=TEXT, placement=TEXT, format={"enum": FIXED["copy_format"]}, variants=VARIANTS)
OUTPUT = record(ok={"type": "boolean"}, counts={"type": "array", "items": {"type": "object"}},
                overlaps={"type": "array", "items": record(left={"type": "integer"}, right={"type": "integer"},
                                                          percent={"type": "integer"})}, violations=VIOLATIONS)


def normalize(text):
    folded = unicode_form("NFKC", unicode_form("NFC", text)).casefold()
    return unicode_form("NFKC", "".join(ch for ch in folded if ch.isalnum()))


# 호환 자모의 ㄴ은 NFKD에서 초성이 된다. 음절의 받침도 같은 자모로 비교한다.
_INITIALS = {name(chr(i)).removeprefix("HANGUL CHOSEONG "): chr(i) for i in range(0x1100, 0x1113)}
_FINALS = {i: _INITIALS.get(name(chr(i)).removeprefix("HANGUL JONGSEONG "), chr(i)) for i in range(0x11A8, 0x11C3)}


def _ban_forms(text):
    # ™처럼 확장하면 글자가 되는 기호도, ⓐ처럼 글자 대신 쓴 기호도 검사한다.
    def fold(value):
        expanded = unicode_form("NFKD", value).casefold()
        return "".join(ch for ch in expanded if ch.isalnum()).translate(_FINALS)

    original = unicode_form("NFC", text)
    return {fold(original), fold("".join(ch for ch in original if ch.isalnum()))} - {""}


def _length(text):
    return len(unicode_form("NFC", text))


def lines(item):
    if "sections" in item:
        for n, part in enumerate(item["sections"]):
            for key in ("heading", "body"):
                yield f"sections/{n}/{key}", part[key]
    else:
        for key in ("hook", "body", "cta"):
            yield key, item[key]


def phrases(item):
    return [line["text"] for key, line in lines(item) if key != "cta"]


def missing_sources(variant, vocab, evidence=None):
    fields = []
    for key, line in lines(variant):
        text = line.get("text") if key != "cta" else vocab["cta"].get(line["code"], {}).get("label", "")
        ids = line["evidence_ids"]
        if not ids and any(ch.isnumeric() for ch in text):
            fields.append(key)
        elif evidence:
            for eid in ids:
                found = evidence(eid)
                if not found or not found["intact"] or found["level"] not in ("L2", "L3"):
                    fields.append(key)
                    break
    return fields


def qa(payload, contracts):
    vocab, kit = contracts.get("channel_vocab"), contracts.get("brand_kit")
    channel, placement = payload["channel"], payload["placement"]
    limits = vocab["text_limits"].get(channel, {}).get(placement, {})
    counts, violations, grams, overlaps = [], [], [], []
    banned = [(term, _ban_forms(term)) for term in kit["banned_words"]]

    def fail(field, kind, message, allowed=(), contract="channel_vocab"):
        violations.append(dict(field=field, value=None, kind=kind, message=message, allowed=list(allowed),
                               contract=contract, vocab=None))

    if channel not in vocab["channels"] or placement not in vocab["placements"].get(channel, {}):
        fail("/placement", "vocab", "등록된 채널과 게재위치를 지정한다")
    for index, item in enumerate(payload["variants"]):
        path = f"/variants/{index}"
        label = ""
        for key in missing_sources(item, vocab):
            fail(f"{path}/{key}/evidence_ids", "evidence", "숫자가 있는 줄에 증거가 없다", contract="evidence_rules")
        if ("sections" in item) != (payload["format"] == "longform"):
            fail(path, "format", "기획 형식에 맞는 문구가 아니다")
        if "sections" in item:
            body = [part["body"]["text"] for part in item["sections"]]
            size = sum(map(_length, body))
            counts.append({"body": size})
            low, high = limits.get("longform_min"), limits.get("longform_max")
            if not low or not high or not low <= size <= high:
                fail(path, "length", "장문 분량 범위를 확인한다", [str(low), str(high)])
        else:
            body = phrases(item)
            sizes = {"hook": _length(item["hook"]["text"]), "body": _length(item["body"]["text"])}
            counts.append(sizes)
            for key, limit in [("hook", limits.get("headline")), ("body", limits.get("primary_text", limits.get("description")))]:
                if not limit or sizes[key] > limit:
                    fail(path + "/" + key, "length", "글자 수 상한이 없거나 상한을 넘었다", [str(limit)] if limit else [])
            if item["cta"]["code"] not in vocab["cta"]:
                fail(path + "/cta", "vocab", "등록된 CTA를 선택한다", sorted(vocab["cta"]))
            else:
                label = vocab["cta"][item["cta"]["code"]]["label"]
        parts = phrases(item)
        plain = normalize("".join(body))
        if any(not normalize(part) for part in parts):
            fail(path, "empty", "문자 또는 숫자가 있는 문구가 필요하다")
        texts = _ban_forms("".join(parts) + label) | _ban_forms("".join(body)) if banned else ()
        for term, forms in banned:
            if any(word in text for word in forms for text in texts):
                fail(path, "banned", f"금지어가 들어 있다 ({term})", contract="brand_kit")
        grams.append({plain[i:i + 2] for i in range(len(plain) - 1)} or {plain})

    for left, right in combinations(range(len(grams)), 2):
        percent = 100 * len(grams[left] & grams[right]) // len(grams[left] | grams[right])
        overlaps.append(dict(left=left, right=right, percent=percent))
        if percent >= 80:
            fail(f"/variants/{right}", "duplicate", f"{left + 1}번과 중복률 {percent}%", ["<80%"], None)
    return dict(ok=not violations, counts=counts, overlaps=overlaps, violations=violations)


CALCULATORS = (Calculator("copy.qa", "1.0.0", "카피 검사", INPUT, OUTPUT, qa),)
