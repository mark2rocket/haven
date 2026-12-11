# 참고 레포

> [haven-mvp-prd.md](haven-mvp-prd.md) §2가 꼽은 참고 레포 4개의 고정 커밋, 라이선스, 무엇을 참고했는지를 적는다.
> "가져오는 것 / 가져오지 않는 것"의 원본은 PRD §2의 표다. 여기는 그 표의 근거(커밋, 라이선스 파일, 읽은 문서)를 기록한다.
> 커밋과 라이선스는 2026-12-11에 각 레포의 클론에서 `git rev-parse HEAD`와 `LICENSE`·`NOTICE` 파일로 확인했다.

## 1. 레포별 기록

| 레포 | 실사 커밋 | 라이선스 | 코드 복사 |
|---|---|---|---|
| [nousresearch/hermes-agent](https://github.com/nousresearch/hermes-agent) | `dd6cb1279e2c969f7e2328f40ef848e742f077f7` (main, 2026-12-11) | MIT (`LICENSE`: Copyright (c) 2025 Nous Research) | 없음. 설치해서 쓴다 |
| [rlaope/oh-my-hermes](https://github.com/rlaope/oh-my-hermes) | `66f2550abe87cce6255d433c76b4a616488cc1f3` | MIT (`LICENSE`: Copyright (c) 2026 oh-my-hermes contributors) | 없음 |
| [with-hide/hide](https://github.com/with-hide/hide) | `67ad5de41612cfb2af7a476277264177e7e96f84` | FSL-1.1-ALv2 (`LICENSE`, `NOTICE`) | **금지** |
| [n8n-io/nod](https://github.com/n8n-io/nod) | `09171d9063d7e1c6d530103eb4aaccb1c1e27588` | Apache-2.0 (`LICENSE`, `NOTICE`) | 없음 |

### hermes-agent

- **두 커밋을 구분한다.** 위의 `dd6cb127`은 PRD를 쓸 때 읽은 main 커밋(실사 기준)이다. Haven이 **설치·고정하는** 것은 릴리스 v1.0.2, 커밋 `750c82d8c6ea29fe0d431cd71d4baef86692eb64`이고 그 값의 원본은 [`scripts/hermes-pin.env`](../scripts/hermes-pin.env)다([m0-findings.md](m0-findings.md) §5.1). `dd6cb127`은 v1.0.2보다 245커밋 앞선 릴리스되지 않은 커밋이다.
- 참고한 것: 플러그인 표면(도구·훅·CLI 명령·대시보드 API·데스크톱 슬롯), 프로필, 칸반과 디스패처, 세션 저장소, 스킬 로더, 예약 실행, 제어 소켓과 1회용 티켓.
- Haven 코드가 기대는 Hermes 내부 심볼의 목록은 [m0-findings.md](m0-findings.md) §3 "남는 위험"에 있고, 닿는 코드는 `plugin/haven_marketing/hermes_host.py` 한 파일이다.
- 코어는 고치지 않는다(무포크). `pyproject`의 버전은 항상 `0.0.0`이라 버전은 커밋으로 고정한다.

### oh-my-hermes

- 참고한 것(구조만): 독립형 플러그인 + `skills.external_dirs` 스킬 등록 + 프로필 구성, `setup / update / doctor` 명령, 설치할 때 쓴 설정을 기록해 되돌리는 제거, `requires_hermes` 검사, Hermes 대상 야간 호환성 매트릭스.
- 가져오지 않은 것: 데스크톱 브리지 방식(PRD §3.2).

### hide

- 라이선스 사실(`NOTICE`): 1.1.1 다음 릴리스부터 FSL-1.1-ALv2이고, 1.1.1까지의 릴리스는 Apache-2.0이다. 각 릴리스는 게시 2년 뒤 Apache-2.0이 된다. `hide-vt/`와 `hide-holder/`의 일부 파일은 Herdr에서 온 것으로 Apache-2.0을 유지한다. FSL은 경쟁 용도(Competing Use)가 아닌 사용만 허용한다.
- **코드는 가져오지 않는다.** 이유는 경쟁 용도 조항을 피하기 위해서다(PRD §0.2-3, §2). 개념만 참고한다.
- 개념의 출처로 확인한 문서(레포 안 경로):
  - `docs/status-model.md`: 에이전트 상태를 한 단어가 아닌 다섯 축(요구·활동·완료·읽음·소유)으로 본다.
  - `docs/status-model/quiet-row-and-sources.md`: 네 그룹.
  - `docs/status-model/read-axis.md`: 읽음 축, 완료와 멈춤의 구분, "볼 것".
  - `docs/status-model/ownership.md`: 소유(위임된 작업).
  - `docs/adr/0030-conductor-missions.md`: 지휘자 미션(계획과 작업자).
- PRD §2가 꼽은 개념 가운데 "정체 경고를 부모 에이전트에 먼저 보내는 순서", "코멘트 묶음 전송", "결정·규칙 메모리 카드"는 이 문서를 쓰면서 출처 문서의 위치를 다시 확인하지 못했다. 그 기능을 만드는 노드(m2의 정체 카드 등)가 참고한 문서를 여기에 더한다.

### nod

- 라이선스 사실(`NOTICE`): 본체는 Apache-2.0. `src/providers/local-speech/phonemizer-worker.ts`는 GPL-3.0-or-later다.
- 참고한 것(패턴만): 재시작 때 실행 중이던 쓰기를 `uncertain`으로 두고 재실행하지 않기, 실행 직전 리비전 재확인, 채팅 안 인라인 승인 카드, 가짜 앱 기반 시나리오 평가 하네스.
- TypeScript + Postgres라 코드 재사용이 없다. Haven의 인자 해시·근거 해시는 nod의 것이 아니라 자체 설계다(부록 D).

## 2. 이전 빌드 (참고 레포 4개와 별개)

이전 빌드 `mkt-agent`(브랜치 `feat/mvp`, `haven_marketing/`)는 읽기 전용 참고다. 모듈별 재사용 판정은 [implementation-plan.md](implementation-plan.md) §3과 [m0-findings.md](m0-findings.md) §6에 있다.

M1 코어(`state/`, `contracts/`, `approvals/`)가 읽은 파일과 쓴 방식:

| 읽은 파일 | 참고한 것 | 코드 |
|---|---|---|
| `gate/model.py`의 `canonical` | 키 정렬·공백 없는 JSON으로 해시하는 방식 | 부록 D에 맞춰 새로 썼다(NFC, 수의 자릿수 규칙은 이전 빌드에 없다) |
| `tracking/names.py`, `playbooks/plan/naming.py` | 이름 토큰에 구분자·빈 값·허용 밖 글자를 금지하는 규칙 | 부록 E의 계약 형식(토큰 순서, 코드 표)으로 새로 썼다 |
| `schemas/brief.schema.json`, `schemas/naming.schema.json`, `schemas/tracking-table.schema.json` | 브리프 필드, UTM 다섯 파라미터와 랜딩·최종 주소 열 | 부록 E의 항목으로 새로 썼다 |

M1 코어는 네 참고 레포의 코드를 읽지 않았다. 이 문서를 쓰려고 각 레포의 `LICENSE`·`NOTICE`와 위에 적은 Hide 문서의 머리 부분만 읽었다.

## 3. 이 문서를 고치는 때

- 참고 레포의 새 커밋을 읽고 설계에 반영했을 때: 그 커밋과 읽은 문서를 더한다.
- Hermes 고정 버전을 올릴 때: `scripts/hermes-pin.env`가 원본이고 여기에는 그 사실만 맞춘다.
- Hide의 문서를 새로 참고했을 때: 레포 안 경로를 "개념의 출처로 확인한 문서"에 더한다. 코드는 어떤 경우에도 옮기지 않는다.
