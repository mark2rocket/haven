"""플레이북 정의의 모양(부록 C.4·C.5). 정의는 `playbooks/` 가 만들고 실행기(`engine.py`)가 돌린다."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable

from ..contracts import store
from ..state.workspace import Ctx, Tx, Workspace


class StepFailed(Exception):
    """단계의 결정론적 실패(검사 위반). 실행기가 그 입력을 만든 judge 단계의 예산으로 처리한다."""

    def __init__(self, message: str, violations: list[dict] | None = None) -> None:
        super().__init__(message)
        self.violations = violations or []


class Transient(Exception):
    """call 단계의 일시 오류. 실행기가 한 번 다시 부른다."""


@dataclass
class StepContext:
    """단계 함수가 받는 것. 인자와 앞 단계의 출력만 입력으로 본다. 그 밖에 읽는 것은 Step.reads 로 밝힌다."""

    project: str
    run_id: str
    agent: str  # 실행 담당 ID. ctx.agent는 실제 호출자의 프로필이다.
    args: dict
    origin: str
    ctx: Ctx  # 이 단계가 쓰는 줄에 실릴 주체
    outputs: dict[str, dict | None] = field(default_factory=dict)  # 앞 단계의 출력(건너뛴 단계는 None)
    feedback: dict | None = None  # judge: 지난 시도의 위반 내용이나 검토자의 코멘트
    previous: dict | None = None  # 이 단계가 이 실행에서 앞서 낸 출력(다시 도는 단계가 같은 산출물을 잇는 데 쓴다)

    request_origin: dict | None = None
    task: dict | None = None  # 내 작업의 시작 판과 읽을 자료 참조
    _reader: Tx | None = None

    def in_tx(self, tx: Tx) -> StepContext:
        return replace(self, _reader=tx)

    @property
    def workspace(self) -> Workspace | Tx:
        return self._reader or Workspace(self.project)

    @property
    def contracts(self) -> store.ContractSet:
        return store.load(self.project)


@dataclass(frozen=True)
class Step:
    key: str
    type: str  # code | call | judge | gate
    title: str = ""
    skippable: bool = False
    run: Callable[[StepContext], dict] | None = None  # code·call: 출력을 돌려준다
    reads: Callable[[StepContext], object] | None = None  # code·call: 인자·앞 출력 밖에서 읽는 것(입력 해시에 들어간다)
    prompt: str | None = None  # judge: 고정 프롬프트 파일 이름
    inputs: Callable[[StepContext], dict] | None = None  # judge: 에이전트에게 주는 입력
    schema: Callable[[StepContext], dict] | None = None  # judge: 결과의 JSON 스키마
    check: Callable[[StepContext, dict], list[dict]] | None = None  # judge: 스키마 뒤의 계약·품질 검사
    cards: Callable[[StepContext], list[tuple[str, int]]] | None = None  # gate: 승인받을 (산출물, 버전)


# 카탈로그의 args_schema 에서 인자에 다는 표시: 사용자가 화면에서 직접 넣는 값이다(에이전트가 시작하는 실행은 줄 수 없다).
USER_ONLY = "x-haven-user-only"


def user_only_args(schema: object, value: object, where: str = "") -> list[str]:
    """인자 가운데 사용자만 넣을 수 있는 자리에 값이 있는 것들(객체의 속성과 배열의 항목 안쪽까지 본다)."""
    if not isinstance(schema, dict):
        return []
    if schema.get(USER_ONLY):
        return [where or "인자"]
    found: list[str] = []
    if isinstance(value, dict):
        for name, child in value.items():
            found += user_only_args(schema.get("properties", {}).get(name), child, f"{where}.{name}" if where else name)
    elif isinstance(value, list):
        for child in value:
            found += user_only_args(schema.get("items"), child, f"{where}[]")
    return sorted(set(found))


def refuse_user_only(playbook_id: str, schema: dict, args: dict, actor: str) -> str | None:
    """사용자가 아닌 호출자가 사용자 전용 인자를 넣었으면 그 사유. 수와 제목은 글에서 옮기지 않는다(부록 C.5):
    모델이 인자로 넣은 값이 사용자 입력으로 저장되지 않게 한다."""
    reserved = [] if actor == "user" else user_only_args(schema, args)
    if not reserved:
        return None
    return (f"{playbook_id} 의 {', '.join(reserved)} 는 사용자가 화면에서 직접 넣는 값이다. 에이전트는 이 인자를 줄 수 없다: "
            "이 값 없이 시작하거나, 꼭 있어야 하는 값이면 사용자에게 화면에서 실행을 시작해 달라고 안내한다")


@dataclass(frozen=True)
class Requirement:
    """시작 전에 있어야 하는 상위 산출물(부록 C.5)."""

    type: str
    state: str = "approved"  # approved: 승인된 유효 버전 | effective: 유효 버전
    optional: bool = False  # "있으면": 없어도 시작한다


@dataclass(frozen=True)
class Playbook:
    id: str
    version: str
    title: str
    agent: str  # 로스터의 에이전트 ID
    produces: tuple[str, ...]
    requires: tuple[Requirement, ...]
    args_schema: dict
    steps: tuple[Step, ...]
    precheck: Callable[[str, dict], list[str]] | None = None  # 실행을 만들기 전의 인자 검사(프로젝트, 인자) → 시작할 수 없는 사유

    @property
    def has_judge(self) -> bool:
        return any(step.type == "judge" for step in self.steps)

    def step(self, key: str | None) -> Step | None:
        return next((step for step in self.steps if step.key == key), None)

    def after(self, key: str) -> str | None:
        keys = [step.key for step in self.steps]
        position = keys.index(key) + 1
        return keys[position] if position < len(keys) else None

    def judge_before(self, key: str) -> Step | None:
        """그 단계의 입력을 만든 judge: 앞쪽에서 가장 가까운 judge 단계."""
        keys = [step.key for step in self.steps]
        return next((step for step in reversed(self.steps[: keys.index(key)]) if step.type == "judge"), None)

    def redo_judge(self, key: str | None) -> Step | None:
        """CMO 검수의 다시 요청이 돌아갈 판단 단계: 게이트 앞(key) 또는 마지막 단계 뒤(None)에서 가장 가까운 judge."""
        if key is None:
            return next((step for step in reversed(self.steps) if step.type == "judge"), None)
        return self.judge_before(key)
