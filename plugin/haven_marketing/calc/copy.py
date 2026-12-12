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


# 호환·반각 한글 채움 문자도 호환 분해 뒤에는 이 두 조합용 채움 문자로 남는다.
_FILLERS = "\u115f\u1160"


def _letters(text):
    return "".join(ch for ch in text if ch.isalnum() and ch not in _FILLERS)


def normalize(text):
    folded = unicode_form("NFKC", unicode_form("NFC", text)).casefold()
    return unicode_form("NFKC", _letters(folded))


# 호환 자모의 ㄴ은 NFKD에서 초성이 된다. 음절의 받침도 같은 자모로 비교한다.
_INITIALS = {name(chr(i)).removeprefix("HANGUL CHOSEONG "): chr(i) for i in range(0x1100, 0x1113)}
_FINALS = {i: _INITIALS.get(name(chr(i)).removeprefix("HANGUL JONGSEONG "), chr(i)) for i in range(0x11A8, 0x11C3)}


def _units(text):
    """원문 한 글자에서 나온 글자들과, 그 단위를 통째로 생략할 수 있는지."""
    for original in unicode_form("NFC", text):
        expanded = _letters(unicode_form("NFKD", original).casefold()).translate(_FINALS)
        if expanded:
            yield expanded, not original.isalnum()


def ban_forms(term):
    units = list(_units(term))
    return {"".join(chars for chars, _ in units),
            "".join(chars for chars, optional in units if not optional)} - {""}


def _matches_with_symbols(word, units):
    """Shift-And 검색. 비트 i는 금지어의 i번째 글자까지 맞은 경로가 있다는 뜻이다."""
    positions = {}
    for i, char in enumerate(word):
        positions[char] = positions.get(char, 0) | (1 << i)
    complete = 1 << (len(word) - 1)
    matched = 0
    for chars, optional in units:
        # 기호를 건너뛰는 경로는 확장 전체를 읽은 뒤 합친다. ™의 t만 생략할 수는 없다.
        skipped = matched if optional else 0
        for char in chars:
            matched = ((matched << 1) | 1) & positions.get(char, 0)
            if matched & complete:
                return True
        matched |= skipped
    return False


def _banned_in(text, banned):
    units = list(_units(text))
    expanded = "".join(chars for chars, _ in units)
    has_symbols = any(optional for _, optional in units)
    for term, forms in banned:
        for word in forms:
            if word in expanded or (has_symbols and len(word) <= len(expanded) and _matches_with_symbols(word, units)):
                yield term
                break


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
    banned = [(term, ban_forms(term)) for term in kit["banned_words"]]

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
        if banned:
            found = set(_banned_in("".join(parts) + label, banned))
            if "sections" in item:
                found.update(_banned_in("".join(body), banned))
            for term in kit["banned_words"]:
                if term in found:
                    fail(path, "banned", f"금지어가 들어 있다 ({term})", contract="brand_kit")
        grams.append({plain[i:i + 2] for i in range(len(plain) - 1)} or {plain})

    for left, right in combinations(range(len(grams)), 2):
        percent = 100 * len(grams[left] & grams[right]) // len(grams[left] | grams[right])
        overlaps.append(dict(left=left, right=right, percent=percent))
        if percent >= 80:
            fail(f"/variants/{right}", "duplicate", f"{left + 1}번과 중복률 {percent}%", ["<80%"], None)
    return dict(ok=not violations, counts=counts, overlaps=overlaps, violations=violations)


CALCULATORS = (Calculator("copy.qa", "1.0.0", "카피 검사", INPUT, OUTPUT, qa),)
