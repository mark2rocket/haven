"""M4 이미지 계산기. 사용자 파일 이름이나 폰트 경로를 해석하지 않는다."""
from __future__ import annotations

import base64
import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..contracts.content import TEXT, record
from ..playbooks import FIXED
from . import CalcError, Calculator, VIOLATIONS

MAX_INPUT = 8 * 1024 * 1024
MAX_OUTPUT = 5 * 1024 * 1024
SIZES = {"1x1": (1080, 1080), "4x5": (1080, 1350)}
FONTS = {
    "Apple SD Gothic Neo": (Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"), 0),
    "Noto Sans CJK KR": (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 1),
}
RAW = {"type": "string", "maxLength": 4 * ((MAX_INPUT + 2) // 3)}
LAYERS = dict(template_id={"enum": FIXED["template_id"]}, hook=TEXT, body=TEXT)
COMPOSE = record(content_base64=RAW, **LAYERS)
QA = {"oneOf": [record(content_base64=RAW), COMPOSE]}
INTEGER = {"type": "integer"}
REPORT = record(ok={"type": "boolean"}, width=INTEGER, height=INTEGER, bytes=INTEGER, format={"type": "string"},
                manual_review={"type": "boolean"}, violations=VIOLATIONS)


def unpack(encoded):
    if not isinstance(encoded, str) or len(encoded) > RAW["maxLength"]:
        raise CalcError(["이미지를 base64로 8MiB 이내로 올린다"])
    try:
        return base64.b64decode(encoded, validate=True)
    except ValueError:
        raise CalcError(["잘못된 base64 이미지다"]) from None


def decode(raw):
    if len(raw) > MAX_INPUT:
        raise CalcError(["원본 이미지가 8MiB를 넘는다"])
    try:
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as opened:
            w, h = opened.size
            if max(w, h) > 8192 or w * h > 12_000_000:
                raise CalcError(["원본은 한 변 8192px, 1200만 픽셀 이하만 받는다"])
            if getattr(opened, "n_frames", 1) != 1:
                raise CalcError(["단일 프레임만 받는다"])
            if opened.format == "PNG":
                with Image.open(io.BytesIO(raw), formats=("PNG",)) as verify:
                    verify.verify()
            pixels = ImageOps.exif_transpose(opened).convert("RGBA")
            pixels.info.clear()
            return pixels, opened.format
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, OverflowError, IndexError, struct.error, EOFError):
        raise CalcError(["읽을 수 있는 정지 PNG·JPEG만 받는다"]) from None


def png(pixels):
    stream = io.BytesIO()
    pixels.save(stream, format="PNG")
    return stream.getvalue()


def _font(name, size):
    if name in (None, "default"):
        name = next((key for key, (path, _) in FONTS.items() if path.is_file()), None)
        if name is None:
            return ImageFont.load_default(size=size)
    path, index = FONTS[name]
    try:
        return ImageFont.truetype(io.BytesIO(path.read_bytes()), size, index=index)
    except (OSError, ValueError):
        raise CalcError([f"설치된 글꼴을 확인한다 ({name})"]) from None


def _layout(canvas, layers, contracts, violations):
    from ..state.images import read_source
    kit = contracts.get("brand_kit")
    w, h = canvas.size
    safe = kit["safe_zone"]
    left, top, right, bottom = [safe[key + "_pct"] * dimension for key, dimension in
                                (("left", w), ("top", h), ("right", w), ("bottom", h))]
    colors = kit["colors"]
    if not all(colors.values()):
        raise CalcError(["브랜드 색을 모두 지정한다"])

    def bounds(field, box):
        x, y, x2, y2 = box
        if x * 100 < left or y * 100 < top or (w - x2) * 100 < right or (h - y2) * 100 < bottom:
            violations.append(_problem(field, "safe_zone", "세이프존을 침범한다"))

    draw = ImageDraw.Draw(canvas)
    y = h - 350 if layers["template_id"].endswith("_a") else 0
    # 아래쪽 로고의 여백을 글과 분리한다.
    shift = 36 if y and kit["logo"]["file"] and kit["logo"]["placement"].startswith("bottom") else 0
    draw.rectangle((0, y, w, y + 349), fill=colors["background"])
    y -= shift
    draw.rectangle((84, y + 116, 200, y + 124), fill=colors["primary"])
    draw.rectangle((200, y + 116, 246, y + 124), fill=colors["secondary"])
    bounds("accent", (84, y + 116, 246, y + 125))
    for field, face, size, offset, height in [("hook", "heading", 54, 138, 65), ("body", "body", 34, 218, 46)]:
        font = _font(kit["fonts"][face], size)
        text = layers[field]
        if len(text) > 150 or not text.isprintable() or not text.strip():
            violations.append(_problem(field, "overflow", "한 줄에 표시할 수 없다"))
            continue
        missing = bytes(font.getmask("\U0010ffff"))
        if any(bytes(font.getmask(ch)) == missing for ch in set(text) if not ch.isspace()):
            violations.append(_problem(field, "glyph", "글꼴에 없는 문자가 있다"))
            continue
        pos = (84, y + offset)
        box = draw.textbbox(pos, text, font=font, anchor="lt")
        bounds(field, box)
        if box[0] < pos[0] or box[2] > w - 84 or box[3] > pos[1] + height:
            violations.append(_problem(field, "overflow", "글자가 템플릿 칸을 넘는다"))
            continue
        draw.text(pos, text, font=font, fill=colors["text"], anchor="lt")
    logo = kit["logo"]
    if logo["file"]:
        pixels, _ = decode(read_source(contracts.project, logo["file"]))
        pixels.thumbnail((160, 40))
        edge, side = logo["placement"].split("_")
        x = 84 if side == "left" else w - 84 - pixels.width
        y = 72 if edge == "top" else h - 72 - pixels.height
        bounds("logo", (x, y, x + pixels.width, y + pixels.height))
        draw.rectangle((x, y, x + pixels.width - 1, y + pixels.height - 1), fill=colors["background"])
        canvas.paste(pixels, (x, y), pixels)


def _problem(field, kind, message):
    return dict(field="/" + field, value=None, kind=kind, message=message, allowed=[], contract="brand_kit", vocab=None)


def _size(layers):
    return SIZES[layers["template_id"].split("_")[1]]


def inspect(raw, contracts, layers=None):
    problems = []
    try:
        pixels, fmt = decode(raw)
    except CalcError as error:
        return dict(ok=False, width=0, height=0, format="", bytes=len(raw), manual_review=True,
                    violations=[_problem("content_base64", "format", str(error))])
    w, h = pixels.size
    if len(raw) > MAX_OUTPUT:
        problems.append(_problem("bytes", "capacity", "완성본이 5MiB를 넘는다"))
    sizes = [_size(layers)] if layers else SIZES.values()
    if not any(w * b == h * a for a, b in sizes):
        problems.append(_problem("height", "ratio", "비율이 맞지 않는다"))
    if pixels.size not in sizes:
        problems.append(_problem("width", "size", "완성본 규격과 다르다"))
    elif layers:
        expected = pixels.copy()
        _layout(expected, layers, contracts, problems)
        if not problems and expected.tobytes() != pixels.tobytes():
            problems.append(_problem("content_base64", "layout", "지정한 문구·로고의 합성 결과와 다르다"))
    return dict(ok=not problems, width=w, height=h, format=fmt, bytes=len(raw), manual_review=not layers, violations=problems)


def render(source, contracts, layers):
    original, _ = decode(source)
    size = _size(layers)
    canvas = Image.new("RGB", size, contracts.get("brand_kit")["colors"]["background"] or "white")
    photo = ImageOps.fit(original, (size[0], size[1] - 350), method=Image.Resampling.LANCZOS)
    canvas.paste(photo, (0, 0 if layers["template_id"].endswith("_a") else 350), photo)
    problems = []
    _layout(canvas, layers, contracts, problems)
    if problems:
        from ..contracts.artifact_types import ContractViolation
        raise ContractViolation(problems)
    return png(canvas)


def _compose(payload, contracts):
    if not contracts.versions()["brand_kit"]["project"]:
        raise CalcError(["프로젝트 브랜드 키트를 먼저 저장한다"])
    raw = render(unpack(payload["content_base64"]), contracts, payload)
    return dict(content_base64=base64.b64encode(raw).decode(), qa=inspect(raw, contracts, payload))


def _qa(payload, contracts):
    return inspect(unpack(payload["content_base64"]), contracts, payload if "template_id" in payload else None)


CALCULATORS = (
    Calculator("image.compose", "1.0.0", "이미지 합성", COMPOSE, record(content_base64=RAW, qa=REPORT), _compose),
    Calculator("image.qa", "1.0.0", "이미지 검사", QA, REPORT, _qa),
)
