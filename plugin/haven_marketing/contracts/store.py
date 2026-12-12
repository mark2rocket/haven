"""계약 파일 읽기·병합·검증(부록 E).

전역 계약은 ~/.haven/config/contracts/ 에 있고, 파일이 없으면 배포된 기본값(defaults/)을 쓴다.
프로젝트 파일(workspaces/<slug>/contracts/)은 전역을 키 단위로 덮어쓴다: 객체는 키마다 합치고,
값이 null 이면 그 키를 지우고, 그 밖(배열·문자열·수)은 통째로 바꾼다.
어휘는 코드가 키인 객체라서 프로젝트가 한 값만 더하거나 뺄 수 있다.
"""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from .. import enums
from ..state import hashing, layout
from . import rules

GLOBAL, PROJECT = "global", "project"

# 계약 이름 → 둘 수 있는 범위(부록 E 표).
SCOPES: dict[str, tuple[str, ...]] = {
    "brief": (GLOBAL,),
    "channel_vocab": (GLOBAL, PROJECT),
    "naming_rules": (GLOBAL, PROJECT),
    "utm_rules": (GLOBAL, PROJECT),
    "evidence_rules": (GLOBAL,),
    "brand_kit": (PROJECT,),
}
_PACKAGE = Path(__file__).resolve().parent


class ContractError(Exception):
    """계약 파일이 스키마에 맞지 않거나 허용되지 않는 범위다. problems 는 사람이 읽는 사유 목록."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def file_name(name: str) -> str:
    enums.require("contract_name", name)
    return "brief.schema.json" if name == "brief" else f"{name}.json"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def default(name: str) -> dict:
    return _read(_PACKAGE / "defaults" / file_name(name))


def schema(name: str) -> dict:
    """그 계약 파일의 JSON 스키마."""
    enums.require("contract_name", name)
    return _read(_PACKAGE / "schemas" / f"{name}.schema.json")


def path(name: str, scope: str, project: str | None = None) -> Path:
    enums.require("contract_scope", scope)
    if scope not in SCOPES[name]:
        allowed = " + ".join("전역" if item == GLOBAL else "프로젝트" for item in SCOPES[name])
        raise ContractError([f"{name} 계약은 {allowed} 범위에만 둔다"])
    if scope == GLOBAL:
        return layout.global_contracts_dir() / file_name(name)
    if project is None:
        raise ContractError(["프로젝트 범위에는 프로젝트를 지정한다"])
    return layout.project_contracts_dir(layout.check_id(project, "프로젝트")) / file_name(name)


def read_layer(name: str, scope: str, project: str | None = None) -> dict | None:
    """그 범위에 사용자가 둔 파일. 없으면 None."""
    if scope not in SCOPES[name] or (scope == PROJECT and project is None):
        return None
    file = path(name, scope, project)
    return _read(file) if file.is_file() else None


def merge(base: dict, override: dict) -> dict:
    """키 단위 덮어쓰기. 객체는 재귀로 합치고 null 은 키를 지운다."""
    merged = dict(base)
    for key, value in override.items():
        if value is None:
            merged.pop(key, None)
        elif isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def validate(name: str, content: object) -> None:
    """계약 내용(병합된 결과)이 스키마와 글자 규칙에 맞는지. 아니면 ContractError."""
    validator = jsonschema.Draft202012Validator(schema(name))
    problems = [
        f"{'/' + '/'.join(str(part) for part in error.absolute_path) if error.absolute_path else '/'}: {error.message}"
        for error in sorted(validator.iter_errors(content), key=lambda error: list(map(str, error.absolute_path)))
    ]
    if not problems and name == "brief":
        try:
            jsonschema.Draft202012Validator.check_schema(content)
        except jsonschema.SchemaError as error:
            problems.append(f"브리프 스키마가 올바른 JSON 스키마가 아니다: {error.message}")
    if not problems and name == "naming_rules":
        problems += rules.naming_rules_problems(content)
    if not problems and name == "utm_rules":
        problems += rules.utm_rules_problems(content)
    if not problems and name == "brand_kit":
        from ..calc.copy import ban_forms
        if any(not ban_forms(word) for word in content["banned_words"]):
            problems.append("금지어에는 글자나 숫자가 있어야 한다")
    if problems:
        raise ContractError(problems)


class ContractSet:
    """한 프로젝트(또는 전역만)에 지금 적용되는 계약들."""

    def __init__(self, project: str | None = None) -> None:
        self.project = project
        self._effective: dict[str, dict] = {}

    def get(self, name: str) -> dict:
        """병합된 계약. `version` 키는 마지막에 덮어쓴 파일의 것이라 의미가 없다. 버전은 versions() 로 본다."""
        if name not in self._effective:
            base = read_layer(name, GLOBAL) or default(name)
            effective = merge(base, read_layer(name, PROJECT, self.project) or {})
            if name in ("evidence_rules", "brand_kit", "naming_rules"):
                validate(name, effective)
            self._effective[name] = effective
        return self._effective[name]

    def versions(self) -> dict[str, dict]:
        """data.json 의 contract_versions: 계약 이름 → {global, project}. 그 범위에 파일이 없으면 null,
        다만 전역 파일이 없을 때는 배포 기본값의 버전이다."""
        result = {}
        for name in enums.values("contract_name"):
            project_layer = read_layer(name, PROJECT, self.project)
            global_version = (read_layer(name, GLOBAL) or default(name))["version"] if GLOBAL in SCOPES[name] else None
            result[name] = {GLOBAL: global_version, PROJECT: project_layer["version"] if project_layer else None}
        return result

    def has(self, ref: str) -> bool:
        """어휘 참조 `<계약 이름>#<JSON 포인터>` 가 지금 계약에 있는가."""
        name, _, pointer = ref.partition("#")
        try:
            hashing.resolve(self.get(name), pointer)
        except hashing.PointerMissing:
            return False
        return True

    def codes(self, name: str, pointer: str) -> list[str]:
        """그 자리(코드가 키인 객체)의 허용 코드 목록. 자리가 없으면 빈 목록."""
        try:
            table = hashing.resolve(self.get(name), pointer)
        except hashing.PointerMissing:
            return []
        return sorted(table) if isinstance(table, dict) else []


def load(project: str | None = None) -> ContractSet:
    return ContractSet(project)


def ref(name: str, *tokens: str) -> str:
    """어휘 참조를 만든다: ref("channel_vocab", "channels", "meta") → channel_vocab#/channels/meta."""
    return f"{name}#" + "".join("/" + hashing.pointer_escape(token) for token in tokens)
