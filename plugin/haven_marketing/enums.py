"""부록의 Enum. 원본은 같은 폴더의 enums.json 하나이고 UI도 그 파일을 읽는다."""
from __future__ import annotations

import json
from pathlib import Path

_SOURCE = json.loads((Path(__file__).with_name("enums.json")).read_text(encoding="utf-8"))
ENUMS: dict[str, tuple[str, ...]] = {name: tuple(values) for name, values in _SOURCE["enums"].items()}
LABELS: dict[str, str] = dict(_SOURCE["labels"])


def values(name: str) -> tuple[str, ...]:
    return ENUMS[name]


def require(name: str, value: object) -> str:
    """값이 그 Enum에 있으면 돌려주고, 없으면 허용 목록과 함께 거부한다."""
    if value not in ENUMS[name]:
        raise ValueError(f"{name} 에 없는 값: {value!r}. 쓸 수 있는 값: {', '.join(ENUMS[name])}")
    return value  # type: ignore[return-value]


def is_gate_type(artifact_type: str) -> bool:
    """승인 게이트가 있는 산출물 유형인가(부록 C.2)."""
    require("artifact_type", artifact_type)
    return artifact_type in ENUMS["gate_artifact_type"]
