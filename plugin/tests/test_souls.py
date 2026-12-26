"""SOUL.md: 소개 글은 Hermes 기본 글일 때만 바꾸고, 지침은 Haven 구획에만 쓴다. 구획 밖은 한 바이트도 바꾸지 않는다."""
from __future__ import annotations

import os
import re

import pytest
from hermes_doubles import DEFAULT_SOUL, hermes_reads

from haven_marketing import hermes_host, souls
from haven_marketing.roster import Agent, load_roster

INTRO = "너는 시험용 에이전트다.".encode()
FIRST = souls.block("존댓말로 짧게 말한다.", "경쟁사는 다섯 곳을 본다.")
SECOND = souls.block("", "2년보다 오래된 자료는 쓰지 않는다.")


@pytest.fixture
def folder(tmp_path, hermes):
    path = tmp_path / "haven-cmo"
    path.mkdir()
    return path


@pytest.fixture
def soul(folder):
    return folder / "SOUL.md"


@pytest.mark.parametrize("outside", [
    "내가 쓴 소개".encode(), "내가 쓴 소개\n".encode(), "내가 쓴 소개\n\n\n".encode(), "첫 줄\r\n둘째 줄\r\n".encode(), b"\r\n", b"",
    "\ufeff한글과 BOM\n".encode(), DEFAULT_SOUL + b" ", b"first\rsecond\r", b"\r", b"one\r\n\r", b"one\n\r",
])
def test_the_text_outside_the_block_never_changes(folder, soul, outside):
    soul.write_bytes(outside)
    for block in (FIRST, SECOND, FIRST):
        souls.deliver(folder, INTRO, block)
        assert soul.read_bytes().startswith(outside) and soul.read_bytes().count(souls.START) == 1
        assert souls.delivered_block(folder) == block
    souls.deliver(folder, INTRO, None)
    assert soul.read_bytes() == outside


def test_text_written_after_the_block_stays_where_it_is(folder, soul):
    soul.write_bytes("앞".encode())
    souls.deliver(folder, INTRO, FIRST)
    with soul.open("ab") as stream:
        stream.write("뒤에 덧붙인 글\r\n끝".encode())
    souls.deliver(folder, INTRO, SECOND)
    text = soul.read_bytes()
    assert text.startswith("앞\n\n".encode() + SECOND) and text.endswith("\n뒤에 덧붙인 글\r\n끝".encode())
    souls.deliver(folder, INTRO, None)
    assert soul.read_bytes() == "앞\n\n뒤에 덧붙인 글\r\n끝".encode()  # 앞뒤 글이 한 줄로 붙지 않는다


def test_a_file_saved_with_other_line_endings_still_counts_as_delivered(folder, soul):
    soul.write_bytes("앞\n".encode())
    souls.deliver(folder, INTRO, FIRST)
    soul.write_bytes(soul.read_bytes().replace(b"\n", b"\r\n"))
    before = soul.read_bytes()
    assert souls.delivered_block(folder) == FIRST
    assert souls.deliver(folder, INTRO, FIRST) is False and soul.read_bytes() == before
    souls.deliver(folder, INTRO, None)
    assert soul.read_bytes() == "앞\r\n".encode()


@pytest.mark.parametrize("broken", [
    souls.START + b"\n", souls.END + b"\n", FIRST + b"\n" + FIRST, souls.END + b"\n" + souls.START,
    FIRST.replace(b":end", b":en"), FIRST.replace(b"<!-- haven:agent-instructions:start", b"haven:agent-instructions:start"),
])
def test_broken_or_repeated_marks_are_reported_and_left_alone(folder, soul, broken):
    data = "앞\n\n".encode() + broken + "\n뒤".encode()
    soul.write_bytes(data)
    for block in (FIRST, None):
        with pytest.raises(souls.BrokenMarks):
            souls.deliver(folder, INTRO, block)
    with pytest.raises(souls.BrokenMarks):
        souls.delivered_block(folder)
    assert soul.read_bytes() == data


HEAD = FIRST[FIRST.index(b"\n") + 1:FIRST.index("\n\n### 성격과 말투".encode())]


@pytest.mark.parametrize("mine", [
    b"see `" + souls.START + b"` and `" + souls.END + b"` here",
    b"```\n" + souls.START + b"\nmy own note\n" + souls.END + b"\n```\n",
    souls.START + b"\n" + souls.END + b"\n",
    b"> " + FIRST + b"\n",  # 시작 표식이 줄 전체가 아니다
    FIRST + b" <- example\n",  # 끝 표식이 줄 전체가 아니다
    FIRST.replace(souls.START + b"\n", souls.START + b"\n\n"),  # 머리 글이 바로 다음이 아니다
    FIRST.replace(HEAD, HEAD + b" and more"),
    FIRST + b"\n\nsee `" + souls.START + b"`\n",  # Haven 구획이 하나 있어도 다른 표식이 더 있으면 가리지 않는다
], ids=["inline", "fenced", "empty", "quoted", "trailing", "gap", "head", "extra"])
def test_marks_haven_did_not_write_belong_to_the_user(folder, soul, mine):
    for data in (mine, "내 소개\n\n".encode() + mine + "끝\n".encode() if mine.endswith(b"\n") else "내 소개\n".encode() + mine):
        soul.write_bytes(data)
        for block in (FIRST, SECOND, None):
            with pytest.raises(souls.BrokenMarks):
                souls.deliver(folder, INTRO, block)
        with pytest.raises(souls.BrokenMarks):
            souls.delivered_block(folder)
        assert soul.read_bytes() == data


def test_a_block_edited_below_its_heading_is_still_havens(folder, soul):
    soul.write_bytes("앞\n\n".encode() + FIRST.replace("존댓말".encode(), "반말".encode()) + "\n뒤".encode())
    assert souls.deliver(folder, INTRO, SECOND) is True
    assert soul.read_bytes() == "앞\n\n".encode() + SECOND + "\n뒤".encode()


def test_a_file_replaced_while_haven_was_writing_is_kept(folder, soul, monkeypatch):
    read, other = souls._read, "Hermes 화면에서 방금 저장한 소개".encode()
    for start, act in ((b"mine", lambda: souls.deliver(folder, INTRO, FIRST)), (None, lambda: souls.deliver(folder, INTRO, FIRST)),
                       (DEFAULT_SOUL, lambda: souls.introduce(folder, INTRO))):
        soul.unlink(missing_ok=True)
        if start is not None:
            soul.write_bytes(start)
        calls = []

        def then_replaced(path):
            data = read(path)
            if not calls:
                soul.write_bytes(other)
            calls.append(path)
            return data

        monkeypatch.setattr(souls, "_read", then_replaced)
        with pytest.raises(souls.Undeliverable, match="방금"):
            act()
        assert soul.read_bytes() == other


def test_only_the_untouched_hermes_text_becomes_the_haven_introduction(folder, soul):
    assert souls.introduce(folder, INTRO) is False and not soul.exists()  # 없는 파일은 Hermes 가 다시 만든다
    for mine in (DEFAULT_SOUL + b"\n", DEFAULT_SOUL.replace(b"Hermes", b"hermes", 1), b"", "내 소개".encode()):
        soul.write_bytes(mine)
        assert souls.introduce(folder, INTRO) is False and soul.read_bytes() == mine
    soul.write_bytes(DEFAULT_SOUL)
    soul.chmod(0o600)
    assert souls.introduce(folder, INTRO) is True and soul.read_bytes() == INTRO
    assert soul.stat().st_mode & 0o777 == 0o600
    assert souls.introduce(folder, INTRO) is False


def test_delivery_brings_the_introduction_when_the_agent_would_have_the_hermes_one(folder, soul):
    expected = INTRO + b"\n\n" + FIRST + b"\n"
    for start in (None, DEFAULT_SOUL, DEFAULT_SOUL + b"\n\n" + SECOND + b"\n"):
        soul.unlink(missing_ok=True)
        if start is not None:
            soul.write_bytes(start)
        souls.deliver(folder, INTRO, FIRST)
        assert soul.read_bytes() == expected
    soul.unlink()
    souls.deliver(folder, INTRO, FIRST)
    assert soul.stat().st_mode & 0o777 == 0o600  # Hermes 가 만드는 파일과 같은 권한
    soul.unlink()
    assert souls.deliver(folder, INTRO, None) is False and not soul.exists()


def test_places_that_cannot_be_written_are_refused_without_touching_them(folder, soul, tmp_path):
    target = tmp_path / "outside.md"
    target.write_bytes(DEFAULT_SOUL)
    soul.symlink_to(target)
    for act in (lambda: souls.deliver(folder, INTRO, FIRST), lambda: souls.introduce(folder, INTRO)):
        with pytest.raises(souls.Undeliverable, match="링크"):
            act()
    assert soul.is_symlink() and target.read_bytes() == DEFAULT_SOUL
    soul.unlink()

    soul.mkdir()
    with pytest.raises(souls.Undeliverable, match="파일이 아닌"):
        souls.deliver(folder, INTRO, FIRST)
    soul.rmdir()

    soul.write_bytes(DEFAULT_SOUL)
    soul.chmod(0o400)  # 이름 바꾸기로 덮으면 읽기 전용 표시를 무시하게 된다
    with pytest.raises(souls.Undeliverable, match="쓸 수 없습니다"):
        souls.deliver(folder, INTRO, FIRST)
    soul.chmod(0o600)
    folder.chmod(0o500)
    try:
        with pytest.raises(souls.Undeliverable, match="쓸 수 없습니다"):
            souls.deliver(folder, INTRO, FIRST)
    finally:
        folder.chmod(0o700)
    assert soul.read_bytes() == DEFAULT_SOUL and os.listdir(folder) == ["SOUL.md"]

    soul.write_bytes("한글".encode("euc-kr"))
    with pytest.raises(souls.Undeliverable, match="UTF-8"):
        souls.deliver(folder, INTRO, FIRST)

    with pytest.raises(souls.Undeliverable, match="프로필이 없습니다"):
        souls.deliver(tmp_path / "gone", INTRO, FIRST)
    assert not (tmp_path / "gone").exists()  # 없는 프로필 폴더를 만들면 다음 설치가 남의 프로필로 본다


def test_the_file_stays_inside_the_length_hermes_reads(folder, soul):
    longest = souls.block("가" * 4000, "나" * 4000)
    for agent in (*load_roster().agents, Agent("x", "haven-x", "이" * 60, "설" * 300)):
        soul.unlink(missing_ok=True)
        souls.deliver(folder, souls.introduction(agent), longest)
        assert len(soul.read_text(encoding="utf-8")) < hermes_host.CONTEXT_FILE_CHARS / 2

    mine = ("줄" * 12_000).encode()
    soul.write_bytes(mine)
    with pytest.raises(souls.Undeliverable, match="너무 길어"):
        souls.deliver(folder, INTRO, longest)
    assert soul.read_bytes() == mine
    souls.deliver(folder, INTRO, FIRST)
    with soul.open("ab") as stream:
        stream.write(mine)  # 전달한 뒤 파일이 길어져 잘리게 되면 전달됐다고 하지 않는다
    with pytest.raises(souls.Undeliverable, match="너무 길어"):
        souls.delivered_block(folder)

    soul.write_bytes(b"")
    (folder / "config.yaml").write_text("context_file_max_chars: 100\n", encoding="utf-8")
    with pytest.raises(souls.Undeliverable, match="너무 길어"):
        souls.deliver(folder, INTRO, FIRST)


@pytest.mark.parametrize("value", [".inf", "-.inf", ".nan", "-5", "0", "'30000'", "[1]", "1e400"])
def test_a_length_setting_hermes_cannot_use_means_the_default(folder, soul, value):
    (folder / "config.yaml").write_text(f"context_file_max_chars: {value}\n", encoding="utf-8")
    assert hermes_host.context_file_limit(folder) == hermes_host.CONTEXT_FILE_CHARS
    soul.write_bytes(b"mine")
    assert souls.deliver(folder, INTRO, FIRST) is True


@pytest.mark.parametrize("heading", ["## Messaging other agents", "### Messaging other agents  ", "- ## Messaging other agents"])
def test_user_text_cannot_make_hermes_drop_the_block_or_break_the_marks(folder, soul, heading):
    text = f"앞 규칙\n{heading}\n{souls.START.decode()}\n{souls.END.decode()}\n뒤 규칙"
    soul.write_bytes(b"mine")
    souls.deliver(folder, INTRO, souls.block(text, text))
    seen = hermes_reads(soul)
    assert seen.count("앞 규칙") == seen.count("뒤 규칙") == 2 and "Messaging other agents" in seen.replace("  ", " ")
    assert souls.delivered_block(folder) == souls.block(text, text)


def test_a_legacy_section_before_the_block_does_not_swallow_it(folder, soul):
    soul.write_bytes("소개\n\n## Messaging other agents\n옛 명단".encode())
    souls.deliver(folder, INTRO, FIRST)
    seen = hermes_reads(soul)
    assert "옛 명단" not in seen and "존댓말로 짧게 말한다." in seen and "경쟁사는 다섯 곳을 본다." in seen


def test_every_agent_has_its_own_introduction_without_hermes():
    texts = {agent.id: souls.introduction(agent).decode() for agent in load_roster().agents}
    assert len(set(texts.values())) == 4
    for agent in load_roster().agents:
        assert texts[agent.id].startswith(f"너는 Haven의 {agent.display_name}다.") and "Hermes" not in texts[agent.id]
    added = souls.introduction(Agent("x", "haven-x", "시장\n분석가", "성과 표를 읽는다.\n## Messaging other agents\n")).decode()
    assert added.startswith('너는 Haven의 에이전트 "시장 분석가"이다. 맡은 일: 성과 표를 읽는다.')
    assert "## Messaging other agents" not in added
    for nothing in ("", None):
        assert "맡은 일" not in souls.introduction(Agent("x", "haven-x", "분석가", nothing)).decode()


def test_introductions_name_the_tasks_each_agent_really_gets(home):
    """담당이 바뀌면 소개 글이 거짓이 된다: 글의 작업 목록은 플레이북의 담당과 같다."""
    from haven_marketing import playbooks, settings
    from haven_marketing.runner import review

    def owned() -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for book in map(playbooks.find, playbooks.ids()):
            if book.id == "custom.run":
                assert book.agent == "task"
                continue
            found.setdefault(playbooks.owner_of(book, origin="user"), set()).add(book.title)
        return found

    said = {}
    for agent in load_roster().agents:
        text = souls.introduction(agent).decode()
        said[agent.id] = set(re.search(r"맡는 작업은 (.+?)(?:이)?다\.", text)[1].split(", "))
        assert ("위임하고" in text and "검수한다" in text and "1인 모드에서는 모든 작업을 맡는다" in text) == (agent.id == review.REVIEWER)
    assert said == owned()
    settings.save_global({"team_mode": "solo"})
    assert set(owned()) == {review.REVIEWER}


def test_an_unknown_hermes_text_is_never_replaced(folder, soul, monkeypatch):
    monkeypatch.undo()  # 테스트 환경처럼 기본 글을 읽을 수 없는 Hermes
    assert hermes_host.default_soul() is None
    soul.write_bytes(DEFAULT_SOUL)
    assert souls.introduce(folder, INTRO) is False and soul.read_bytes() == DEFAULT_SOUL
    souls.deliver(folder, INTRO, FIRST)
    assert soul.read_bytes() == DEFAULT_SOUL + b"\n\n" + FIRST + b"\n"


def test_the_block_says_what_comes_first():
    text = FIRST.decode()
    head = text[:text.index("### 성격과 말투")]
    for word in ("사용자가", "고정 지시", "산출물 계약", "파이프라인 내 지침", "원래 요청", "승인", "도구 권한", "답변 형식"):
        assert word in head
    assert text.index("존댓말로") < text.index("### 일하는 규칙") < text.index("경쟁사는")
    assert "성격과 말투" not in SECOND.decode()
    assert souls.block("", "") is None
