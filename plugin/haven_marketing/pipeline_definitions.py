"""설치 기본 묶음과 사용자 정의의 판 관리. 설정 잠금 안에서만 바꾼다."""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

from . import playbooks
from .runner.playbook import Playbook, Requirement
from .state import layout, lock
from .state.atomic import atomic_write
from .state.workspace import StateError, guard_path, read_regular

MAX_NAME = 40
MAX_DESCRIPTION = 200
MAX_PLAYBOOKS = 13
_CUSTOM = re.compile(r"custom-[0-9a-f]{56}")


@dataclass(frozen=True)
class Pipeline:
    name: str
    description: str
    status: str
    playbooks: tuple[str, ...]
    request: str | None
    revision: int = 1
    archived: bool = False
    view: str | None = None


DEFINITIONS = {
    "planning": Pipeline("기획", "브리프와 전략을 세우고 콘텐츠를 기획합니다.", "있음",
                         ("brief.create", "strategy.build", "content.plan"), "기획을 위해 브리프부터 시작해 주세요."),
    "research": Pipeline("리서치", "경쟁사와 대상 고객을 조사해 사실·추론·미확인을 나눠 정리합니다.", "있음",
                         ("research.run",), "경쟁사와 대상 고객을 조사해 주세요."),
    "media": Pipeline("미디어믹스", "매체 예산을 배분하고 홀드아웃 실험과 추적 표를 준비합니다.", "있음",
                      ("mix.plan", "lift.design", "tracking.build"), "미디어 플랜부터 만들어 주세요."),
    "production": Pipeline("컨텐츠 제작", "카피와 소재 브리프를 쓰고 소재를 합성하거나 가져옵니다.", "있음",
                           ("copy.write", "creative.brief", "asset.compose", "asset.import"), "카피 작성부터 시작해 주세요."),
    "analysis": Pipeline("분석", "성과를 요약하고 증분 효과를 분석합니다.", "있음",
                         ("perf.summarize", "lift.analyze"), "가져온 성과 자료를 요약해 주세요."),
    "dashboard": Pipeline("대시보드", "가져온 성과 자료의 합계와 추이를 봅니다.", "있음", (), None, view="performance"),
}


class Conflict(StateError):
    def __init__(self, revision: int):
        super().__init__(f"정의가 {revision}판으로 바뀌었습니다. 다시 읽어 주세요.")
        self.revision = revision


def writable(path: Path) -> bool:
    guard_path(path)
    directory = next(parent for parent in path.parents if parent.exists())
    return os.access(directory, os.W_OK | os.X_OK) and (not path.exists() or os.access(path, os.W_OK))


def _path(key: str) -> Path:
    if not isinstance(key, str) or not _CUSTOM.fullmatch(key):
        raise StateError("없는 파이프라인")
    return layout.custom_pipelines_dir() / f"{key}.json"


def can_write(key: str | None = None) -> bool:
    if key is not None:
        return key not in DEFINITIONS and writable(_path(key))
    directory = layout.custom_pipelines_dir()
    guard_path(directory)
    parent = next(d for d in (directory, *directory.parents) if d.exists())
    return parent.is_dir() and os.access(parent, os.W_OK | os.X_OK)


def keys() -> list[str]:
    directory = layout.custom_pipelines_dir()
    guard_path(directory)
    return [*DEFINITIONS, *sorted(p.stem for p in directory.glob("*.json") if _CUSTOM.fullmatch(p.stem))]


def single_line(value: object, limit: int, label: str) -> str:
    if isinstance(value, str):
        value = unicodedata.normalize("NFC", value)
    if (not isinstance(value, str) or len(value) > limit
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value)):
        raise ValueError(f"{label}은 한 줄 {limit}자 이내로 적어 주세요.")
    return value.strip()


def valid_name(name: object) -> str:
    name = single_line(name, MAX_NAME, "이름")
    if not name or any(c in name for c in "「」『』〈〉《》<>＜＞｢｣"):
        raise ValueError("이름을 꺾쇠 없이 적어 주세요.")
    return name


def _valid_member(key: object) -> bool:
    from . import custom_tasks

    return isinstance(key, str) and key != "custom.run" and bool(playbooks.find(key) or custom_tasks.member_task(key))


def member(key: str) -> tuple[Playbook, str | None]:
    """정의에는 참조만 남긴다. 표시할 때 현재 작업을 못 읽어도 다른 구성원은 그대로 쓴다."""
    from . import custom_tasks

    task_id = custom_tasks.member_task(key)
    if not task_id:
        return playbooks.find(key), None
    book = playbooks.find("custom.run")
    try:
        task = custom_tasks.get(task_id, history=False)
    except StateError:
        return replace(book, title="쓸 수 없는 내 작업", agent=""), "읽을 수 없음"
    requires = tuple(Requirement(kind, state="effective") for kind in task["reads"])
    return (replace(book, title=task["name"], agent=task["agent"], requires=requires),
            "보관됨" if task["archived"] else None)


def recommended(keys: tuple[str, ...]) -> list[Playbook]:
    return [book for book, reason in map(member, keys) if not reason]


def _fields(name, description, members, archived=False) -> dict:
    name = valid_name(name)
    description = single_line(description, MAX_DESCRIPTION, "설명")
    if (not isinstance(members, list) or not 1 <= len(members) <= MAX_PLAYBOOKS
            or any(not _valid_member(k) for k in members)
            or len(set(members)) != len(members)):
        raise ValueError(f"기존 작업을 중복 없이 1~{MAX_PLAYBOOKS}개 골라 주세요.")
    if type(archived) is not bool:
        raise ValueError("보관 여부를 확인해 주세요.")
    return dict(name=name, description=description, playbooks=members, archived=archived)


def _read(key: str) -> dict:
    path = _path(key)
    try:
        guard_path(path)
        path.stat()
        data = json.loads(read_regular(path))
        if (set(data) != {"request_hash", "versions"} or not re.fullmatch("[0-9a-f]{64}", data["request_hash"])
                or not isinstance(data["versions"], list) or not data["versions"]):
            raise ValueError
        for row in data["versions"]:
            if row != _fields(row["name"], row["description"], row["playbooks"], row["archived"]):
                raise ValueError
        return data
    except FileNotFoundError:
        raise StateError("없는 파이프라인") from None
    except (OSError, StateError, ValueError, KeyError, TypeError, RecursionError):
        raise StateError("파이프라인 정의를 읽지 못했습니다.") from None


def definition(key: str, revision: int | None = None) -> Pipeline:
    if key in DEFINITIONS:
        if revision not in (None, 1):
            raise StateError("없는 정의 판")
        return DEFINITIONS[key]
    rows = _read(key)["versions"]
    if revision is None:
        revision = len(rows)
    if not 1 <= revision <= len(rows):
        raise StateError("없는 정의 판")
    row = rows[revision - 1]
    members = tuple(row["playbooks"])
    first = next((book for book, reason in map(member, members) if not reason), None)
    request = None
    if not row["archived"] and first and first.id != "lift.design":
        request = f"「{row['name']}」 파이프라인으로 {first.title}부터 시작해 주세요."
    return Pipeline(row["name"], row["description"], "있음", members, request, revision, row["archived"])


def available() -> dict[str, Pipeline]:
    result = {}
    for key in keys():
        try:
            result[key] = definition(key)
        except StateError:
            continue
    return result


def _write(key: str, data: dict, row: dict, *, copying: bool = False):
    previous = data["versions"][-1]["playbooks"] if data["versions"] else ()
    if any(member(k)[1] for k in row["playbooks"] if k not in previous):
        if copying:
            raise ValueError("원본 파이프라인에서 쓸 수 없는 내 작업을 뺀 뒤 복사해 주세요.")
        raise ValueError("보관했거나 읽을 수 없는 내 작업은 새로 담을 수 없습니다.")
    if not row["archived"] and any(k != key and not pipe.archived and pipe.name == row["name"]
                                   for k, pipe in available().items()):
        raise StateError("이미 쓰는 파이프라인 이름입니다.")
    path = _path(key)
    if not can_write(key):
        raise StateError("파이프라인 정의가 읽기 전용입니다.")
    data["versions"].append(row)
    atomic_write(path, (json.dumps(data, ensure_ascii=False) + "\n").encode())


def creation_key(body: dict, prefix: str) -> tuple[str, str]:
    token = body.get("request_key")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", token):
        raise ValueError("만들기 요청 키를 확인해 주세요.")
    # 같은 키는 항상 같은 파일이다. 원본이 바뀌거나 파일이 깨져도 재전송으로 새 파일을 만들지 않는다.
    key = prefix + hashlib.sha256(token.encode()).hexdigest()[:56]
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return key, digest


def create(body: dict) -> str:
    key, digest = creation_key(body, "custom-")
    with lock.locked(layout.config_dir()):
        path = _path(key)
        guard_path(path)
        if path.exists():
            if _read(key)["request_hash"] != digest:
                raise StateError("이미 다른 요청에 쓴 만들기 키입니다.")
            return key
        if set(body) == {"request_key", "name", "copy_from"} and isinstance(body["copy_from"], str):
            source = definition(body["copy_from"])
            if not source.playbooks:
                raise StateError("작업이 없는 파이프라인은 복사할 수 없습니다.")
            row = _fields(body["name"], source.description, list(source.playbooks))
        elif set(body) == {"request_key", "name", "description", "playbooks"}:
            row = _fields(body["name"], body["description"], body["playbooks"])
        else:
            raise ValueError("복사할 원본 또는 설명과 작업 목록을 보내 주세요.")
        _write(key, {"request_hash": digest, "versions": []}, row, copying="copy_from" in body)
    return key


def change(key: str, body: dict, *, archive: bool | None = None):
    if key in DEFINITIONS:
        raise StateError("기본 파이프라인은 바꿀 수 없습니다.")
    expected = {"base_revision"}
    if archive is None:
        expected.update(("name", "description", "playbooks"))
    if set(body) != expected or type(body["base_revision"]) is not int:
        raise ValueError("기준 판과 변경 항목을 확인해 주세요.")
    with lock.locked(layout.config_dir()):
        data = _read(key)
        rows = data["versions"]
        if body["base_revision"] != len(rows):
            raise Conflict(len(rows))
        last = rows[-1]
        if last["archived"] != (archive is False):
            raise StateError("보관 상태를 확인해 주세요.")
        if archive is None:
            row = _fields(body["name"], body["description"], body["playbooks"])
        else:
            row = {**last, "archived": archive}
        _write(key, data, row)


def select(playbook_id: str, name: str | None) -> str | None:
    """실행 생성 잠금 안에서만 이름을 푼다. 생략하면 사용자 정의는 조회하지 않는다."""
    if name is None:
        return next((k for k, pipe in DEFINITIONS.items() if playbook_id in pipe.playbooks), None)
    if isinstance(name, str):
        name = unicodedata.normalize("NFC", name.strip())
    pipes = available()
    choices = [p.name for p in pipes.values() if not p.archived and playbook_id in p.playbooks]
    matches = [(k, p) for k, p in pipes.items() if p.name == name]
    active = [(k, p) for k, p in matches if not p.archived]
    if not matches:
        reason = "해당 파이프라인이 없거나 정의를 읽을 수 없습니다."
    elif not active:
        reason = "보관된 파이프라인입니다."
    elif len(active) > 1:
        reason = "같은 이름의 파이프라인이 여럿입니다."
    elif playbook_id not in active[0][1].playbooks:
        reason = "이 작업이 들어 있지 않은 파이프라인입니다."
    else:
        return active[0][0]
    if not choices:
        raise StateError("이 작업은 파이프라인 이름을 빼고 다시 요청해 주세요.")
    raise StateError(f"{reason} 쓸 수 있는 이름은 {', '.join(choices)}입니다.")


def attribution(key: str | None) -> dict:
    """기록이 없으면 셋 다 비우고, 기록은 있는데 정의를 읽지 못하면 pipeline_unreadable만 true로 둔다."""
    try:
        pipe = definition(key) if key else None
    except StateError:
        pipe = None
    return {"pipeline_name": pipe.name if pipe else None, "pipeline_archived": pipe.archived if pipe else None,
            "pipeline_unreadable": bool(key) and pipe is None}
