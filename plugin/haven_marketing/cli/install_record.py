"""Haven이 Hermes 설정 파일에 쓴 것의 기록과 되돌리기 (~/.haven/state.json, 부록 A).

원칙
- Hermes의 설정 쓰기 함수는 쓰지 않는다. `.managed` 표식이 있으면 조용히 아무것도 쓰지 않고,
  파일 전체를 다시 써서 바이트가 달라질 수 있기 때문이다. Haven이 직접 읽고 쓴다.
- 처음 쓰기 전에 파일의 원본 바이트와 해시를 기록한다.
- 되돌릴 때 파일이 Haven이 마지막으로 쓴 상태 그대로면 원본 바이트를 그대로 복원한다
  (설치 전과 바이트까지 같다). 그 뒤에 사용자가 고쳤으면 Haven이 쓴 값만 키 단위로 뺀다.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from ..state import layout
from ..state.atomic import atomic_write

SCHEMA_VERSION = 1


class ConfigConflict(Exception):
    """설정 파일의 기존 값이 Haven이 쓰려는 모양과 맞지 않는다."""


@dataclass
class ConfigWrites:
    """한 설정 파일에 넣을 값. 키는 점으로 이은 경로다(예: `plugins.enabled`)."""

    list_adds: dict[str, list[str]] = field(default_factory=dict)  # 목록에 없으면 더한다
    sets: dict[str, Any] = field(default_factory=dict)  # 값을 정한다
    deletes: tuple[str, ...] = ()  # 모델 변경 전용. 지운 비밀 값은 복원 기록에 싣지 않는다.


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _yaml() -> YAML:
    # 주석·순서·따옴표를 보존하는 왕복 모드. 들여쓰기는 Hermes 자신의 설정 쓰기와 맞춘다
    # (hermes_yaml.roundtrip_yaml). 그래야 키 단위로 고칠 때 줄이 덜 바뀐다.
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.allow_unicode = True
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


# Hermes는 설정을 YAML 1.1 규칙으로 읽는다. 따옴표 없는 이런 글자는 불리언이 된다.
_YAML11_BOOLEAN_WORDS = frozenset({"y", "n", "yes", "no", "on", "off", "true", "false"})


def _as_yaml_value(value: Any) -> Any:
    if isinstance(value, str) and value.lower() in _YAML11_BOOLEAN_WORDS:
        return DoubleQuotedScalarString(value)
    return value


def _load(data: bytes) -> CommentedMap:
    document = _yaml().load(data.decode("utf-8")) if data.strip() else None
    if document is None:
        return CommentedMap()
    if not isinstance(document, CommentedMap):
        raise ConfigConflict("설정 파일의 최상위가 매핑이 아니다")
    return document


def _dump(path: Path, document: CommentedMap) -> bytes:
    """문서를 YAML 바이트로 만든다. 다시 읽어 같은 값이 아니면 거부한다.
    왕복 쓰기가 주석 처리 때문에 다른 값으로 읽히는 YAML을 낸 사례가 있어서다."""
    buffer = io.StringIO()
    _yaml().dump(document, buffer)
    data = buffer.getvalue().encode("utf-8")
    if _load(data) != document:
        raise ConfigConflict(f"{path} 를 다시 쓰면 값이 달라져서 쓰지 않았다. 파일을 직접 고친다.")
    return data


def _find(document: CommentedMap, dotted: str) -> tuple[Any, str] | None:
    """`a.b.c` 의 부모 매핑과 마지막 키. 중간 경로가 없으면 None."""
    *parents, leaf = dotted.split(".")
    node: Any = document
    for key in parents:
        if not isinstance(node, CommentedMap) or key not in node:
            return None
        node = node[key]
    if not isinstance(node, CommentedMap):
        return None
    return node, leaf


def _ensure_parent(document: CommentedMap, dotted: str, created: list[str]) -> tuple[CommentedMap, str]:
    *parents, leaf = dotted.split(".")
    node = document
    walked: list[str] = []
    for key in parents:
        walked.append(key)
        if key not in node or node[key] is None:
            node[key] = CommentedMap()
            created.append(".".join(walked))
        if not isinstance(node[key], CommentedMap):
            raise ConfigConflict(f"`{'.'.join(walked)}` 가 매핑이 아니다")
        node = node[key]
    return node, leaf


def plan_writes(path: Path, writes: ConfigWrites) -> tuple[bytes | None, dict]:
    """파일을 건드리지 않고, 쓸 내용과 "실제로 바뀔 것"의 기록을 만든다. 바뀔 게 없으면 내용은 None 이다."""
    original = path.read_bytes() if path.exists() else b""
    document = _load(original)
    applied: dict = {"list_adds": {}, "sets": {}, "containers_created": []}
    created: list[str] = applied["containers_created"]

    for dotted, items in writes.list_adds.items():
        parent, leaf = _ensure_parent(document, dotted, created)
        if leaf not in parent or parent[leaf] is None:
            parent[leaf] = CommentedSeq()
            created.append(dotted)
        if not isinstance(parent[leaf], list):
            raise ConfigConflict(f"`{dotted}` 가 목록이 아니다")
        added = [item for item in items if item not in parent[leaf]]
        parent[leaf].extend(_as_yaml_value(item) for item in added)
        if added:
            applied["list_adds"][dotted] = added

    for dotted, value in writes.sets.items():
        parent, leaf = _ensure_parent(document, dotted, created)
        had_previous = leaf in parent
        previous = parent[leaf] if had_previous else None
        if had_previous and previous == value:
            continue
        parent[leaf] = _as_yaml_value(value)
        applied["sets"][dotted] = {"value": value, "had_previous": had_previous, "previous": previous}

    removed = False
    for dotted in writes.deletes:
        found = _find(document, dotted)
        if found and found[1] in found[0]:
            del found[0][found[1]]
            removed = True

    if not (applied["list_adds"] or applied["sets"] or removed):
        applied["containers_created"] = []
        return None, applied
    return _dump(path, document), applied


def _commit(path: Path, data: bytes | None, writes: ConfigWrites) -> None:
    if data is not None:
        atomic_write(path, data)
        _verify_written(path, writes)


def apply_writes(path: Path, writes: ConfigWrites) -> dict:
    """설정 파일에 값을 넣고, 실제로 바꾼 것만 담은 기록을 돌려준다. 바뀐 게 없으면 파일을 건드리지 않는다."""
    data, applied = plan_writes(path, writes)
    _commit(path, data, writes)
    return applied


def _verify_written(path: Path, writes: ConfigWrites) -> None:
    """쓴 뒤 다시 읽어 값이 실제로 들어갔는지 확인한다."""
    document = _load(path.read_bytes())
    for dotted in writes.deletes:
        found = _find(document, dotted)
        if found and found[1] in found[0]:
            raise ConfigConflict(f"`{dotted}` 값이 남았다")
    for dotted, items in writes.list_adds.items():
        found = _find(document, dotted)
        current = found[0].get(found[1]) if found else None
        missing = [item for item in items if not isinstance(current, list) or item not in current]
        if missing:
            raise ConfigConflict(f"`{dotted}` 에 값이 들어가지 않았다: {missing}")
    for dotted, value in writes.sets.items():
        found = _find(document, dotted)
        if not found or found[0].get(found[1]) != value:
            raise ConfigConflict(f"`{dotted}` 값이 들어가지 않았다")


def revert_writes(path: Path, applied: dict) -> list[str]:
    """Haven이 쓴 값만 뺀다. 사용자가 그 뒤 바꾼 값은 두고 그 키 목록을 돌려준다."""
    document = _load(path.read_bytes())
    kept: list[str] = []

    for dotted, items in applied.get("list_adds", {}).items():
        found = _find(document, dotted)
        current = found[0].get(found[1]) if found else None
        if not isinstance(current, list):
            continue
        for item in items:
            if item in current:
                current.remove(item)

    for dotted, entry in applied.get("sets", {}).items():
        found = _find(document, dotted)
        if not found or found[1] not in found[0]:
            continue
        parent, leaf = found
        if parent[leaf] != entry["value"]:
            kept.append(dotted)
        elif entry["had_previous"]:
            parent[leaf] = entry["previous"]
        else:
            del parent[leaf]

    # Haven이 만든 빈 그릇만 지운다. 깊은 것부터.
    for dotted in sorted(applied.get("containers_created", []), key=lambda key: -key.count(".")):
        found = _find(document, dotted)
        if found and found[1] in found[0] and found[0][found[1]] in ({}, [], None):
            del found[0][found[1]]

    atomic_write(path, _dump(path, document))
    return kept


# --- state.json -----------------------------------------------------------------


def load_state() -> dict | None:
    path = layout.state_file()
    if not path.exists():
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"읽을 수 없는 state.json 버전: {state.get('schema_version')}")
    return state


def save_state(state: dict) -> None:
    atomic_write(layout.state_file(), (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def clear_state() -> None:
    layout.state_file().unlink(missing_ok=True)


def new_state(plugin_version: str, hermes_root: Path) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "plugin_version": plugin_version,
        "hermes_root": str(hermes_root),
        "root_config": None,
        "profiles": {},
    }


def write_root_config(state: dict, config_path: Path, writes: ConfigWrites) -> None:
    """사용자 소유의 루트 설정 파일에 쓰고 state.json 에 기록한다. 여러 번 불러도 원본 기록은 처음 것을 지킨다.

    기록을 먼저 저장하고 그 다음에 파일을 쓴다. 도중에 끊겨도 state.json 에 원본과 "바꿀 것"이 남아
    uninstall 이 되돌릴 수 있다(파일이 아직 원본이면 되돌릴 것이 없을 뿐이다)."""
    record = state.get("root_config")
    before = config_path.read_bytes() if config_path.exists() else None
    if record is None:
        record = {
            "path": str(config_path),
            "existed": before is not None,
            "before_sha256": sha256(before) if before is not None else None,
            "original_base64": base64.b64encode(before).decode("ascii") if before is not None else None,
            "after_sha256": None,
            "list_adds": {},
            "sets": {},
            "containers_created": [],
        }
        untouched_since_haven = True
    else:
        # 지난번 Haven이 쓴 뒤로 사용자가 고쳤으면 원본 바이트 복원은 더 이상 맞지 않는다.
        # 파일이 아직 원본 그대로인 것(지난번에 기록만 하고 쓰기 전에 끊김)은 고친 것이 아니다.
        untouched_since_haven = before is not None and sha256(before) in (
            record["after_sha256"],
            record["before_sha256"],
        )

    data, applied = plan_writes(config_path, writes)

    for dotted, items in applied["list_adds"].items():
        merged = record["list_adds"].setdefault(dotted, [])
        merged.extend(item for item in items if item not in merged)
    for dotted, entry in applied["sets"].items():
        first = record["sets"].get(dotted)
        record["sets"][dotted] = {**entry, **({k: first[k] for k in ("had_previous", "previous")} if first else {})}
    for dotted in applied["containers_created"]:
        if dotted not in record["containers_created"]:
            record["containers_created"].append(dotted)

    after = data if data is not None else before
    record["after_sha256"] = sha256(after) if (after is not None and untouched_since_haven) else None
    state["root_config"] = record
    save_state(state)
    _commit(config_path, data, writes)


def restore_root_config(state: dict) -> dict:
    """루트 설정 파일을 되돌린다. 결과: {"result": restored|merged|unchanged|missing, "kept": [...]}"""
    record = state.get("root_config")
    if record is None:
        return {"result": "unchanged", "kept": []}
    path = Path(record["path"])
    if not path.exists():
        return {"result": "missing", "kept": []}
    current = path.read_bytes()
    if record["existed"] and sha256(current) == record["before_sha256"]:
        return {"result": "restored", "kept": []}  # 기록만 하고 쓰기 전에 끊긴 경우: 이미 원본이다
    if record["after_sha256"] is not None and sha256(current) == record["after_sha256"]:
        if record["existed"]:
            atomic_write(path, base64.b64decode(record["original_base64"]))
        else:
            path.unlink()
        return {"result": "restored", "kept": []}
    return {"result": "merged", "kept": revert_writes(path, record)}
