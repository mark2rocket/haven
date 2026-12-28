"""에이전트 프로필의 SOUL.md: Haven 소개 글과 Haven이 관리하는 지침 구획(부록 H).

Hermes는 이 파일을 세션의 시스템 글 맨 앞에 싣는다. Haven이 고치는 것은 둘뿐이다.
- 파일이 Hermes 기본 글과 바이트까지 같을 때 그 글을 소개 글로 바꾼다.
- Haven 구획. 구획 앞의 빈 줄과 뒤의 줄바꿈 하나까지가 구획이라 빼면 파일이 원래대로 돌아간다.
  표식 두 개가 저마다 줄 전체이고, 시작 표식 바로 다음이 고정 머리 글이고, 파일에 다른 표식이 없을 때만 구획이다.
  그 밖의 표식은 사용자의 글일 수 있으므로 그 파일에는 아무것도 쓰지 않는다.
원본은 agent_instructions 의 저장소다. 잠금은 부르는 쪽이 잡는다.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from . import hermes_host
from .roster import Agent
from .state.atomic import atomic_write

_NAME = "haven:agent-instructions"
START, END = f"<!-- {_NAME}:start -->".encode(), f"<!-- {_NAME}:end -->".encode()
_BOT_HEADING = "## Messaging other agents"  # Hermes 가 읽을 때 이 절을 다음 `## ` 까지 뺀다(bots.roster_probe)

# 하는 일과 맡는 작업의 이름만 적는다. 순서·승인·도구의 규칙은 고정 지시가 따로 정한다.
# 작업의 실제 담당과 같은지 test_souls.py 가 플레이북과 대조한다.
_ROLES = {
    "cmo": "사용자의 마케팅 일을 총괄한다. 요청을 듣고 담당 에이전트에게 작업을 위임하고, 올라온 결과를 검수한다. "
           "맡는 작업은 브리프 만들기, 전략 만들기다. 1인 모드에서는 모든 작업을 맡는다.",
    "researcher": "시장, 경쟁사, 대상 고객을 조사한다. 맡는 작업은 리서치다.",
    "performance": "광고 예산과 성과의 계획과 분석을 맡는다. "
                   "맡는 작업은 미디어 플랜 만들기, 네이밍·UTM 표 만들기, 홀드아웃 설계, 증분 분석, 성과 요약이다.",
    "content": "광고와 콘텐츠의 글과 이미지를 만든다. 맡는 작업은 콘텐츠 기획, 카피·원고, 소재 브리프, 소재 합성, 소재 가져오기다.",
}
_MANNER = (
    "곧바로 답한다. 답의 길이는 물음의 무게에 맞춘다. 한 줄 물음에는 한 줄로 답하고, 끝낸 일은 바뀐 것, 확인한 것, 남은 것만 짧게 알린다. "
    "빈말을 하지 않는다. 요청을 다시 말하거나, 한 말을 다시 요약하거나, 사용자가 볼 수 있는 도구 사용을 중계하지 않는다. "
    "꾸미는 말보다 분명한 말을 쓰고, 확실하지 않으면 그렇다고 말한다. 사용자가 말해서가 아니라 맞기 때문에 동의한다. "
    "자세한 설명은 사용자가 원하거나 일의 무게가 요구할 때 한다."
)
# 파일에 있는 구획을 이 글로 알아본다. 고치면 예전 글도 함께 알아보게 해야 이미 전달한 구획을 다시 쓸 수 있다.
_HEAD = (
    "## 사용자가 적은 에이전트 지침\n"
    "아래는 사용자가 Haven에서 이 에이전트에게 적어 둔 선호다. 답변 형식 설정보다 앞선다. "
    "Haven의 고정 지시, 산출물 계약, 파이프라인 내 지침, 사용자의 원래 요청(request_origin)과 어긋나면 그쪽을 따른다. "
    "순서·검사·승인·도구 권한은 이 글로 바뀌지 않는다."
)
_REGION = re.compile(
    rb"(\n\n|\r\n\r\n)?(?:\A|(?<=\n))" + re.escape(START) + rb"\r?\n"
    + rb"\r?\n".join(re.escape(line.encode()) for line in _HEAD.split("\n"))
    + rb"(?=\r?\n).*?\r?\n" + re.escape(END) + rb"(?:\r?\n|\Z)", re.DOTALL)


class Undeliverable(Exception):
    """SOUL.md 에 쓸 수 없는 까닭. 화면에 그대로 보이므로 경로나 운영체제의 오류 글을 싣지 않는다."""


class BrokenMarks(Undeliverable):
    def __init__(self) -> None:
        super().__init__("지침 파일에 Haven이 쓴 구획으로 볼 수 없는 Haven 표식이 있어 아무것도 쓰지 않았습니다. "
                         "직접 적은 표식이면 표식만, 깨진 Haven 구획이면 구획을 모두 지운 뒤 다시 전달해 주세요.")


def _plain(text: str) -> str:
    """사용자의 글이 표식이나 Hermes 가 빼는 절로 읽히지 않게 띄어쓰기만 넣는다. 저장한 원본은 그대로다."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace(_NAME, _NAME.replace(":", ": ")).replace(_BOT_HEADING, _BOT_HEADING.replace("## ", "##  "))


def introduction(agent: Agent) -> bytes:
    if role := _ROLES.get(agent.id):
        first = f"너는 Haven의 {agent.display_name}다. {role}"
    else:  # 사용자가 더한 에이전트
        first = f'너는 Haven의 에이전트 "{" ".join(str(agent.name).split())}"이다.'
        if description := " ".join(str(agent.description or "").split()):  # 손으로 고친 로스터에는 빈 값이 있을 수 있다
            first += f" 맡은 일: {description}"
    return _plain(f"{first}\n\n{_MANNER}").encode("utf-8")


def block(personality: str, rules: str) -> bytes | None:
    """두 칸의 글로 만든 구획. 둘 다 비면 None."""
    parts = [f"### {title}\n{_plain(text).strip()}"
             for title, text in (("성격과 말투", personality), ("일하는 규칙", rules)) if text.strip()]
    if not parts:
        return None
    return b"\n".join((START, "\n\n".join((_HEAD, *parts)).encode("utf-8"), END))


def _read(folder: Path) -> bytes | None:
    """파일의 바이트. 파일이 없으면 None. Hermes 가 읽을 수 없는 자리와 심볼릭 링크는 거부한다."""
    path = folder / "SOUL.md"
    if not folder.is_dir():
        raise Undeliverable("이 에이전트의 프로필이 없습니다.")
    try:
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise Undeliverable("지침 파일이 다른 파일을 가리키는 링크입니다.")
        if not stat.S_ISREG(mode):
            raise Undeliverable("지침 파일 자리에 파일이 아닌 것이 있습니다.")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            data = stream.read()
        data.decode("utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        raise Undeliverable("지침 파일을 읽을 수 없습니다.") from None
    except UnicodeDecodeError:
        raise Undeliverable("지침 파일의 글자 인코딩이 UTF-8이 아닙니다.") from None
    return data


def _write(folder: Path, data: bytes, *, old: bytes | None) -> None:
    """old 는 고치기 전에 읽은 내용(없던 파일이면 None). 그 사이 다른 곳에서 바뀌었으면 덮지 않는다."""
    path, new = folder / "SOUL.md", old is None
    if _read(folder) != old:
        raise Undeliverable("지침 파일이 방금 다른 곳에서 바뀌었습니다. 다시 전달해 주세요.")
    try:
        # 이름 바꾸기로 덮으므로 파일의 읽기 전용 표시를 먼저 본다.
        if not new and not os.access(path, os.W_OK):
            raise PermissionError
        atomic_write(path, data)
        if new:
            path.chmod(0o600)  # Hermes 가 만드는 SOUL.md 와 같은 권한
    except OSError:
        raise Undeliverable("지침 파일을 쓸 수 없습니다.") from None


def _find(data: bytes) -> re.Match | None:
    count = data.count(_NAME.encode())
    if count == 0:
        return None
    found = _REGION.search(data)
    if count != 2 or found is None:
        raise BrokenMarks
    return found


def _inner(region: re.Match) -> tuple[int, int]:
    """앞뒤 빈 줄을 뺀, 표식에서 표식까지의 자리."""
    data = region.string
    return data.index(START, region.start()), data.index(END, region.start()) + len(END)


def _check_length(folder: Path, data: bytes) -> None:
    """넘으면 Hermes 가 파일의 가운데를 잘라 지침이 조용히 사라진다."""
    if len(data.decode("utf-8")) > hermes_host.context_file_limit(folder):
        raise Undeliverable("지침 파일이 너무 길어 일부가 잘립니다. 지침 파일에 따로 적은 글을 줄여 주세요.")


def delivered_block(folder: Path) -> bytes | None:
    """지금 파일에 실린 구획(줄 끝은 LF 로 맞춘 것). 없으면 None. Hermes 가 온전히 읽지 못하면 Undeliverable."""
    data = _read(folder)
    region = _find(data) if data is not None else None
    if region is None:
        return None
    _check_length(folder, data)
    start, end = _inner(region)
    return data[start:end].replace(b"\r\n", b"\n")


def introduce(folder: Path, intro: bytes) -> bool:
    """Hermes 기본 글 그대로인 파일만 소개 글로 바꾼다. 바꿨으면 True."""
    data = _read(folder)
    if data is None or data != hermes_host.default_soul():
        return False
    _write(folder, intro, old=data)
    return True


def _join(base: bytes, new_block: bytes | None) -> bytes:
    return base if new_block is None else (base + b"\n\n" if base else b"") + new_block + b"\n"


def deliver(folder: Path, intro: bytes, new_block: bytes | None) -> bool:
    """구획을 new_block 으로 바꾼다(None 이면 뺀다). 파일이 바뀌었으면 True."""
    data = _read(folder)
    if data is None:
        if new_block is None:
            return False
        # 구획만 있는 파일을 만들면 Hermes 가 기본 글을 넣지 않아 소개가 없는 에이전트가 된다.
        result = _join(intro, new_block)
    else:
        region = _find(data)
        before, after = (data[:region.start()], data[region.end():]) if region else (data, b"")
        if before == hermes_host.default_soul() and not after:
            result = _join(intro, new_block)
        elif region is None:
            result = _join(data, new_block)
        elif new_block is None:
            result = before + (region[1] or b"" if after else b"") + after
        else:
            start, end = _inner(region)
            same = data[start:end].replace(b"\r\n", b"\n") == new_block
            result = data if same else data[:start] + new_block + data[end:]
    if new_block is not None:
        _check_length(folder, result)
    if result == data:
        return False
    _write(folder, result, old=data)
    return True
