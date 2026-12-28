# Haven MVP PRD v2.1 — 부록: 상태·데이터·인터페이스 계약

> [haven-mvp-prd.md](haven-mvp-prd.md)의 짝 문서. Enum, 상태 전이, 파일 구조, 해시 규격, 계산 공식의 원본이다.
> **잠금 (M1, 2026-12-11)**: 이 문서의 Enum, 파일 경로(A절), 버전·승인 전이 표(C.2, C.3), 계약의 이름·범위(E절), 이벤트 `type`(F절), 로그 줄과 `action`(J절)은 코드와 묶여 있다. Enum의 원본 파일은 `plugin/haven_marketing/enums.json` 하나이고 플러그인과 UI가 함께 읽는다. `plugin/tests/test_appendix_lock.py`와 `plugin/tests/test_state_tables.py`가 이 문서를 읽어 코드와 대조하므로 한쪽만 바꾸면 `scripts/check.sh`가 실패한다. 바꿀 때는 이 문서를 먼저 고치고 같은 커밋에서 코드를 맞춘다.
> **잠금 추가 (M1 실행기, 2026-12-12)**: 실행 전이 표·원인·사유 Enum·재시도 예산(C.4), 플레이북 목록(C.5), REST 경로(F절의 "M1 경로와 페이로드" 표), 계산기 목록(L절)도 같은 방식으로 묶였다(`test_appendix_lock.py`, `test_rest_api.py`, `test_calc.py`). 미확정이던 2건은 실제 Hermes에서 확인해 확정했다(`scripts/e2e-kanban.sh`): ① 사유 없는 `blocked`(Hermes가 포기한 카드)는 실행을 `interrupted`로 옮긴다(C.1, C.4의 끊김 판정). ② 채팅의 프로젝트 축은 `ThreadLink`다(B절).
> **잠금 추가 (M2 코어, 2026-12-12)**: REST 경로(F절의 "M2 경로와 페이로드" 표, `test_rest_api.py`·`test_rest_m2.py`), 정체 임계치(C.1, `test_stall.py`), 증거 사건 Enum(`test_appendix_lock.py`)과 대조 규칙(L절, `test_evidence.py`·`test_calc.py`)이 같은 방식으로 묶였다. 정체 판정과 재시도(C.1), 리서치 도구의 권한·차단(K절)은 실제 Hermes에서 확인했다(`scripts/e2e-research.sh`: 모델과 브라우저는 대역). 내장 브라우저가 실제 Chromium으로 공개 페이지(`example.com`)를 읽고, 이름이 이 컴퓨터의 주소로 이어진 페이지는 읽지 않는 것은 `scripts/e2e-chromium.sh`가 본다(macOS, 바깥 샌드박스 안). 에이전트 관리(B절)는 `test_agents.py`와 `scripts/e2e-agents.sh`(실제 Hermes: 떠 있는 게이트웨이에 더하기·복제·끄기, uninstall의 되돌리기)가 본다.
> **M4 검사**는 `test_rest_api.py`에서 경로를, `test_content.py`·`test_copy_qa.py`·`test_assets.py`와 `evals/content.json`에서 고정 목록과 산출물·계산기를 대조한다.
> **문장으로만 정해진 것**: C.1의 문장(동작은 단위 테스트와 `scripts/e2e-kanban.sh`·`scripts/e2e-research.sh`가 본다), I절의 내보내기 열(동작 테스트만 있다), K절(동작 테스트만 있다)는 표를 읽어 대조하는 테스트가 없다. 만드는 노드가 같은 방식으로 묶는다.
> "M0 확인"이 붙은 항목은 Hermes 동작에 의존하므로 PoC 결과로 확정한다([implementation-plan.md](implementation-plan.md)의 M0 체크리스트).

## A. 파일 구조와 원본 규칙

```text
~/.haven/
├── runtime/                         # Path A 전용 Hermes 홈 (HERMES_HOME)
├── state.json                       # Haven이 Hermes에 쓴 설정 기록 (제거 시 복원용)
├── config/
│   ├── roster.yaml                  # 에이전트 정의 → Hermes 프로필 생성 원본 (사용자가 더하거나 끈 에이전트 포함, B절)
│   ├── settings.json                # 전역 설정 (운용 방식·답변 형식 H절, 정체 임계치 C.1)
│   ├── pipelines/<pipeline_id>.json # 내 지침 판 이력 (C.4)
│   ├── custom-tasks/<task_id>.json        # 내 작업 정의 판 이력 (C.4)
│   ├── custom-pipelines/<pipeline_id>.json # 내 파이프라인 정의 판 이력 (C.4)
│   ├── agent-instructions/<agent_id>.json # 에이전트 내 지침 판 이력 (H절). 처음 저장할 때 생긴다
│   ├── connectors.json              # 연동의 상태와 실행 파일·끝점, 도메인 목록
│   ├── access.json                  # 권한표 (에이전트 × 연동 × 수준)
│   └── contracts/                   # 전역 계약 (E절)
├── agent-deliveries/<agent_id>.json # 내 지침을 SOUL.md에 쓴 기록 (H절). 지워도 지침은 그대로다
├── folders/                        # 위치별 프로젝트 폴더 목록과 사본 해시·상태 (F절)
├── db/haven.sqlite                  # 인덱스. 아래 파일들에서 재생성 가능
├── app/                             # Haven 앱(셸) 자체 데이터: 웹 캐시·로그·크래시 덤프, 연결 방식과 업데이트 설정(shell.json). 지워도 다시 생긴다
├── plugin/                          # Path A: 앱에 든 플러그인(배포 묶음)을 복사해 둔 자리. 런타임이 여기를 잇는다
├── sample.json                      # 샘플 프로젝트를 넣었다(seeded) 또는 넣지 않기로 했다(skipped)는 표식
├── seed/                            # 설치가 샘플 프로젝트를 만드는 자리(workspaces/·db/ 와 같은 모양에 표식 .haven-seed). 설치 절차만 쓰고 자기가 만든 것을 치운다
└── workspaces/<project_slug>/
    ├── project.json                 # 메타 + 프로젝트 설정 덮어쓰기
    ├── contracts/                   # 프로젝트 계약 (E절)
    ├── artifacts/<type>/<artifact_id>/v<n>/   # data.json · view.md · 첨부(이미지 등)
    ├── sources/<source_id>.png     # 메타데이터를 제거한 소재 원본. ID는 PNG의 SHA-256
    ├── evidence/<evidence_id>/      # snapshot.html · text.txt · meta.json 또는 원본 CSV
    ├── runs/<run_id>/               # steps/<step_key>.json (단계 출력), instruction.txt (적용한 지침 원문이 있을 때)
    ├── exports/                     # CSV · HTML
    └── state_log.jsonl              # 추가 전용. 상태 변화의 원본 (J절)
```

- **내용의 원본은 파일**이다. `data.json`이 원본이고 `view.md`는 거기서 생성하는 읽기 전용 파일이다.
- **상태의 원본은 `state_log.jsonl`**이다. 버전 상태 변경, 읽음, 근거 낡음, 승인 결정, 실행과 단계의 상태, 태스크·스레드 연결이 모두 한 줄씩 기록된다. DB는 파일과 이 로그를 재생해 다시 만든다(`doctor --reindex`): 상태를 담는 표(Project, Artifact, ArtifactVersion, Evidence, Approval, ThreadLink, Run, StepResult, TaskExtra)는 이 로그만으로 다시 만들고, 내용에서 뽑는 표(Claim, Assumption)는 그 표를 만드는 노드가 파일에서 다시 채운다. 복원되지 않는 상태는 없어야 한다. 실행의 인자는 생성 줄에 실리고, 단계의 출력(내용)은 `runs/<run_id>/steps/<step_key>.json` 파일이다.
- 소재 이미지는 `artifacts/asset/<creative_code>/v<n>/`에 둔다. 소재 1개가 산출물 1개다.
- 모든 `data.json`은 `schema_version`, `playbook_version`, `contract_versions{}`를 가진다.
- 쓰기는 임시 파일에 쓴 뒤 이름 변경으로 한다. 버전 폴더는 임시 폴더에 다 쓴 뒤 `v<n>`으로 이름을 바꾼다.
- 폴더 이름이 되는 ID(`project_slug`, `artifact_id`, `evidence_id`, `run_id`)는 영문 소문자·숫자로 시작하고 소문자·숫자·`_`·`-`만 쓰며 64자 이내다.
- Path B에서도 Haven 데이터는 `~/.haven`에 둔다. Hermes 홈에는 플러그인·프로필·설정만 쓴다.
- **시작 진단(Path A)**. 앱은 실패할 때만 `runtime/haven-start.jsonl`에 설치·샘플·모델·키 시험·게이트웨이 단계, 오류 종류, 확인 가능한 설치 세부 단계·종료 코드·HTTP 상태·제어 오류만 기록한다. 권한은 600이며 다음 줄을 추가하면 64 KiB를 넘을 때 기존 기록을 비운다. 공급자 응답, 주소, 입력값, 명령 출력은 기록하지 않는다. 기록할 수 없어도 재시도와 샘플 건너뛰기는 가능하다.
- **AI 계정(Path A)**. 루트의 `.managed` 내용이 `haven`이고 같은 홈의 설치 기록이 있어야 설정을 바꾼다. 루트와 로스터의 Haven 프로필(기본 4개)의 `config.yaml`에 `model.provider`와 `model.default`(모델 이름)를 쓴다. 계정·기본 모델 변경은 에이전트별 선택을 포함해 꺼진 프로필까지 모두 덮어쓰고 앱이 게이트웨이를 다시 시작한다. 설치·업데이트 때 묶음을 자동 적용하지 않는다. Path B는 Hermes가 관리한다.
  - 구독은 `desktop/src/signin.js`의 순서·표시명·인증 호스트를 쓰며 Hermes 목록의 `device_code`만 허용한다. `hermes haven model --begin <id>`가 시작 전에 `state.json`의 `model_logins` 배열에 공급자 ID만 기록한다. Hermes가 루트 `auth.json`에 저장하고 프로필이 상속한다. 세션의 사용자 코드는 화면에만, 계정은 가린 형태로만 표시한다. 이메일이 없으면 `account: null`이다.
  - 앱은 주소·모델·키를 각각 환경 변수 `HAVEN_MODEL_BASE_URL`, `HAVEN_MODEL_NAME`, `HAVEN_MODEL_API_KEY`로 넘긴다. CLI에서 직접 준 `--base-url`과 `--model`이 있으면 그 값이 우선한다.
  - 구독 명령 `hermes haven model --provider <id>`는 `openai-codex`, `nous`, `xai-oauth`, `minimax-oauth` 중 하나를 공급자로 쓰고 `model.base_url`과 `model.api_key`를 지운다. 모델 목록은 부록 F의 `GET /model-options`를 거쳐 Hermes `/api/model/options`와 같은 생성기에서, 추천은 `/api/model/recommended-default?provider=<id>`에서 받는다. 선택 결과의 `verified`는 선택한 공급자에서 답을 받은 경우 `call`, 전용 시험 호출 어댑터가 없는 MiniMax에서 로그인만 확인한 경우 `status`다. 시험 실패 시 저장하지 않는다.
  - 키는 `hermes haven model`에 세 값을 모두 준다. 주소 프리셋은 `desktop/src/key-presets.json`이 원본이다. 앱과 플러그인은 같은 OpenAI 호환 `GET /models` 조회를 쓴다(앱의 연결 전 조회는 `hermes haven model --key-models`로 환경 변수의 주소·키를 받는다). `POST /chat/completions`로 모델과 메시지 하나만 보내 확인한다(CLI만 `--no-check` 가능). 저장 값은 `model.provider=custom`, `model.base_url`, `model.default`, `model.api_key`다. 키는 해당 설정과 Hermes의 `backups/config/config.yaml.*` 사본에 남는다(권한 600). 서명된 빌드가 생기면 키체인으로 옮긴다.
  - 에이전트별 변경은 `hermes haven model --assign '{"cmo":"모델명"}'` 또는 부록 F의 `PUT /team-models`로 한다. 설치 잠금 안에서 대상·프로필 소유와 루트와의 연결 일치를 확인하고, 현재 목록에 있는 서로 다른 선택 모델마다 시험 호출한다. MiniMax도 에이전트별 변경은 실제 응답이 필요하다. 전부 성공해야 지정한 프로필의 `model.default`만 쓰고 쓰기 실패 시 원래 바이트로 복구한다. 계정·주소·키·시험 생략 옵션은 받지 않는다. 재시작 없이 **새 대화와 새 작업자**에 반영된다. 진행 중인 작업과 이어 쓰는 대화는 이전 모델을 쓸 수 있다.
  - `--status` JSON의 `method`는 `subscription | key | none`, `provider`는 공급자 ID 또는 null이다. 기존 `managed`, `model`, `base_url`, `has_key`를 유지하며 `has_key`는 키에만 참이다. 앱은 구독의 실제 로그인 상태도 다시 확인한다.
  - 앱의 구독 상태 조회는 로그인이 확인되면 `verified: "status"`, 로그아웃이 확인되면 `method: "none"`이다. 목록 오류·3초 내 미응답·해당 항목이나 로그인 여부 누락 시 `method: "subscription"`을 유지하고 `verified: "unconfirmed"`, `account: null`을 반환한다. 이때 완료 요약과 홈에 확인 불가를 표시하며 AI 계정 메뉴에서 다시 확인할 수 있다. 설정 파일에는 쓰지 않는다.
  - 상태 명령이 실패하거나 응답을 읽지 못하거나 구독 공급자를 모르면 앱 안에서만 `method: null`, `provider: null`, `name: "AI 계정"`, `model: null`, `account: null`, `verified: "unconfirmed"`로 표시한다. 미연결로 간주해 다시 묻지 않는다. CLI 응답과 저장 형식은 그대로다.
  - 취소·거부·만료·오류 때 세션을 닫고 실제 로그인 상태를 다시 조회한다. 이번에 생긴 연결만 끊고 `--cancel-login <id>`로 해당 공급자의 인증 정보와 시작 기록을 정리한다. 시도 전부터 있던 로그인과 기존 모델 설정은 유지한다.
  - `--disconnect`와 제거는 모델 연결 필드와 설정 사본의 키를 지운다. 전환 때도 이전 키와 구독을 정리한다. 앱은 연결된 구독을 Hermes의 DELETE로 끊고 CLI는 같은 `clear_provider_auth`로 설치 기록의 공급자만 정리한다. 다른 인증 항목과 `auth.json` 자체는 보존한다. Nous는 Hermes 로그아웃 절차로 루트 아래 `shared/nous_auth.json`도 지우고 삭제를 확인한다. 승인 뒤 모델을 고르기 전에도 제거할 수 있다.
- **샘플 프로젝트**(슬러그 `sample`): `hermes haven setup`이 처음 한 번 만든다(`--no-sample`로 끈다. 샘플만 넣는 명령은 `hermes haven sample`이다. `workspaces/sample`이 이미 있으면, 넣어 둔 샘플이든 사람이 만든 같은 이름의 프로젝트든 건드리지 않는다). 자료는 `samples/project/sample.json`(지어낸 브랜드)과 `samples/imports/`의 더미 CSV이고, 배포 묶음에서는 플러그인 폴더 안 `samples/`에 둔다. 손으로 쓴 파일이 아니라 실제 실행기가 그 자료를 judge 단계의 답 자리에 넣어 돌린 결과다: 브리프·추적 표·전략(승인), 리서치·콘텐츠 기획(완료·안 읽음), 미디어 플랜(승인 대기). `project.json`의 `sample: true`가 표시다.
  - 샘플의 가상 수치와 주장은 본문이나 해당 항목의 근거에 ‘가정 · 확실성 낮음’으로 표시한다. 리서치와 미디어 플랜의 원문 대조(L2)는 함께 배포한 글이나 CSV와 값이 일치한다는 뜻이다. 실제 시장이나 광고 성과를 확인한 것은 아니다.
  - **샘플의 줄은 전부 `actor=system`, `origin=sample`이다**(J절). 승인 줄도 그렇다: 뒤의 플레이북이 승인된 상위를 요구해서 설치 절차가 승인한다. "결정은 사람만 한다"(C.3)의 유일한 예외이고, 만드는 동안에만 열린다. 다 만들면 `sample.seeded` 줄을 남기고, 그 뒤로는 샘플 프로젝트에서도 사람만 결정한다. 샘플의 승인은 사람의 확인을 뜻하지 않는다: 카드의 `decided_by`와 버전의 `approved_by`가 `system`이고(F절) 화면은 "샘플(설치가 넣음)"으로 보인다. 갓 만든 샘플의 로그에 사람의 줄(`actor=user`)은 없고, 사람 확인 등급(L3)의 증거도 없다. 리서치 증거는 함께 배포한 글이라 `via`가 없다.
  - **만드는 자리는 `~/.haven/seed/`다.** 그 안에서 한 벌을 다 만든 뒤 이름 바꾸기 한 번으로 `workspaces/sample`로 옮긴다. 도중에 끊기면(강제 종료 포함) `workspaces/`에는 아무것도 생기지 않고, 다음 `setup`이 앞의 설치가 `seed/`에 남긴 것을 치우고 처음부터 다시 만든다(`seed/` 폴더의 잠금으로 한 번에 하나만 만든다).
  - **`seed/`에서 치우는 것은 설치 절차가 만든 것뿐이다.** 만들기 전에 표식 파일 `seed/.haven-seed`를 먼저 쓴다(다 쓴 파일을 그 이름으로 걸어 새로 만든다. 그 이름으로 무엇이 있으면 따라가 덮어쓰지 않는다). 치우는 것은 표식이 있을 때 `seed/workspaces/sample/` 폴더, `seed/db/`의 `haven.sqlite`와 SQLite의 보조 파일(`haven.sqlite-wal`, `-shm`, `-journal`), 비게 된 그 두 폴더, 표식뿐이다(프로젝트 폴더 안의 링크는 링크만 지운다. 표식은 맨 끝에 지워, 치우다가 끊겨도 남은 것이 설치의 것임을 다음 실행이 알아본다). 그 자리의 다른 파일은 그대로 둔다. 다음 가운데 하나라도 해당하면 누가 만든 것인지 알 수 없으므로 아무것도 건드리지 않고 샘플 만들기를 멈춘다(사유를 알린다. 두 폴더를 다 본 뒤에 판정하고, 하나라도 있으면 지우기를 시작하지 않는다): `seed/`가 링크이거나 폴더가 아니다. 표식 이름으로 놓인 것이 설치가 쓴 보통 파일이 아니다(링크는 진짜 표식을 가리켜도 표식이 아니다. 폴더, 내용이 다른 파일도 아니다). 표식 없이 `seed/workspaces`나 `seed/db`가 있다. 그 둘이 링크이거나, 안에 위에 적은 것 말고 다른 것(다른 프로젝트 폴더, `haven.sqlite-backup` 같은 파일)이 있다.
  - **옮기기**: 인덱스의 쓰기 트랜잭션 안에서 `workspaces/sample`이 없는 것을 확인하고 옮긴다(프로젝트를 만드는 쓰기와 겹치지 않는다). 만드는 동안 사람이 그 이름의 프로젝트를 만들었으면 옮기지 않고, 그 프로젝트의 파일과 인덱스 행을 건드리지 않는다. 지워진 같은 이름 프로젝트의 인덱스 행은 옮겨졌을 때만 지운다. 그 이름이 차지된 것이 아닌 까닭으로 옮기지 못하면 오류다(`setup`이 실패로 끝난다).
  - **넣었다는 표식**: 다 만들어 옮긴 뒤에 `~/.haven/sample.json`에 `{"state": "seeded"}`를 쓴다. 표식이 있으면 `setup`도 `hermes haven sample`도 샘플을 다시 만들지 않는다: 표식이 있는데 `workspaces/sample`이 없으면 사용자가 지운 것이다. 끊기거나 만들지 못한 설치에는 표식이 없어 다음에 다시 만든다(옮긴 직후 표식을 쓰기 전에 끊겼으면 다음 실행이 표식만 채운다). 사용자가 샘플 없이 쓰기로 하면 `hermes haven sample --skip`이 `{"state": "skipped"}`를 쓰고, 그 뒤로는 만들지 않는다.
  - 샘플 자료가 검사를 통과하지 못하면 `setup`은 그 사유를 알리고 끝나며(설치는 된 것이다) 샘플은 없는 채로 남는다.
  - **Haven 앱(Path A)에서는 샘플이 준비와 따로다.** 준비 스크립트는 샘플을 넣지 않고(`setup --no-sample`), 전용 런타임의 준비가 끝났다는 것은 설치 기록(`state.json`)과 잠금 표식(`runtime/.managed`) 둘이 있다는 뜻이다. 앱은 표식도 `workspaces/sample`도 없을 때 켤 때마다 한 번 `hermes haven sample`을 돌린다(`scripts/hermes-sample.sh`. 게이트웨이는 내리지 않는다). 만들지 못하면 사유를 화면에 알리고 샘플 없이 연다: "계속"이면 다음에 켤 때 한 번 더 해 보고, "샘플 없이 계속"이면 건너뜀 표식을 쓴다. `hermes haven sample`은 만들지 못하면 사유 한 줄과 종료 코드 1을 낸다. 사용자의 Hermes에 붙을 때(Path B)는 앱이 샘플을 넣지 않는다(사용자가 돌리는 `setup`이 넣는다).
- 설치 기록(`state.json`)은 계정에 하나다. 한 계정에 Path A와 Path B를 함께 설치하는 것은 MVP에서 지원하지 않는다. 기록이 다른 Hermes 홈의 것이면 `setup`·`uninstall`은 아무것도 바꾸지 않고 거부한다.
- **배포 묶음**: `scripts/build-plugin.sh <폴더>`가 플러그인 폴더에 `profiles/`·`skills/`·`samples/`를 넣어 혼자 설 수 있는 폴더를 만든다(테스트·캐시 제외. 내용 해시를 `.haven-plugin-build`에 적는다). Haven 앱(Path A)과 `hermes plugins install`(Path B)이 같은 묶음을 쓴다. Path A에서는 `scripts/haven-bootstrap.sh`가 앱 안의 묶음을 `~/.haven/plugin/`으로 복사해 그 복사본을 런타임에 잇는다(앱 묶음 안을 이으면 Python 캐시가 묶음을 바꾸고, 앱을 옮기면 연결이 끊긴다). 복사는 `scripts/hermes-plugin-copy.sh`가 한다: 그 자리에 이미 있는 것은 Haven이 복사해 둔 것일 때만 바꾼다. 그렇다고 보는 조건은 링크가 아닌 실제 폴더이고, 그 안의 `.haven-plugin-build`가 링크가 아닌 보통 파일이며(링크는 끊어진 것도, 진짜 표식을 가리키는 것도 표식이 아니다), 내용이 16진수 64자리 한 줄인 것이다. 하나라도 아니면 아무것도 건드리지 않고 멈춘다. 새 복사본은 새로 만든 폴더(`plugin.XXXXXX`)에 만들어 표식이 루트에 있는지 확인한 뒤 옮기고, 끊긴 복사가 남긴 그 폴더는 지우지 않는다. `build-plugin.sh`의 출력 폴더도 같은 판정을 쓴다. 앱은 열 때 앱에 든 묶음의 해시가 복사본과 다르면 게이트웨이를 내리고 준비 스크립트를 다시 돌린다(앱 갱신 뒤 첫 실행).
- **앱 셸의 선택**(`app/shell.json`): `{"mode": "managed"}`(Haven 전용 Hermes) 또는 `{"mode": "attach", "hermesHome": "<절대 경로>"}`(사용자의 Hermes). 처음 실행 때 정한다: 이 계정에 `~/.hermes/config.yaml`이 있으면 "기존 Hermes에 연결"을 함께 보이고, 없으면 전용 설치만 보인다. `modelLater: true`는 모델 연결을 나중으로 미룬 표시다. 전용 설치의 첫 준비에서만 `teamPending: true`를 두고 운용 방식을 저장하면 지운다. 실제 운용 방식은 H절에서만 읽는다. 환경 변수 `HAVEN_ATTACH_HERMES_HOME`으로 준 연결은 그 실행에만 쓰고 기억하지 않는다.
- **앱 업데이트**(`app/shell.json`의 `updates` 객체): `enabled`(시작할 때 확인, 기본 `true`), `lastCheckedAt`(마지막 자동 확인 시도 시각, Unix 밀리초), `skippedVersion`(건너뛴 버전, `X.Y.Z`)을 연결 방식과 따로 보존한다. 확인 주소는 `https://api.github.com/repos/mark2rocket/haven/releases/latest` 하나다. 리디렉션을 따르지 않고 요청 시작부터 본문을 다 읽기까지 5초, 최대 256 KiB로 제한한다. 앱과 릴리스 빌드는 `vX.Y.Z`만 인정한다. 각 자리는 0 또는 선행 0이 없는 15자리 이하의 양의 정수다. 앱은 공개된 정식 릴리스만 비교한다. 기본 브라우저로 여는 곳은 `https://github.com/mark2rocket/haven/releases/` 아래의 릴리스 페이지로 제한하며, 주소를 신뢰할 수 없으면 같은 경로의 `latest`를 쓴다.
- **로그인 자동 시작**(macOS): 켜면 `~/Library/LaunchAgents/com.haven.desktop.login.plist`(로그인 때 `open -g -j -a <Haven.app>`)를 쓰고 끄면 지운다. `launchctl`은 부르지 않으므로 다음 로그인부터 통한다. 기본은 꺼짐이다.
- `~/.haven` 밖에 Haven 앱이 쓰는 자리: `~/Library/Preferences/com.haven.desktop.plist` (macOS가 앱마다 두는 환경설정 파일), 자동 시작을 켰을 때의 `~/Library/LaunchAgents/com.haven.desktop.login.plist`. 앱(Path A)을 지우기 전에 앱 묶음의 `Contents/Resources/haven/scripts/haven-uninstall.sh`를 돌리면(실제 계정에서는 `HAVEN_ALLOW_REAL_HOME=1`을 붙인다: 스크립트들은 그 표시 없이는 격리 HOME 밖에서 돌지 않는다) 게이트웨이를 내리고 `hermes haven uninstall`을 한 뒤 이 두 파일을 지운다(`~/.haven`의 워크스페이스·설정·런타임은 남기며 AI 계정은 위 절차대로 정리한다). Hermes 설치기가 `HERMES_HOME` 밖에 쓰는 경로는 PRD §2.2의 알려진 한계에 있다.
- **제거 절차**: `hermes haven uninstall`은 Haven이 Hermes에 쓴 것(기본 프로필 4개와 사용자가 더한 에이전트의 프로필, 설정 값)을 `state.json` 기록대로 되돌린다. 프로필 기록의 `created`는 만들기 전에 적으므로 "만드는 중"까지만 뜻한다. 만드는 명령이 성공하면 그 폴더의 식별자(장치, inode, 생성 시각)를 기록의 `directory`에 남기고, `setup`과 `uninstall`은 지금 폴더가 그 식별자와 같을 때만 그 프로필을 구성하거나 지운다. 식별자가 다르거나(같은 이름의 다른 폴더로 바뀜) 기록에 식별자가 없으면(만들다 실패, 식별자를 남기기 전 버전의 기록) Haven이 만든 폴더임을 확인할 수 없으므로 넘겨받지도 지우지도 않는다: `setup`은 아무것도 쓰기 전에 충돌로 멈추고 `uninstall`은 그 프로필을 남기고 보존했다고 알린다. 그런 프로필은 사용자가 직접 지우거나 이름을 바꾼 뒤 다시 `setup`한다. 앱 제거는 여기에 `~/Library/Preferences/com.haven.desktop.plist` 삭제를 더한다(구현은 M5). **Hermes가 스스로 남기는 기록은 Haven이 지우지 않는다**(Haven이 쓴 것이 아니다). 고정판에서 제거 뒤에 남는 것은 셋이다: `config.yaml`의 `gateway.multiplex_profiles: true` 한 줄(프로필이 둘 이상이 된 뒤의 첫 게이트웨이 기동에서 Hermes가 스스로 적는다. Haven이 프로필을 만들어서 생기는 일이고, 프로필이 하나로 돌아가면 동작에 영향이 없다), `profiles/.deleted/<지운 프로필 이름>`(Hermes의 프로필 삭제 표식), `cron/.jobs.lock`·`cron/.tick.lock`(0바이트 잠금 파일). 그래서 한 번도 Haven을 깔지 않았던 Hermes에서는 제거 뒤의 `config.yaml`이 설치 전과 그 한 줄만큼 다르다. `hermes plugins install --enable`이 적은 플러그인 켬 표시는 `hermes plugins remove`가 지운다(`scripts/e2e-path-b.sh`가 이 목록 밖의 차이가 없음을 본다).

- 기본 프로필은 `haven-cmo`, `haven-researcher`, `haven-performance`, `haven-content`다. 원본은 `profiles/roster.yaml`이다. 사용자 로스터에 기본 ID가 빠지면 `hermes haven doctor`가 빠진 ID를 표시한다.

## B. 데이터 모델 (SQLite 인덱스)

- **Project**: `id`, `slug`, `name`, `status(active|paused|archived)`, `market`, `currency`, `timezone`, `created_at`, `sample(seeding|seeded)`(설치가 만든 샘플 프로젝트만 값이 있고 그 밖은 null. 만들기 시작한 줄에서 seeding, 다 만든 줄에서 seeded가 된다: A절·J절)
  - MVP에서 `id`는 `slug`(폴더 이름)와 같고 바꿀 수 없다. 메타의 원본은 `project.json`이고 인덱스 행은 로그의 `project.*` 줄로 만든다.
- **Artifact**: `id`, `project_id`, `type`, `title`, `effective_version`, `archived(bool)`, `origin_kind(generated|imported)`, `created_at`
  - `type`: `brief | research | strategy | media_plan | incrementality | performance_summary | content_plan | copy | creative_brief | asset | naming_table | utm_table | custom_result`
- **ArtifactVersion**: `artifact_id`, `version`, `status`(C.2), `stale(bool)`, `stale_reason[]`(사유 목록, C.2), `content_hash`, `deps_hash_map`, `vocab_refs[]`(E절의 어휘 참조), `number_scales`(저장할 때의 자릿수 선언, D절), `run_id`, `approved_by`(승인한 줄의 actor. 승인된 적 없으면 null), `read_at(nullable)`, `created_at`
- **Claim**: `id`, `artifact_id`, `version`, `kind(fact|inference|open)`, `text`, `quote`, `evidence_ids[]`, `fact_ids[]`
- **Evidence**: `id`, `project_id`, `source_type(web_url|local_file|calc|user_input)`, `source_uri`, `via(aside|ego|builtin|null)`, `sensitive(bool)`, `captured_at`, `snapshot_path`, `content_hash`, `level(L0|L1|L2|L3)`, `title`
  - 인덱스 행은 로그의 `evidence.*` 줄로 만든다(M2). 내용은 `evidence/<evidence_id>/`의 파일이다: `text.txt`(대조하는 글), `snapshot.html`(원문. 로그인 세션으로 읽은 증거에는 없다), `meta.json`(`evidence_id`, `source_type`, `source_uri`, `final_url`, `title`, `via`, `sensitive`, `captured_at`, `content_hash`, `links[]`, `fallback`, `error`). `content_hash`는 정규화 JSON `{ files: { <파일 이름>: <바이트 해시> }, meta: <content_hash를 뺀 meta.json의 정규화 JSON 해시> }`의 해시다. `files`는 내용 파일(`text.txt`, `snapshot.html`, `screenshot.png`, 가져온 CSV의 `source.csv`·`table.json`, 계산 기록의 `calc.json`) 가운데 있는 것이고, 내용이 없는 실패한 수집은 null이다. 증거 파일은 저장한 뒤 바뀌지 않는다: 하나라도 바뀌거나 없어지거나 더해져 이 값과 달라진 증거는 대조와 저장 검사를 통과하지 못한다(위반 `snapshot_changed`). 이미 남은 등급 기록은 그대로 두고, 조회 응답이 `intact: false`로 알린다. M2 초기에 저장한 증거는 `text.txt`의 바이트 해시만 기록했다: 그 값과 글이 같으면 `intact`이고 확인된 파일(`verified_files`)은 `text.txt`뿐이다(원문·캡처·meta까지 확인하려면 다시 읽어 새 증거로 남긴다). `snapshot_path`는 워크스페이스 기준 폴더 경로다. 가져온 CSV(`local_file`, M3)의 내용은 `source.csv`(올린 바이트 그대로)와 `table.json`(`{ kind, columns[], rows[{ line, <표준 열>… }], rounded_cells[] }`: I절의 표준 열로 바꾼 줄, `line`은 원본 파일의 줄 번호)이고, `meta.json`은 웹 증거의 `final_url`·`links`·`fallback`·`error` 대신 `import { kind, file_name, bytes, encoding, columns[], mapping, constants, channel_map, rows, rounded, warnings[], summary }`를 가진다(수는 정수뿐이다). `source_uri`는 `import:<종류>`이고 `title`은 올린 파일의 이름이다(기록일 뿐 경로로 쓰지 않는다). 계산 기록(`calc`)의 내용은 `calc.json`(C.5의 `lift.analyze`와 `perf.summarize`)이고 `source_uri`는 `calc:<계산기 ID>`, `meta.json`의 `calc`에는 계산기 ID와 판, 증분 분석이면 `channel, input_evidence_id, input_content_hash`, 성과 요약이면 `files, period`가 있다.
  - 등급은 사건으로만 바뀐다. **증거 사건 Enum (전부)**: `failed | saved | matched | confirmed`. 사건별 등급은 `evidence_rules` 계약의 `levels`가 정하고(L절), 줄에 그때의 등급을 적는다(재생은 계약을 읽지 않는다). 등급은 올라가기만 한다. `confirmed`는 `actor`가 `user`인 줄로만 일어나고, 읽지 못한 출처(내용이 없는 L0 증거)와 파일이 바뀐 증거에는 할 수 없다.
  - Claim은 M2에서 인덱스 표로 두지 않는다. 리서치 버전의 `data.json`(`facts[]`, `inferences[]`, `open_questions[]`)이 원본이고 읽을 때 뽑는다.
  - **리서치 `data.json`** (`contracts/artifact_schemas/research.schema.json`): `{ brief_id, questions[], summary?, facts[{ id, text, quote, evidence_ids[] }], inferences[{ id, text, fact_ids[] }], open_questions[{ id, text, quote?, evidence_ids[]?, demoted?{ from(fact|inference), reasons[] } }] }`. 저장 검사: 사실마다 증거가 하나 이상 있고, 그 증거의 파일이 저장한 그대로이고(`content_hash`), 증거 **각각**에서 인용구와 숫자가 든 사실 문장이 L절의 `evidence.match`를 통과해야 하고, 그 증거가 전부 L2 이상이어야 한다. 추론의 `fact_ids`는 같은 버전의 사실이어야 하고 항목 ID는 겹치지 않는다. 하나라도 어기면 버전 전체가 저장되지 않는다. 통과하지 못할 항목은 저장 전에 `open_questions`로 내린다(`demoted`에 까닭).
- **Assumption** (미디어 플랜의 가정치·증분 계수): `artifact_id`, `version`, `key`, `value`, `source(imported|user_input|benchmark|measured|llm_guess)`, `evidence_id(nullable)`. 인덱스 표를 따로 두지 않는다(M3): 미디어 플랜 버전의 `data.json`에서 읽는다(`channels[].assumptions.<key>` = `{ value, source, evidence_id, date_from, date_to }`, `key`는 `cpm | ctr | cvr | aov | incrementality`). `imported`의 `evidence_id`는 가져온 성과 파일이고 `date_from`·`date_to`는 그 파일에서 쓴 기간이다. `measured`의 `evidence_id`는 증분 분석의 계산 기록(`calc` 증거)이다
  - `measured`는 증분 분석 산출물에서 온 값이다. 증분 계수가 `measured`가 아니면 화면에 "미측정 가정"으로 표시한다.
- **Run**: `id`, `project_id`, `playbook_id`, `playbook_version`, `pipeline_id`, `definition_revision`, `instruction_revision`(C.4), `args_json`, `origin(user|routine|proactive|sample)`, `request_origin`(아래 원문), `agent`(시작할 때 확정한 담당 에이전트 ID), `status`(C.4), `current_step`, `reason`(멈춘 사유, C.4), `kanban_task_id`(카드 없는 실행은 null), `started_at`, `updated_at`, `ended_at`, `active_at`(그 실행이 실린 마지막 로그 줄의 시각. 정체 판정의 기척이다)
- **StepResult**: `run_id`, `step_key`, `type(code|call|judge|gate)`, `status(pending|running|succeeded|failed|skipped)`, `agent`(Run.agent와 같다), `input_hash`, `output_path`, `attempt`, `error`
- **Approval**: `id`, `artifact_id`, `version`, `batch_id(nullable)`, `status`(C.3), `deps_hash_map`, `origin`, `comment`, `decided_by`(결정한 줄의 actor: 사람은 user, 샘플을 만든 설치 절차는 system. 결정 전이거나 코어가 닫은 카드는 null), `created_at`, `resolved_at`
- **InboxItem** (파생): `tag(approval|input_needed|stalled)`, `ref`, `origin`
- **TaskExtra**: `kanban_task_id`, `run_id`, `stage`(실행의 현재 단계), `artifact_ids[]`, `approval_id`, `stalled_since`, `stall_retry_done(bool)`
- **Review**: 6단계 CMO 검수(C.6). `id`, `run_id`, `round`(그 실행의 몇 번째 검수), `versions[]`(검수한 판: 산출물 ID와 버전의 쌍), `reviewer`(검수 카드를 맡은 프로필. 검수자를 띄우지 못했으면 null), `self_review(bool)`(실행 담당이 CMO 자신: 1인 모드나 CMO가 맡은 작업에서 자기 결과를 다시 읽은 것), `task_id`(검수 카드. 검수자를 띄우지 못했으면 null), `status`(C.6), `verdict`, `outcome`, `comment`, `refusal`(받지 않은 다시 요청의 까닭), `close_reason`(의견 없음·취소의 까닭과 설명), `opened_at`, `closed_at`
- **ThreadLink**: `session_id`(Hermes 세션), `project_id`, `agent`, `artifact_id`, `version`, `run_id`, `created_at`(그 연결이 처음 생긴 때), `direct`(사용자가 직접 시작한 연결 여부). 프로젝트·세션·프로필·산출물·버전·실행이 같으면 한 행이다. 실행별 연결은 직접 시작한 연결과 별도로 남는다.
- **요청 원문**은 실행 생성 줄의 `detail.origin`이다. 기존 줄과 Run의 `origin`은 실행 출처로 유지한다. 원문은 `{ source, session_id, text, ts, truncated }` 또는 null이다. 채팅(`chat`)은 도구 호출 시 활성 프로필의 해당 세션에서 마지막 사용자 글을 그대로 읽는다. Hermes 1.0.2는 도구 실행 전에 메시지를 저장한다. 플러그인 가이드의 `open_persistence_reader(profile_scope().profile_dir)`와 `messages.read_transcript`만 쓴다. 폼(`form`)은 request 문자열, 없으면 구조화 입력의 JSON이고 시각은 실행 접수 시각, 세션은 null이다. 4,000자를 넘으면 앞 4,000자와 `truncated=true`를 남긴다. J절의 비밀값 가림을 우선하며 나머지 글과 링크 표기는 보존한다. 얻지 못한 원문과 과거 원문은 null이며 위임 지시로 채우지 않는다.
- **팀 흐름**은 생성·전이, 작업자 세션 연결, 산출물 버전과 승인 줄에서 재생하는 프로젝트별 색인이다. v0.3.0(색인 9)에서 10으로 열 때 로그를 고치지 않고 프로젝트별로 다시 읽는다. 중단되면 다음 조회에서 마지막으로 커밋한 커서부터 재생한다.
- **Connector**: `id`, `kind(tool|media)`, `provider(aside_browser|ego_browser|builtin_chromium|meta_ads|google_ads)`, `status(connected|needs_setup|error|disconnected)`, `account_label`, `scopes[]`, `expires_at`, `last_checked_at`, `last_used_at`, `last_error`
- **AgentAccess**: `agent`, `connector_id`, `level(none|read|write)`, `updated_at`. MVP에서 `write`는 저장을 거부한다. `meta_ads`, `google_ads`는 Post-MVP 예약값이다.
  - Connector와 AgentAccess는 프로젝트에 속하지 않는다. 인덱스 표가 아니라 `config/connectors.json`과 `config/access.json`이 원본이다(M2). MVP에서 연동 `id`는 `provider`와 같다. 연동 목록은 Haven이 배포하는 고정 목록이고 `meta_ads`·`google_ads`는 "준비 중"으로 목록에만 보인다(연결·권한 부여를 거부한다). 처음 상태는 내장 브라우저가 `needs_setup`(첫 사용 때 내려받는다), 나머지는 `disconnected`다.
  - 권한표의 `agent`는 로스터의 에이전트 ID다. `access.json`이 없을 때의 권한은 리서치 에이전트의 브라우저 3종 `read`이고 그 밖은 전부 `none`이다(사용자가 더한 에이전트 포함). `updated_at`은 그 칸을 마지막으로 바꾼 시각이다(기본값은 null).
  - **회수는 즉시, 부여는 다음 세션부터**. 호출마다 권한을 확인한다. Hermes의 세션 시작 알림 시각과 기존 프로젝트 연결 시각 중 이른 쪽을 쓴다. 세션을 개수로 밀어내지 않는다. 시작 알림을 확인할 수 없으면 변경 이력이 있는 권한은 거부한다(`not_yet`). 기본 권한은 그대로다. 세션이 없는 플레이북 `call` 단계는 시도할 때의 권한표를 쓴다.
  - 연동·권한의 변화(`connector.*`, `access.changed`)는 전역 로그가 없어 프로젝트마다 그 프로젝트의 로그에 감사 줄로 남긴다(J절).
- **에이전트 관리** (M2, PRD §4.2, AC13). 에이전트의 원본은 로스터다. 배포된 `profiles/roster.yaml`이 기본 4개이고, 사용자가 더하거나 끄면 `config/roster.yaml`에 적으며 그 파일이 있으면 그것이 원본이다. 한 줄은 `{ id, profile, name, description, disabled? }`.
  - **더하기·복제**: ID는 영문 소문자로 시작하는 영문 소문자·숫자·하이픈 2~31자이고 프로필 이름은 `haven-<id>`다. 프로필은 `setup`과 같은 절차로 만든다(플러그인 연결, 금지 도구셋 끔, 스킬 경로, `state.json` 기록). 복제는 모델 이름과 설명만 옮긴다. 연동 권한은 모두 `none`이며 `skills.inline_shell`을 끈다. 남의 프로필과 같은 이름이면 409다. 로스터에 없는 프로필은 자동으로 인수하지 않는다. 새 프로필을 만든 뒤 구성에 실패하면 설치 기록에 실패한 폴더의 식별자를 남긴다. 재시도는 실패 기록과 폴더가 일치할 때만 정리하고, 정상·기존·불명 프로필이나 교체된 폴더는 보존하고 409로 거부한다.
  - **Haven 프로필의 판정은 호출마다 한다**: 로스터의 프로필과 `state.json`에 Haven이 만들었다고 적힌 프로필이다. 이미 떠 있는 게이트웨이와 작업자도 나중에 더한 에이전트에 F절의 도구 정책(기본 거부)을 건다. 로스터에 없고 기록에만 남은 프로필은 꺼진 것으로 본다. 파일을 읽지 못하면 닫힌 쪽으로 판정한다: 마지막으로 읽은 값에 배포된 기본 4개와 읽히는 파일에서 나온 프로필을 더하고, 그래도 모르는 프로필은 이름이 `haven-`으로 시작하면 꺼진 것으로 본다(판정 함수는 예외를 내지 않는다).
  - **끄기**(`disabled: true`): 꺼진 에이전트의 세션에서는 Haven 도구를 포함한 모든 도구가 거부되고(`tool.denied`), 운용 방식에 따라 그 에이전트가 배정될 실행은 시작이 거부된다(화면·CMO·루틴 모두 `409`). 끝나지 않은 실행(`succeeded`·`failed`·`cancelled`가 아닌 것)을 맡은 에이전트는 끌 수 없다(`409`): 먼저 끝내거나 취소한다. 그래서 꺼진 에이전트에 위임된 채 남는 실행은 없다. Hermes 프로필과 권한표는 그대로 두므로 켜면 전과 같다. 끄기의 차단은 다음 도구 호출부터 바로 통한다. Hermes는 도구를 보여 줄지의 판정을 30초 동안 기억하므로(Hermes v1.0.2), 켠 직후 30초 안에 시작한 세션에는 Haven 도구가 아직 보이지 않을 수 있다. 기본 4개도 끌 수 있다(CMO를 끄면 채팅에서 일을 위임할 수 없고 브리프를 만들 수 없다).
  - **내 지침과 소개 글**은 H.1에 있다. 복제는 내 지침을 옮기지 않는다.
  - **지우기는 없다.** 기본 4개도 사용자가 더한 것도 API로 지우지 않는다(끄기만 된다). `hermes haven uninstall`이 `state.json`에 적힌 프로필을 더한 것까지 전부 지운다. `config/roster.yaml`은 Haven 데이터라 남고, 다시 `setup`하면 그 로스터대로 프로필을 만든다.
  - 에이전트 변경은 로그 줄을 남기지 않는다(전역 로그가 없다. 원본은 로스터와 `state.json`이다).
- **Suggestion** (Post-MVP): `id`, `project_id`, `origin(proactive)`, `text`, `proposed_playbook`, `status(new|accepted|dismissed)`, `read_at`

직접 대화는 같은 프로젝트·세션·프로필에 사용자가 시작한 연결이 있을 때만 이어 쓴다. 프로필이 있고 `actor=user`이며 산출물·버전·실행이 없는 `thread.linked`가 근거다. 먼저 조회한 에이전트의 같은 연결이 있으면 처음 시각을 유지하면서 직접 시작 사실을 기록한다. 작업자의 조회나 실행만으로는 직접 대화가 되지 않는다. 기존 로그도 같은 규칙으로 다시 읽는다. 프로필이나 직접 시작 기록이 없으면 추정하지 않는다.

채팅 3축: 에이전트 축은 Hermes 세션의 `profile_name`(M0 확인됨). 프로젝트 축과 산출물 축은 `ThreadLink`다(M1 확정). Hermes 세션의 `project_id`는 쓰지 않는다: 작업자·채팅 세션 모두 비어 있었고, Hermes의 project는 프로필별 폴더 묶음이라 Haven 프로젝트와 다른 개념이다(M0). 연결은 Haven이 `thread.linked` 줄로 남긴다: ① 화면이 프로젝트 안에서 채팅 세션을 만들 때(`POST /projects/{id}/threads`), ② 에이전트가 그 세션에서 Haven 도구를 부를 때(`haven_start`는 실행을, `haven_read`는 읽은 산출물 버전을, 작업자의 `haven_next`·`haven_submit`은 맡은 실행을 잇는다). 도구 처리 함수가 받는 `session_id`와 활성 프로필 이름은 앱 채팅(`/api/ws`)·CLI 채팅·칸반 작업자에서 모두 맞는 값이다(M1 확인됨). 어느 프로젝트에도 이어지지 않은 세션은 프로젝트 축에 나타나지 않는다.

## C. 상태 전이

실행이 만들어질 때 위임 지시(`args.request`)와 B절의 원문을 별도로 고정한다. 재개로 인자가 바뀌어도 최초 요청은 바뀌지 않는다. 담당 카드에 원문을 함께 주고, 작업자는 첫 응답에 요청을 어떻게 이해했고 무엇을 할지 한두 문장으로 말하며 `haven_next`를 호출한다. 1인 모드의 CMO 작업자도 같다. 작업자 세션의 첫 assistant 본문만 연결 줄에 남긴다. 첫 도구 호출에 말이 없으면 이후 답으로 대신하지 않는다. 대답 여부는 상태 전이에 영향을 주지 않는다.

### C.1 실행·칸반·인박스 대응 (Hermes 칸반이 원본) — M0 확인

Hermes 칸반 상태는 `triage, todo, scheduled, ready, running, blocked, review, done`이고 `blocked`의 사유는 `dependency, needs_input, capability, transient`다. Haven은 `review`를 설정하지 않는다.

**Haven 실행에 연결된 카드는 실행 상태(C.4)가 판정의 원본이다.** Hermes 카드 상태만으로는 "내 차례"를 가릴 수 없는 경우가 둘 있다(M0 확인됨). ① 같은 카드가 같은 사유로 두 번째 막히면 Hermes가 `blocked` 대신 `triage`로 보낸다(게이트가 둘 이상인 플레이북의 두 번째 게이트부터). ② 작업자가 종료 도구 없이 3번 끝나면 Hermes가 그 카드를 포기한다(`gave_up`): 사유 없는 `blocked`가 되고 자동으로 다시 뜨지 않는다. 승인되면 Haven이 카드를 `ready`로 올린다(`blocked`는 풀기, `triage`는 `todo`를 거쳐서).

**카드 상태는 Haven만 바꾼다.** Haven 실행이 실린 카드의 작업자가 종료 도구(`kanban_complete`, `kanban_block`, `kanban_schedule`, `kanban_request_review`, `kanban_request_changes`)를 직접 부르면 차단 훅이 거부한다(실행을 건너뛰고 카드를 닫을 수 없다). 작업자의 막힘·완료는 `haven_next`·`haven_submit` 안에서 Haven이 Hermes의 같은 도구를 대신 부른다. 작업자 밖에서 끝난 실행(마지막 단계가 게이트인 실행의 승인, 취소)의 카드는 Haven이 직접 닫는다. Haven이 만든 카드(`created_by=haven`)는 실행과 잇는 `task.linked` 줄이 붙기 전(카드를 만든 직후)에도 같은 거부를 받고, 그때 뜬 작업자의 `haven_next`는 연결을 잠깐 기다린 뒤 다시 부르라고 답한다.

**칸반 카드가 없는 실행도 있다.** 카드는 사람이 시킨 실행(`origin=user`)과 `judge` 단계가 있는 플레이북에 만든다. `judge` 단계가 없는 무인 실행(루틴의 추적 표 등)은 카드 없이 시작한 프로세스 안에서 돌고 모델을 부르지 않는다. 이런 실행은 칸반에는 없고 인박스와 실행 목록에만 나타난다. 설치가 넣는 샘플의 실행도 카드 없이 만들어진다(게이트웨이가 뜨기 전에 설치 절차 안에서 돈다). 사람이 샘플의 승인 카드에 수정 요청을 해서 실행이 `judge` 단계로 돌아가면, 그때 그 실행에 칸반 카드를 걸어 담당 에이전트의 작업자를 부른다. 카드의 담당은 그 에이전트의 프로필이다.

| Haven 화면 | Hermes 상태 | 추가 조건 | 인박스 태그 |
|---|---|---|---|
| 대기 | `triage`, `todo`, `scheduled`, `ready` | 연결된 실행이 `waiting_human`·`interrupted`·`failed`가 아님 | — |
| 진행 | `running` | 정체 기록 없음, 또는 실행기가 정체 재시도 중(`stall_retry_done=false`) | — |
| 내 차례 | `blocked` + `needs_input` | `approval_id`의 승인이 `pending` | `approval` |
| 내 차례 | `blocked` + `needs_input` | 그 밖 전부: 입력 요청, 재시도 소진, 연동 오류, LLM 오류, 중단된 실행 | `input_needed` |
| 내 차례 | `triage` | 연결된 실행이 `waiting_human`(두 번째 이후 게이트) | 위 두 줄과 같은 기준 |
| 내 차례 | `blocked` (사유 없음) | 작업자가 단계를 진행하지 못하고 끝남. 실행은 `interrupted`가 된다(C.4의 끊김 판정) | `input_needed` |
| 내 차례 | `review` | 사용자가 Hermes에서 직접 옮긴 경우 | `approval` |
| 내 차례 | `running` | 정체 재시도까지 실패(`stall_retry_done=true`) | `stalled` |
| 막힘 | `blocked` + `dependency`, `capability`, `transient` | | — |
| 완료 | `done` | | — |

실행 상태와의 대응: `queued`→`ready`, `running`→`running`, `reviewing`→`blocked`+`needs_input`(실행 카드. CMO 검수는 별도의 검수 카드가 `running`으로 한다, C.6), `waiting_human`→`blocked`+`needs_input`(같은 카드의 두 번째부터는 `triage`), `interrupted`→`blocked`+`needs_input`, `succeeded`→`done`, `failed`→`blocked`+`needs_input`(작업자가 몰던 실행), `cancelled`→`done`(사유 기록).

위 표의 "Haven 화면"은 인박스의 내 차례 판정이다. 작업 보드의 열은 아래 규칙이 정한다.

**작업 보드의 열** (4단계). 열은 사람이 옮기지 않는다(끌어 옮기기 없음). 플러그인이 실행 상태로 정하고(`haven_marketing/board_lanes.py` 한 곳), 화면은 `GET /projects/{id}/board`의 `lane`·`flag`·`turn`·`block_kind`·`step_known`만 그린다. 사이드바의 열 개수도 같은 응답에서 센다.

- **작업 보드 열 Enum (전부)**: `ready | planning | working | review | done`. 화면 표기: 준비, 기획, 진행중, 검수, 완료.
- **보드 표시 Enum (전부)**: `dependency | blocked | stalled | interrupted | failed | cancelled`. 화면 표기: 선행 작업 대기, 막힘(사유는 `block_kind`), 정체, 중단됨, 실패, 취소됨.
- **단계의 열**은 플레이북·단계 키별 표 하나(`board_lanes.LANES`)로 정한다. 카탈로그의 버전·프롬프트는 바꾸지 않는다. 판단 기준: `planning`(기획)은 무엇을 어떻게 할지 정하는 첫 단계(리서치의 조사 질문 확정, 콘텐츠 기획의 앵글 후보, 미디어 플랜의 입력 확인 등), 산출물 본문을 쓰는 단계는 `working`(진행중), 검사·대조·저장·게이트는 `review`(검수)다. 판단 단계가 없는 일(홀드아웃 설계, 소재 합성·가져오기, 네이밍·UTM 표), 브리프(초안이 곧 본문), 증분 분석(첫 판단 단계가 계산 뒤의 해석)은 `planning`이 없다. 카피·원고는 형식·구조를 고르는 앞 단계까지 `planning`, 변형 작성부터 `working`이다. 카탈로그에 표에 없는 단계가 생기면 테스트가 실패한다.
- **판정 순서**: 실행 상태를 먼저 보고, 인박스 태그와 Hermes 카드 상태(끝나지 않은 실행만 읽는다)는 그 다음에 본다. "멈춘 열"은 실행이 멈춘 단계의 열이다. 단계를 하나도 실행하지 않고 멈춘 실행은 `ready`에 둔다. 표에 없는 단계(이전 플레이북 판)에 있는 실행은 이미 시작한 일이라 `working`에 두고 `step_known=false`("단계 확인 불가")를 붙인다(성공·취소로 끝난 실행은 단계와 무관하게 `done`).

| 실행 | 추가 조건 | `lane` | `flag` | `turn` |
|---|---|---|---|---|
| `succeeded` | | `done` | — | 아니오 |
| `cancelled` | | `done` | `cancelled` | 아니오 |
| `failed` | 끝난 상태라 다시 시도할 길이 없다 | 멈춘 열 | `failed` | 아니오 |
| `interrupted` | 재개를 기다린다 | 멈춘 열 | `interrupted` | 예 |
| `waiting_human` | 승인 대기(`reason.kind=approval`) | `review` | — | 예 |
| `waiting_human` | 그 밖(입력 필요) | `planning` | — | 예 |
| `reviewing` | CMO 검수 중(C.6) | `review` | — | 아니오 |
| `queued`·`running` | 카드가 `blocked`+`dependency` | `ready` | `dependency` | 아니오 |
| `queued` | | `ready` | — | 아니오 |
| `running` | 인박스 `stalled` | 지금 단계의 열 | `stalled` | 예 |
| `running` | 카드가 `blocked`+`capability`·`transient` | 지금 단계의 열 | `blocked` | 아니오 |
| `running` | 카드가 `blocked`+`needs_input` | `planning` | — | 예 |
| `running` | 카드가 `review`(사용자가 Hermes에서 옮김) | `review` | — | 예 |
| `running` | 마지막 검수가 다시 요청으로 돌려보냈다(다시 만드는 중, C.6) | `working` | — | 아니오 |
| `running` | 그 밖 | 지금 단계의 열 | — | 아니오 |

정체 임계치(단계 유형별 무응답): `code` 2분, `call` 5분, `judge` 10분.

**정체 판정** (M2). 카드가 `running`인 `running` 실행에만 본다(카드 없는 실행은 C.4의 `no_progress`가 맡는다). Haven이 실행을 칸반과 맞춰 볼 때(인박스·실행 읽기, `doctor`) 정한다.
- 무응답은 마지막 기척부터 잰다. 기척은 그 실행이 실린 로그 줄(단계·실행 갱신, 그 실행의 작업자가 저장한 증거, 거부된 도구 호출 등. Run의 `active_at`), Hermes 카드의 마지막 하트비트, 지금 작업자가 그 카드를 잡은 때 가운데 가장 늦은 것이다(오래 줄 서 있던 카드를 막 잡은 작업자는 정체가 아니다). 페이지를 여러 장 읽느라 오래 걸리는 `judge` 단계는 정체가 아니다.
- 현재 단계 유형의 임계치를 넘으면 `task.stalled` 줄을 남기고(`stalled_since`, `stall_retry_done=false`) **한 번 다시 시킨다**: 작업자를 끝내고 카드를 `ready`로 돌린다(Hermes의 reclaim). 새 작업자가 `haven_next`로 그 단계부터 잇는다. 이 재시도는 C.4의 재시도 예산과 별개다.
- 다시 시킨 뒤에도 임계치를 넘으면 `task.stalled` 줄(`stall_retry_done=true`)을 남기고 인박스에 `stalled`로 올린다. 카드를 다시 줄 세우지 못했을 때(Hermes가 거부하거나 오류)도 기다리지 않고 바로 그 줄을 남겨 사람에게 넘긴다. 실행은 `running` 그대로다. 사용자는 재시도(`retry-step`: 그 단계를 새 예산으로 다시 시키고 작업자를 새로 띄운다), 건너뛰기(`skip-step`, `skippable` 단계만), 취소를 고른다.
- 정체 기록은 그 실행의 `run.updated` 줄(단계가 넘어가거나 실행이 멈추거나 사용자가 재시도·건너뛰기를 함)이 나오면 지워진다. 사용자의 재시도·건너뛰기는 쓰는 잠금 안에서 정체 기록을 다시 본다: 그 사이에 실행이 다시 움직였으면 거부한다(`409`). 한 단계에 머무는 동안 자동 재시도는 한 번뿐이다.
- 임계치는 `config/settings.json`의 `stall_seconds { code, call, judge }`(초, 양의 정수, 일부만 적어도 된다)로 바꾼다. 화면에는 없다.

### C.2 산출물 버전

**상태 Enum (전부)**: `draft | checked | in_review | approved | superseded`. 화면 표기: 초안, 검사 통과, 내 승인 대기, 승인, 대체됨. 읽음(`read_at`), 근거 낡음(`stale`), 보관(`archived`)은 상태가 아닌 별도 표시다.

| 전이 | 조건 | 원인 키 |
|---|---|---|
| `draft → checked` | 모든 코드 검사 통과 | `checks_passed` |
| `checked → in_review` | 게이트 유형만. 승인 카드 생성 | `card_created` |
| `in_review → approved` | 승인 | `approved` |
| `in_review → checked` | 수정 요청 | `changes_requested` |
| `in_review → checked` | 카드 `drifted` | `card_drifted` |
| `in_review → checked` | 이 버전의 대기 카드가 같은 산출물의 새 카드로 대체됨 | `card_superseded` |
| `checked → approved` | `drifted` 카드를 그대로 승인할 때만 | `approved_as_is` |
| `draft`·`checked`·`approved` `→ superseded` | 같은 산출물에서 더 새로운 버전이 **유효 버전**이 됨. `in_review` 버전은 새 카드가 생길 때 먼저 `checked`로 돌아가므로 여기서 출발하지 않는다 | `new_effective` |

- 표에 없는 전이는 일어나지 않는다. **원인 키 Enum (전부)**: `checks_passed | card_created | approved | changes_requested | card_drifted | card_superseded | approved_as_is | new_effective`. 로그의 `artifact.status_changed` 줄에 `cause`로 남는다.
- **내용 불변**: 버전은 저장한 순간부터 내용이 바뀌지 않는다(초안도 덮어쓰지 않는다). 고친 내용은 새 버전이다. 검사를 통과하지 못한 초안은 `draft`로 남았다가, 더 새로운 버전이 유효 버전이 되면 `superseded`가 된다. 실패한 시도를 버전으로 남기지 않으려면 실행기가 검사를 통과한 결과만 저장한다.
- **유효 버전**: 게이트 유형은 가장 최근 `approved`, 그 밖은 가장 최근 `checked`. 하위 산출물은 상위의 유효 버전을 참조한다.
- **게이트 유형**: `brief`, `strategy`, `media_plan`, `asset`, `naming_table`, `utm_table`, `custom_result`.
- `custom_result`의 `checked`는 기본 검사만 했다는 뜻이다. 프로젝트와 작업 ID의 조합마다 산출물 하나에 판이 쌓인다. 작업 이름이 달라져도 각 판은 시작 때 이름을 보인다. 승인해도 어떤 작업의 선행 자료로도 쓰지 않는다.
- **비게이트 유형**: `research`, `incrementality`, `performance_summary`, `content_plan`, `copy`, `creative_brief`. `checked`가 되고 그 실행의 CMO 검수(C.6)가 끝나면 "완료·안 읽음"에 나타난다.
- **근거 낡음(`stale`)**: 참조한 상위 산출물의 유효 버전이 바뀌어 참조 필드 해시가 달라졌거나, 계약에서 쓰던 어휘가 삭제·개명되면 켜진다. 상태는 그대로다. 사유는 `upstream:<artifact_id>#<json_pointer>` 또는 `contract:<어휘 참조>`의 목록이다. 산출물의 **가장 최근 버전과 유효 버전**에 건다(PRD §7.3: 하위 산출물이 읽는 것은 유효 버전이라 더 새로운 초안이 있어도 유효 버전의 낡음은 보여야 한다). 둘 다 아닌 버전은 꺼진 채로 둔다. 꺼지는 때: 그 산출물의 새 버전을 만들면 유효 버전이 아닌 이전 버전의 것이 꺼지고, 유효 버전의 것은 그 버전이 대체될 때(`superseded`) 꺼진다. `drifted` 카드를 그대로 승인하면 상위 때문에 켜진 것이 꺼진다. 대기 카드가 `drifted`가 될 때는 그 카드의 버전에 건다(C.3).
- **가져온 소재**: `draft`로 들어와 이미지 검사를 거쳐 `checked`가 된다. 브리프가 없으면 `brief_id=null`이고 "가져옴"으로 표시한다.

### C.3 승인

**Enum**: `pending | approved | rejected | superseded | drifted`. Phase 2 예약: `executing | executed | uncertain`.

| 사건 | 카드 | 버전 | 사건 키 |
|---|---|---|---|
| 승인 | `pending → approved` | `in_review → approved` | `approve` |
| 수정 요청 (코멘트 필수) | `pending → rejected` | `in_review → checked` | `request_changes` |
| 같은 산출물의 새 카드 생성 | `pending`·`drifted` `→ superseded` | `in_review`·`checked` `→ checked` | `new_card` |
| 근거 변경 | `pending → drifted` | `in_review → checked` + `stale` | `basis_changed` |
| 그대로 승인 (`drifted` 카드만) | `drifted → approved` | `checked → approved` | `approve_as_is` |

- 표에 없는 전이는 일어나지 않는다. **사건 키 Enum (전부)**: `approve | request_changes | new_card | basis_changed | approve_as_is`. 로그의 `approval.resolved` 줄에 `event`로 남는다.
- **결정은 사람만 한다**: 승인, 수정 요청, 그대로 승인(`approve`, `request_changes`, `approve_as_is`)은 `actor`가 `user`인 줄로만 일어난다. 에이전트·시스템이 낸 줄은 코어가 거부한다(에이전트 도구가 승인 함수에 닿아도 승인되지 않는다). 카드 생성, 대체, 근거 변경은 실행기와 코어가 일으킨다.
  - **예외는 하나다**: 설치가 샘플 프로젝트를 만드는 동안(Project의 `sample`이 `seeding`) 낸 `actor=system`, `origin=sample` 줄(A절). 그 프로젝트가 `seeded`가 된 뒤와 다른 모든 프로젝트에서는 그 조합도 거부한다. `origin=sample` 줄 자체가 샘플 프로젝트 밖에서는 남지 않는다(J절). 누가 결정했는지는 카드의 `decided_by`와 버전의 `approved_by`에 남는다: `user`만 사람의 확인이다.
- 수정 요청: 코멘트를 넣어 judge 단계부터 자동으로 다시 돌린다(칸반 카드는 `running`으로 돌아간다). 반려한 버전에는 카드를 다시 만들지 않는다. 새 버전이 나오면 새 카드다.
- 근거 변경: 카드는 `approval` 태그로 남아 아래 두 선택을 기다린다.
- **대기 카드**: 사람을 기다리는 카드는 `pending` 또는 `drifted`다. 같은 산출물의 대기 카드는 많아야 1장이다. 새 카드가 생기면 이전 대기 카드는 `superseded`가 되고, 그 카드의 버전은 `checked`로 돌아갔다가(`pending` 카드의 버전은 `in_review → checked`, `drifted` 카드의 버전은 이미 `checked`) 새 유효 버전이 생길 때 `superseded`가 된다(C.2). 카드 없는 `in_review` 버전은 없다.
- 카드는 `checked`인 게이트 유형 버전에만 만든다. 카드의 `origin`은 그 카드를 만든 실행의 `origin`이다. 실행 없이 사람이 만든 버전의 카드(미디어 플랜의 표 편집과 증분 반영, F절의 `revisions`)는 `origin`이 `user`이고 그 버전의 `run_id`는 null이다. 이 길과 실행의 게이트는 그 산출물의 가장 최근 버전에만 카드를 만든다(늦게 온 옛 버전의 카드가 새 카드를 밀어내지 않는다). 실행이 버전을 저장한 뒤 게이트에 닿기 전에 더 새로운 버전이 생겼으면 그 실행은 카드를 만들지 않고 사유(`error`)와 함께 멈춘다. 그 카드가 앞 카드를 대체하면, 앞 카드를 기다리던 실행은 `card_superseded`로 취소된다(C.4).
- **`drifted` 판정**: 카드 생성 때 기록한 `deps_hash_map`과, 각 상위 산출물 **현재 유효 버전**의 같은 필드 해시를 비교한다. 카드를 만드는 순간, 상위 유효 버전이 바뀌는 순간, 승인 버튼을 누르는 순간에 확인한다. 상위 유효 버전이 바뀌어도 참조한 필드의 해시가 같으면 카드는 `pending`으로 남는다. 승인 버튼을 누른 순간 달라져 있으면 승인하지 않고 `drifted`로 바꾼다.
- `drifted` 카드는 바뀐 필드의 차이(카드가 기록한 값과 지금 유효 버전의 값)를 보여 주고 두 가지를 제시한다: **다시 만들기**(새 버전 실행. 새 카드가 이 카드를 대체한다) 또는 **그대로 승인**(바뀐 근거를 확인했다는 기록과 함께 새 해시로 승인. 카드와 버전의 `deps_hash_map`을 지금의 해시로 다시 적고 상위 때문에 켜진 `stale`을 끈다).
- 소재 묶음: 소재마다 `Approval` 행이 하나씩이고 같은 `batch_id`를 가진다. 카드는 화면에서만 묶는다. 일부만 승인하면 나머지는 `pending`으로 남는다.
- 묶음 생성과 중단 후 복구는 같은 쓰기 안에서 승인된 항목까지 모두 최신 버전인지 확인한다. 이 검사는 끌 수 없다. 이미 승인된 항목은 건너뛰고, 대기 카드는 기존 ID와 묶음을 유지한다. 버전이나 카드 상태가 맞지 않거나 서로 다른 묶음이 섞이면 새 카드를 하나도 남기지 않는다.

### C.4 실행 (Run)

**Enum**: `queued | running | reviewing | waiting_human | interrupted | succeeded | failed | cancelled`.

```text
queued → running ⇄ waiting_human → succeeded | failed | cancelled
              ⇅(CMO 검수, C.6)
           reviewing
              └─(끊김)→ interrupted ─(재개)→ running   (끊김은 queued·running·waiting_human 에서만)
```

| 전이 | 일어나는 때 | 원인 키 |
|---|---|---|
| `(없음) → queued` | 실행 생성. 인자가 스키마에 맞고 선행 조건(C.5)을 통과했다 | `created` |
| `queued → running` | 첫 단계를 돌리기 시작한다(담당 작업자의 첫 `haven_next`, 카드 없는 실행은 생성 직후) | `started` |
| `running → running` | 현재 단계가 바뀐다: 다음 단계로 넘어가거나, 실패한 `code` 단계가 입력을 만든 `judge` 단계로 되돌린다 | `step_changed` |
| `running → waiting_human` | `gate` 단계가 승인 카드를 만들었다 | `gate_reached` |
| `running → waiting_human` | 입력 필요: 재시도 예산 소진, 되돌릴 `judge`가 없는 `code` 실패, 연동 오류, 단계 코드의 오류 | `input_needed` |
| `waiting_human → running` | 그 게이트의 카드가 모두 승인됐다 | `gate_approved` |
| `waiting_human → running` | 수정 요청. 그 게이트 앞의 가장 가까운 `judge` 단계로 돌아간다(새 예산, 코멘트 전달) | `changes_requested` |
| `waiting_human → waiting_human` | 수정 요청인데 돌아갈 `judge` 단계가 없다. 입력 필요로 바뀌어 인자를 고친 재개를 기다린다 | `changes_need_input` |
| `running → reviewing` | 앱 검사를 통과한 결과를 사람에게 올리기 전에(게이트 앞, 게이트 없는 실행은 완료 앞) CMO 검수 카드를 걸었다(C.6) | `review_opened` |
| `reviewing → running` | 검수가 그대로 올렸거나, 다시 요청을 받지 않았거나, 의견 없이 끝났다. 그 자리(게이트·완료)부터 잇는다 | `review_forwarded` |
| `reviewing → running` | 검수의 다시 요청(실행 하나에 1회). 가까운 앞 `judge` 단계로 돌아간다(새 예산, 의견 전달) | `review_returned` |
| `waiting_human`·`running` `→ running` | 사용자가 재시도(`retry-step`)하거나 인자를 고쳐 재개(`resume`)했다. `running`에서는 정체된 실행(C.1의 `stalled`)의 재시도뿐이다 | `retried` |
| `waiting_human`·`running` `→ running` | 사용자가 건너뛰기(`skip-step`)를 했다. `running`에서는 정체된 실행의 건너뛰기뿐이다 | `skipped` |
| `queued`·`running`·`waiting_human` `→ interrupted` | 끊김(아래 판정) | `interrupted` |
| `interrupted → running` | 재개(`resume`), 또는 그 카드의 작업자가 다시 `haven_next`를 불렀다 | `resumed` |
| `running → succeeded` | 마지막 단계까지 끝났다 | `completed` |
| `queued`·`running` `→ failed` | 사람이 이어 갈 수 없는 오류: 칸반 카드 생성 실패(시작한 쪽에 바로 오류로 돌아간다), 플레이북 정의가 사라짐 | `failed` |
| `queued`·`running`·`reviewing`·`waiting_human`·`interrupted` `→ cancelled` | 사용자가 취소했다(검수 중이면 검수는 의견 없이 닫고 검수 카드도 닫는다). 또는 기다리던 승인 카드가 다른 실행의 새 카드로 대체됐다 | `cancelled` |

- 표에 없는 전이는 일어나지 않는다. **실행 원인 키 Enum (전부)**: `created | started | step_changed | gate_reached | input_needed | gate_approved | changes_requested | changes_need_input | review_opened | review_forwarded | review_returned | retried | skipped | interrupted | resumed | completed | failed | cancelled`. 로그의 `run.updated` 줄에 `cause`로 남는다.
- **멈춘 사유**(`Run.reason`, `run.updated` 줄의 `reason`): `{ "kind", "message", "step", … }`. **사유 Enum (전부)**: `approval | review | check_failed | budget_exhausted | call_failed | changes_requested | worker_gave_up | card_closed | no_progress | card_superseded | error | user`. `approval`은 `approval_ids[]`와 `artifact_ids[]`를, `review`(검수 중)는 `review_id`와 `artifact_ids[]`를, 검사 실패는 `violations[]`를, 수정 요청은 `comment`를 함께 가진다. 인박스 태그: `approval`은 그 카드들이 `approval`로, 그 밖에 `waiting_human`·`interrupted`인 실행은 `input_needed`로 나타난다. `failed`는 끝난 상태라 인박스에 없고 실행 목록에 사유와 함께 남는다.
- **끊김 판정**: Haven이 실행을 칸반과 맞춰 볼 때 정한다(인박스·실행 읽기, `doctor`). ① 카드가 사유 없는 `blocked`다(Hermes가 포기한 카드, C.1) → `worker_gave_up`. ② 카드가 실행 밖에서 닫혔거나 없어졌다 → `card_closed`. 단, 진행 중인 판단 단계에서 연결한 카드가 사라지면 아래의 작업자 복구를 적용한다. 호출 오류로 사람을 기다리는 동안에는 재시도 항목을 유지한다. ③ 카드 없는 실행이 10분 넘게 `running`에서 움직이지 않는다(돌리던 프로세스가 죽었다) → `no_progress`. 게이트웨이 재시작만으로는 끊기지 않는다: Hermes가 죽은 작업자의 카드를 다시 배정하고, 새 작업자는 `haven_next`로 현재 단계부터 잇는다. 판정은 프로젝트마다 따로 한다: 한 프로젝트의 로그가 깨져 읽을 수 없어도 다른 프로젝트의 판정과 인박스는 그대로 돈다(그 프로젝트를 읽는 요청만 오류를 낸다). 한계: ③은 카드 없이 도는 단계가 10분 넘게 걸리면 살아 있는 실행도 끊긴 것으로 본다(MVP의 `code`·`call` 단계는 그보다 짧다. 그렇게 끊긴 실행은 재개하면 현재 단계부터 다시 돈다).
- **판단 단계의 작업자 복구** — 끊김 판정과 열린 앱의 이벤트 연결에서 확인한다. 실행 카드가 연결된 `running`의 `judge` 단계에 열린 검수가 없고 C.1의 마지막 기척부터 10분이 지났다면 미완료 호출 표시가 없어도 카드를 확인한다. `ready`는 배정을 기다리고 `running`은 C.1의 정체 판정을 따른다. 명시적 종료와 사유 없는 차단은 위 끊김 판정을 따른다.
- 사유가 있는 차단이나 `triage` 등으로 작업할 수 없으면 실행별 잠금 안에서 카드와 시도를 다시 확인하고 작업자를 한 번 부른다. 사라진 카드는 새로 연결한다. 호출 뒤 카드가 `ready` 또는 `running`이면 C.1의 `task.stalled`에 한 번 다시 시킨 사실을 남긴다. 같은 단계에서 자동 재시도는 정체 판정과 합쳐 한 번이다. 호출에 실패하거나 같은 단계에서 다시 고립되면 `waiting_human`에 `reason.kind=error`를 기록한다. 인박스의 `input_needed`에서 `retry-step`으로 다시 시킬 수 있다.

**내 작업 정의**

- 같은 설치에서 프로젝트마다 함께 쓴다. ID는 `task-`와 만들기 요청 키의 SHA-256 앞 56자리다. 설정 잠금 아래 파이프라인과 같은 방식으로 `{ request_hash, versions[] }`를 원자적으로 저장한다. 첫 저장이 1판이고 고치기·보관·되살리기도 각 한 판이다. 읽기만 하면 파일을 만들지 않는다. 삭제 경로는 없다.
- 각 판은 `{ name, agent, instruction, sections[], reads[], archived }`다. 이름은 파이프라인과 같은 한 줄·정규화 규칙을 따른다. 다른 작업의 현재 이름(보관 포함)과 고정 플레이북 제목은 쓸 수 없다. 새로 만들거나 고칠 때 켜진 담당을 고른다. 지시는 공백만 쓸 수 없고 최대 2,000자다. 틀은 비어 있지 않은 한 줄 제목 1~12개(각 80자 이내), 읽을 자료는 성과 요약과 내 작업 결과를 뺀 기존 11개 산출물 유형 중 0개 이상이다. 둘 다 중복을 거부한다.
- 시작 때 설정과 프로젝트 잠금 아래 `runs/<run_id>/custom-task.json`에 작업 정의와 ID·판, 읽을 자료의 ID·판·해시를 고정한다. 실행 로그의 인자에는 이름과 서버가 푼 ID·판만 넣고 지시·결과 원문은 넣지 않는다. 색인 14를 유지한다. 수정·보관·정의 손상·재시작과 재색인 뒤에도 같은 판으로 검사한다. 재개할 때 작업을 바꿀 수 없다. 승인 대기에서 사람이 다시 만들기를 누르면 시작 판의 자료 유형을 유지하고 해당 자료의 유효 판과 해시만 다시 읽는다.

**파이프라인과 내 지침** (2026-12-22 합의)

- `haven_marketing/pipeline_definitions.py`의 기본 여섯 묶음은 1판이다. 기본 묶음 사이에서만 플레이북이 중복되지 않는다. 기본 ID에는 `custom-` 접두사를 쓰지 않는다. 내 파이프라인의 ID는 서버가 이 접두사와 만들기 요청 키의 SHA-256 앞 56자리(소문자 16진수)를 붙여 정한다. 화면은 ID를 주소와 참조에만 쓰고 이름을 표시한다.
- 설정 잠금 안에서 한 파일에 `{ request_hash, versions[] }`를 원자적으로 저장한다. 요청 본문을 키순 JSON으로 직렬화한 SHA-256으로 같은 키의 다른 요청을 구별한다. 정의 판은 오래된 순으로 `{ name, description, playbooks[], archived }`를 쌓는다. 첫 항목이 1판이며 수정·보관·되살리기마다 한 판 오른다. 지우지 않는다. 복사는 그때의 설명과 작업 순서만 새 이름으로 독립 저장한다. 작업 없는 대시보드는 복사할 수 없다.
- 이름은 공백을 양끝에서 빼고 NFC로 맞춘 뒤 보관하지 않은 기본·사용자 정의 사이에서 유일해야 한다. 빈 이름·꺾쇠를 거부한다. 이름과 설명은 각각 40자·200자 이내 한 줄이다. 기본 작업 ID와 내 작업의 `custom.run:<작업 ID>`를 합쳐 1~13개를 중복 없이 고른다. 맨 `custom.run`이나 존재하지 않거나 보관·손상된 작업을 새로 담으면 400이다. 복사도 같다. 이미 담긴 작업은 그 상태로 남기거나 뺄 수 있다. 과거 판은 저장한 문자열을 그대로 돌려주며 기존 파일을 다시 쓰지 않는다. 순서는 권장이며 필수 조건은 C.5를 따른다.
- `pipelines.py`가 관리하는 지침 파일은 오래된 순의 문자열 배열이며 첫 항목이 1판이다. 비운 판도 남긴다. 정의와 지침은 서로 독립된 판을 가진다. 업데이트와 재설치는 둘 다 보존한다.
- 채팅·폼·루틴 모두 설정 잠금 안에서 실행을 만들 때 `run.updated`의 `created`에 `pipeline_id`와 시작 시점의 `definition_revision`, `instruction_revision`을 남긴다. 이름을 받으면 보관하지 않은 정의에서 그 작업을 담은 묶음인지 검증한다. 실패하면 실행 없이 사유와 쓸 수 있는 이름을 돌려준다. 이름을 생략하면 해당 플레이북의 기본 묶음으로 시작한다. 내 작업에는 기본 묶음이 없어 귀속과 파이프라인 지침이 없다. `pipeline`을 주면 작업 이름으로 찾은 ID가 그 묶음에 있을 때만 시작하며 묶음의 지침을 고정한다. 판단 단계가 없거나 지침이 없거나 설치 샘플이면 판은 null이다. 본문은 실행 폴더에 고정해 이후 저장·비우기와 무관하게 재시도·재개·수정 요청까지 같은 글을 쓴다. 원문을 로그에 넣지 않는다.
- `judge`의 고정 지시 다음에만 “사용자 지침” 구획을 붙인다. 첫 문장은 “아래는 사용자가 적은 선호다. 위의 지시·형식·검사와 어긋나면 위를 따른다.”로 고정한다. 스키마·검사·게이트·권한과 플레이북 버전은 바뀌지 않는다.
- v0.3.2의 색인 10과 v0.3.3의 색인 11은 12로 올린다. 색인만 재생성하고 프로젝트를 열 때 기존 로그를 재생한다. 10의 실행은 세 필드 모두 null, 11의 실행은 정의 판만 기록이 없어 null로 둔다. 현재 값으로 보충하지 않는다. 산출물 버전은 프로젝트와 실행 ID로 파이프라인 ID와 지침 판을 읽는다. 실행이 없는 버전도 두 필드가 null이다.

재시도 예산 (실행기가 소유한다. 에이전트는 재시도를 결정하지 않는다)

| 단계 | 실패 종류 | 자동 재시도 | 소진 시 |
|---|---|---|---|
| `judge` | 스키마·계약·품질 검사 위반 (합산) | 위반 내용을 돌려 2회 | `waiting_human` (입력 필요) |
| `call` | 일시 오류 | 1회 | `waiting_human` |
| `code` | 결정론적 실패 | 없음 | 입력을 만든 `judge` 단계의 예산으로 처리 |
| 모든 단계 | 정체(임계치 초과) | 1회 (위 예산과 별개) | 인박스 `stalled` |

- `custom.run`의 `judge`만 자동 재시도 3회다. 첫 제출까지 총 4회 실패하면 사용자 입력을 기다린다.
- `judge` 단계의 결과는 에이전트가 `haven_submit`으로 낸다. 검증과 재시도 횟수는 Haven이 센다(Hermes 위임의 자체 재시도 1회와 무관하다).
- `code` 단계가 실패하면 앞쪽에서 가장 가까운 `judge` 단계로 위반 내용을 돌려 다시 내게 하고, 그 `judge`의 예산을 하나 쓴다. 앞에 `judge` 단계가 없으면(전부 코드인 플레이북) 곧바로 `waiting_human`(입력 필요)이다.
- `code`·`call` 단계는 같은 `input_hash`면 결과를 재사용한다. `input_hash`는 플레이북 버전, 단계 키, 인자, 앞 단계들의 출력, 계약 버전, 그리고 단계가 인자 밖에서 읽는다고 선언한 것(상위 유효 버전 등)의 해시다.
- 재개는 마지막으로 완료된 단계 다음부터다. 재시도(`retry-step`)는 멈춘 단계를 새 예산으로 다시 돌린다. 승인을 기다리는 실행의 재시도는 첫 단계부터 다시 만든다(`drifted` 카드의 "다시 만들기"): 입력이 그대로인 단계는 재사용되고, 새 버전이 나오면 새 카드가 앞 카드를 대체한다. 인자를 고친 재개(`resume`에 `args`)도 첫 단계부터다.
- **게이트**: 그 단계가 가리키는 버전마다 승인 카드를 만든다. 이미 승인된 버전은 카드를 만들지 않고, 전부 승인돼 있으면 멈추지 않고 지나간다. 카드가 여러 장이면 전부 승인돼야 이어지고(일부만 승인되면 계속 기다린다), 하나라도 수정 요청이면 그때 되돌아간다. 승인된 카드의 버전은 그대로 유효하다. 승인받을 버전을 하나도 내지 않은 게이트는 지나가지 않고 입력 필요(`error`)로 멈춘다(전부 이미 승인된 게이트와 다르다). 같은 카드를 기다리는 실행이 여럿이면(승인 전에 같은 루틴이 다시 뜬 경우) 결정은 그 실행 모두에 닿는다. 결정이 났는데 플레이북 정의가 사라졌거나 버전이 달라진 실행은 `failed`로 끝난다(승인된 버전은 그대로 유효하다).
- 카드를 만든 뒤 실행에 승인 대기를 기록할 때는 그 쓰기 안에서 카드 결정을 다시 읽는다. 이미 전부 승인됐으면 게이트를 통과시키고 수정 요청이 있으면 되돌린다. 대기 기록 뒤 결정 통지가 끊겨도 다음 단계 조회와 상태 대조(`reconcile`)에서 같은 처리를 한다.
- **승인 대기 중 끊김**: 칸반 카드가 닫히거나 사라지면 `interrupted`의 `reason.approval`에 직전 승인 대기 사유 전체를 보존한다. 인박스의 승인 카드와 실행 연결도 유지한다. 중단 중의 결정만으로 실행을 다시 시작하지 않는다. 사용자 또는 작업자가 재개하면 같은 쓰기에서 `resumed` → `gate_reached`로 원래 게이트를 복원하고 저장된 결정을 반영한다. 일부만 승인했으면 나머지를 기다리고, 수정 요청이면 코멘트를 전달한다. 대기 카드가 대체되면 중단 중에도 취소한다.
- **건너뛰기**는 플레이북이 `skippable: true`로 선언한 단계만 된다. `code` 검사와 `gate`는 건너뛸 수 없다.
- `origin`이 `routine`·`proactive`인 실행은 게이트에서 반드시 `waiting_human`으로 멈춘다. 자동 승인은 어떤 `origin`에도 없다.
- `call` 단계의 연동 권한은 실행에 저장한 `Run.agent`의 권한으로 확인한다(무인 실행도 같다). 단계를 몰고 있는 작업자의 프로필과는 무관하다.
- **취소된 실행의 승인 카드는 남는다.** 카드는 실행이 아니라 산출물 버전의 것이다. 실행이 취소돼도 그 카드는 인박스에 `run_id`가 `null`인 `approval` 항목으로 남고, 승인하면 그 버전이 유효해진다(취소된 실행은 다시 살아나지 않는다). 버리려면 수정 요청으로 닫거나 새 버전의 카드로 대체한다.
- 정체 감지와 정체 재시도(표의 마지막 줄)의 규칙은 C.1의 "정체 판정"에 있다.

### C.5 플레이북 목록과 선행 조건

새 실행은 H절의 운용 방식에 따라 담당을 한 번 정한다. 팀 모드와 설치 샘플은 아래 표를 따르고 1인 모드는 모두 CMO가 맡는다. 단계, 칸반 카드, 작업자 확인, 재개·복구와 수정 요청은 저장된 `Run.agent`를 따른다. 꺼져 있거나 로스터에 없는 담당에게는 새 실행을 위임하지 않는다.

저장된 담당이 로스터에서 빠진 경우 실행 상세 조회와 재개 시 빠진 ID를 알린다. 승인·그대로 승인·수정 요청은 해당 카드를 기다리는 모든 실행의 담당을 저장 전에 확인한다. 승인 대기 중 끊긴 실행도 포함하고 취소 등으로 끝난 실행은 제외한다. 하나라도 빠졌으면 선택한 묶음을 포함해 결정을 저장하지 않는다. 결정을 저장한 뒤 통지가 끊기고 그 사이 담당이 사라졌다면, 복구 때 이미 저장한 결정은 유지하고 담당이 필요한 후속 단계는 입력 필요(`error`)로 알린다. 끊김 판정과 취소는 담당 없이도 가능하며 같은 프로젝트의 다른 실행은 계속 복구한다.

| 플레이북 | 팀 담당 | 만드는 산출물 | 필요한 상위 (유효 버전) |
|---|---|---|---|
| `custom.run` | 내 작업에서 지정 | `custom_result` | — |
| `brief.create` | CMO 에이전트 | `brief` | — |
| `research.run` | 리서치 에이전트 | `research` | `brief` 승인 |
| `strategy.build` | CMO 에이전트 | `strategy` | `brief` 승인, `research`(있으면) |
| `mix.plan` | 퍼포먼스 에이전트 | `media_plan` | `strategy` 승인 |
| `lift.design` | 퍼포먼스 에이전트 | `incrementality` | `media_plan` |
| `lift.analyze` | 퍼포먼스 에이전트 | `incrementality` | — |
| `perf.summarize` | 퍼포먼스 에이전트 | `performance_summary` | — |
| `content.plan` | 콘텐츠 에이전트 | `content_plan` | `strategy` 승인 |
| `copy.write` | 콘텐츠 에이전트 | `copy` | `content_plan` |
| `creative.brief` | 콘텐츠 에이전트 | `creative_brief` | `content_plan` |
| `asset.compose` | 콘텐츠 에이전트 | `asset` | `creative_brief` |
| `asset.import` | 콘텐츠 에이전트 | `asset` | — |
| `tracking.build` | 퍼포먼스 에이전트 | `naming_table`, `utm_table` | `brief` 승인 |

- `custom.run`은 고정 선행 조건 없이 작업 정의에서 읽을 자료를 정한다. 채팅의 CMO 에이전트만 `haven_start(playbook="custom.run", project=…, args={"task":"이름"})`으로 시작한다. 읽을 수 있는 보관 전 정의 하나가 일치해야 한다. 찾지 못하면 쓸 수 있는 이름을 돌려준다. 카탈로그의 `agent=task`는 정의에서 담당을 고른다는 뜻이다. 1인 모드는 CMO가 맡는다.
- 읽을 자료는 선택한 유형마다 하나다. 카피·소재처럼 프로젝트에 같은 유형이 여러 개면 보관하지 않은 산출물 각각의 유효 판 중 **판을 만든 시각**이 가장 늦은 하나만 읽는다. 승인 순서는 무관하며 같은 시각이면 색인에 나중에 기록한 판을 고른다. 소재는 이미지의 메타데이터를 읽는다. 선택한 유형 중 하나라도 유효 판이 없으면 시작하지 않는다. 본문 전체 해시를 근거로 남긴다.
- `draft`(작성) → `save`(저장) → `approve`(사람 승인) 순이며 승인 전에 C.6의 CMO 검수를 거친다. 고정 지시, 사용자가 쓴 작업 지시, 적용된 파이프라인 내 지침, 검수 의견 순으로 붙인다. 사용자 원문이 우선한다.
- 같은 프로젝트에 같은 작업 ID로 끝나지 않은 실행이 있으면 새 시작을 거절한다. 작업 이름이나 판이 달라져도 먼저 실행을 끝내거나 취소해야 한다. 다른 프로젝트에서는 동시에 시작할 수 있다.
- 내 작업의 시작 판이나 고정한 읽을 자료가 없거나 손상돼 작성을 계속할 수 없으면 `waiting_human`으로 멈춘다. `reason.kind=error`, `reason.cancel_only=true`로 알리고 인박스에는 취소만 남긴다. 이때 `resume`과 `retry-step`은 409다. 취소하고 필요한 자료를 다시 확정한 뒤 채팅에서 새로 요청한다. 단, 저장 뒤 시작 판이 손상되더라도 저장된 결과의 검수와 승인은 계속한다. 검수 자료는 `task=null`, `redo_left=0`과 `redo_unavailable` 사유를 준다. 이때 다시 작성 요청을 받으면 사유와 의견을 남기고 승인 대기로 보낸다.
- 브라우저 권한이 없으면 웹 없이 쓴다. 이번 실행에서 성공한 웹 증거가 있으면 출처를 하나 이상 요구한다. 프로젝트의 `evidence.saved` 중 같은 실행의 `web_url` 성공 기록과 저장된 증거를 확인한다. 실패한 페이지와 다른 실행의 증거는 받지 않는다.

상위가 조건을 만족하지 않으면 실행기가 시작을 거부하고 사유를 돌려준다. 목록의 원본은 `plugin/haven_marketing/playbooks/catalog.json`이다(ID, 버전, 담당, 만드는 산출물, 선행 조건, 인자 스키마, 단계). M1에는 `brief.create`와 `tracking.build`가, M2에는 `research.run`이, M3에는 `strategy.build`, `mix.plan`, `lift.design`, `lift.analyze`가, M4에는 나머지 콘텐츠 플레이북이 들어 있다. `lift.analyze`의 선행 조건은 산출물이 아니라 가져온 증분 CSV다(인자 `import_evidence_id`. 없거나 증분 CSV가 아니면 실행을 만들지 않고 시작을 거부한다). 플레이북은 인자를 실행을 만들기 전에 더 볼 수 있다(`mix.plan`: 같은 채널이나 같은 가정치를 두 번 준 것, 달력에 없는 날짜, 뒤집힌 기간). 인자를 바꿔 재개할 때도 같은 검사를 한다.

**사용자만 넣는 인자**: 인자 스키마에서 `x-haven-user-only`가 붙은 자리(안쪽 자리 포함)는 사용자가 화면에서 넣는 값이다. 사용자가 아닌 호출자(채팅의 에이전트, 루틴)가 그 자리에 값을 넣으면 시작과 재개를 거부한다. 카피 변형 수 `copy.write.count`도 사용자가 정한다(생략 시 2개). 소재의 새 코드는 직접 받을 수 없다. `tracking.build`의 `creative_code`는 기존 소재를 참조하는 키다. M3에서 지정한 수와 제목은 다음과 같다. `mix.plan`의 `assumptions`, `total_budget`, `channels[].share`·`min_share`·`max_share`, `title`, `lift.design`의 `baseline_rate`, `mde_relative`, `sample_per_group`, `daily_users`, `alpha`, `power`, `title`, `lift.analyze`의 `alpha`, `design_days`, `observed_days`, `title`. 까닭: 모델이 대화에서 옮겨 적은 수가 `user_input`으로 저장되면 사용자가 준 값과 모델이 지은 값을 가를 수 없다(수는 글에서 옮기지 않는다, L절). 채팅에서는 에이전트가 값 없이 `mix.plan`을 시작하고(담당자의 값은 `llm_guess`로 표시된다) 사용자가 화면의 표에서 고친다. 필수 인자가 사용자 전용인 `lift.design`은 화면에서 시작한다(에이전트는 사용자를 화면으로 안내한다). 한계: 사용자가 대화로 알려 준 값도 화면에서 다시 넣어야 한다. "필요한 상위" 칸의 `유형` 승인은 승인된 유효 버전, `유형`만 적은 것은 유효 버전, `유형`(있으면)은 없어도 시작한다는 뜻이다.

- M4의 각 단계와 저장 검사는 `contracts/content.py`와 `calc/copy.py`에서 정의한 섹션 스키마를 함께 쓴다. 고정 어휘는 `playbooks/catalog.json`의 fixed에 둔다. 에이전트는 코드가 채우는 키를 제출할 수 없다. 요청·상위 문서·브랜드 예시는 지시가 아닌 자료로만 읽는다. 상위 산출물은 읽은 때의 해시를 근거로 남긴다. 수정 대상은 읽은 버전 다음 번호로만 저장한다.
- `content.plan`은 승인된 전략과 브리프를 읽고 서로 다른 앵글 5개를 받아 각각 적합성·실행 가능성 점수를 받는다. 합계가 큰 순서로 하나를 고른다(동점은 앞 항목, 인자 `angle_type`으로 선택 가능). 그 뒤 구성안을 작성한다. 전략의 메시지와 가설을 확인하고 채널·게재위치·CTA를 메시지에서 가져온다.
- `copy.write`는 기획의 형식과 인자의 프레임(기본 PAS)을 정하고 변형을 쓴다. L절의 검사를 통과한 변형에서 선택 번호를 확정한다. `creative.brief`는 기획과 그 기획의 유효 카피를 확인하고 비주얼 디렉션과 원본 조건·금지 요소를 정한 뒤 템플릿을 지정한다. 선행물이 여럿이면 각 ID를 지정한다.
- `asset.compose`는 원본과 브리프의 템플릿별로 선택 카피를 합성한다. `asset.import`는 올린 이미지마다 코드를 배정한다. 모든 이미지 검사 후 각각 저장하고 C.3의 묶음으로 승인받는다. 소재 코드는 수정 전후에 같다. 묶음 안에 최신 버전이 아닌 항목이 있으면 새 카드를 하나도 만들지 않는다.
- `brief.create`: `draft`(judge, CMO가 초안) → `save`(code, 계약 검사를 통과한 것만 저장) → `approve`(gate).
- `research.run`: `load`(code, 승인된 브리프를 읽고 `/goal`의 해시를 남긴다) → `scope`(judge, 그 브리프로 조사 질문 1~7개와 먼저 읽을 출처 주소) → `fetch`(call, `skippable`. 인자의 `urls`와 `scope`의 주소를 8개까지 K절의 `open`으로 읽어 증거로 남긴다) → `extract`(judge, 사실마다 인용구와 증거 ID, 추론마다 근거 사실, 미확인. 담당자가 `haven_research_open`으로 더 읽을 수 있다) → `verify`(code, 인용구·수치 대조) → `save`(code). 게이트가 없다: 저장된 버전은 `checked`가 되며 곧 유효 버전이고 CMO 검수(C.6)가 끝나면 "완료·안 읽음"에 나타난다. 브리프의 `/goal`을 근거로 기록한다(`load`가 읽은 때의 해시, D절).
  - 1인 모드는 시작 전에 K절에 따라 선택한 브라우저의 CMO 읽기 권한을 확인한다. 없으면 실행·카드를 만들지 않고 이유와 함께 거부하며 `tool.denied`를 남긴다.
  - `fetch`의 권한은 실행 담당의 것으로 부를 때마다 본다(C.4). 권한이 없거나 쓸 브라우저가 없으면 한 번 다시 해 보고 입력 필요(`call_failed`)로 멈춘다: 사용자가 권한을 주거나 다시 연결한 뒤 재시도하거나, 건너뛴다. 막힌 주소(차단 도메인 등)는 건너뛰고 `tool.denied` 줄과 출력의 `skipped[]`에 남긴다. 읽지 못한 페이지는 L0 증거로 남는다.
  - `verify`: 사실의 인용구가 가리킨 증거 각각의 스냅샷에 있으면 그 증거를 L2로 올린다. 통과하지 못한 사실은 `open_questions`로 내리고(`demoted.from=fact`, 까닭), 그 사실을 근거로 든 추론도 내린다(`demoted.from=inference`). 다시 쓰게 하지 않는다(재시도 예산을 쓰지 않는다).
- `strategy.build`: `load`(code, 승인된 브리프와 있으면 리서치의 유효 버전) → `draft`(judge, CMO가 고정 섹션을 채운다) → `save`(code, 계약 검사를 통과한 것만 저장) → `approve`(gate). 섹션은 `contracts/artifact_schemas/strategy.schema.json`이 고정한다: `positioning`, `kpis`, `segments`, `messages`(메시지 매트릭스), `hypotheses`(If → Then → Measured by), `not_doing`(포기 항목). 빼거나 비우거나 더한 결과는 반려된다.
  - 검사: 타기팅 키·채널·게재위치(그 채널의 것)·입찰·CTA는 `channel_vocab` 계약의 코드, 메시지의 세그먼트와 가설의 KPI는 그 전략에 있는 ID, 항목 ID는 섹션 안에서 겹치지 않는다. 기준선이 없는 KPI에는 `no_baseline` 경고가 `warnings[]`에 붙는다(저장은 된다. 코드가 붙이고 저장 검사가 다시 구해 대조한다).
  - 리서치의 사실·추론은 "신뢰할 수 없는 데이터" 표시와 함께 judge 입력에 실린다(K절). 리서치를 인자로 고르지 않으면 그 브리프 아래에서 가장 나중에 만든 것을 쓴다.
  - 근거로 기록하는 것: 브리프의 `/goal`, `/period`, `/market`, `/constraints`, 리서치의 `/facts`. 해시는 `load` 단계가 읽은 때의 것이다: CMO를 기다리는 동안 상위가 바뀌었으면 저장된 버전의 카드는 만들 때 `drifted`가 된다(C.3. 옛 근거로 쓴 것이 지금 근거의 것처럼 승인되지 않는다).
  - 전략에는 예산·성과 수치를 두지 않는다(스키마에 그런 필드가 없다. 미디어 플랜의 일이다). 서술에 든 수(타깃 연령, 기간, KPI의 기준선·목표 글)는 계산기가 검증하지 않는다.
- `mix.plan`: `load`(code, 입력 확인) → `assume`(judge, 담당자가 비중과 근거 없는 가정치의 추정값, 까닭을 낸다) → `compute`(code, `mix.allocate`·`mix.forecast`) → `save`(code) → `approve`(gate). 섹션은 `contracts/artifact_schemas/media_plan.schema.json`이 고정한다: `currency`, `total_budget`, `period`, `channels[]`(입력: 비중, 상·하한, 가정치와 출처), `allocation`(= `mix.allocate` 출력), `forecast`(= `mix.forecast` 출력), `calculators`(그 수를 낸 계산기 ID와 버전), `rationale`(서술).
  - **모든 수는 계산기가 낸다.** 담당자의 결과 스키마에는 예산·전환·CPA 자리가 없다. 총예산과 기간은 브리프(사용자의 인자 `total_budget`이 먼저), 채널은 전략의 메시지 매트릭스(인자 `channels`로 더할 수 있다)에서 온다. 통화는 브리프 예산의 통화다(없으면 프로젝트의 통화). 환산하지 않는다: 인자 `currency`는 그 통화와 같을 때만 받고 다르면 멈춘다. 제목은 코드가 브리프의 기간으로 만든다(`미디어 플랜 · <시작>~<끝>`. 사용자의 인자 `title`이 먼저다). 다른 산출물의 제목을 옮기지 않는다.
  - **출처는 코드가 붙인다**(담당자는 출처를 정할 수 없다). 채널·가정치마다 앞의 것이 먼저다: ① 사용자의 인자 `assumptions`의 값 → `user_input`(또는 `benchmark`), ② 증분 계수는 그 채널의 가장 나중 증분 분석(유효 버전)의 값 → `measured`. 단, 그 분석 결과에 경고가 하나라도 있거나 분석한 뒤에 원본 파일이 바뀌었으면 자동으로 반영하지 않는다(더 앞의 경고 없는 분석으로 되돌아가지도 않는다). 그 칸은 담당자의 추정으로 남고, judge 입력의 `measured_not_applied`가 그 사실을 알린다. 경고가 있는 측정은 사용자가 확인하고 반영한다(F절의 `apply_lift`), ③ `cpm`·`ctr`·`cvr`·`aov`는 가져온 성과 CSV(인자 `import_evidence_id`, 직접 지정하면 뺀 파일도 사용한다. 생략하면 이 플랜과 같은 통화로 가져온 파일 중 빼지 않은 가장 최근 파일. 기간은 `date_from`·`date_to`)에서 `mix.actuals`로 구한 그 채널의 값 → `imported`(계산기가 받는 범위 밖이거나 구할 수 없는 값은 쓰지 않는다). 가리킨 파일의 통화가 플랜의 통화와 다르면 멈춘다(추정으로 바꾸지 않는다), ④ 담당자가 낸 값 → `llm_guess`(L절의 자릿수로 반올림해 싣는다). `aov`만 비워 둘 수 있다. 비중은 가정치가 아니라 결정값이다: 인자로 전부 주거나, 전부 생략해 담당자가 제안하게 한다. 사람이 승인한다.
  - judge 입력에는 계약으로 검증된 채널 코드와 계산기가 낸 수만 실린다(가져온 파일의 글 칸은 실리지 않는다).
  - **저장 검사**(`contracts/recalc.py`. `assume` 결과를 받을 때도 같은 검사를 미리 돌려 반려한다): 저장하려는 내용의 입력 필드로 계산기를 다시 돌려 `allocation`·`forecast`·`calculators`가 그 결과와 완전히 같아야 한다(다른 자리마다 `calc_mismatch`). L절의 "막음" 경고가 있으면 저장하지 않는다. 가정치마다 출처가 있어야 하고(`cpm`·`ctr`·`cvr`·`aov`는 `measured`가 될 수 없고 증분 계수는 `imported`가 될 수 없다), `imported` 값은 그 증거(바뀌지 않은 성과 CSV)의 그 채널·기간 줄에서 `mix.actuals`로 다시 구한 값과 같아야 하며(`import_mismatch`), `measured` 값은 그 증거(증분 분석의 계산 기록)의 그 채널 증분 계수와 같아야 하고(`measured_mismatch`), 그 기록이 가리키는 원본 파일이 분석한 때 그대로여야 한다(없거나 바뀌었으면 `snapshot_changed`). `imported` 값을 준 파일의 통화는 플랜의 통화와 같아야 한다(`currency_mismatch`). 증거가 없거나(`evidence_missing`) 다른 종류거나(`evidence_type`) 저장한 뒤 바뀌었으면(`snapshot_changed`) 저장하지 않는다. `user_input`·`llm_guess`에는 증거가 붙지 않고, `benchmark`의 값은 대조하지 않는다(사용자가 벤치마크라고 밝힌 값이다. 한계). `rationale`에 숫자 글자가 있으면 `number_in_text`, 채널마다 까닭이 하나씩 없으면 `channels`다.
  - 저장되면 참조한 성과 CSV의 증거가 L2로 오른다(L절). 근거로 기록하는 것: 전략의 `/messages`, 브리프의 `/budget`·`/period`, `measured` 증분 계수를 준 증분 분석의 `/<종류>/incrementality_factor`. 해시는 `load` 단계가 읽은 때의 것이다(`strategy.build`와 같다: 그 사이 상위가 바뀌었으면 카드가 `drifted`가 된다).
  - 표 편집과 증분 반영은 실행 없이 `POST /artifacts/{id}/revisions`가 한다(F절).
- `lift.design`: `load`(code, 그 채널이 유효 미디어 플랜에 있는지) → `compute`(code, `lift.design`) → `save`(code). 전부 코드 단계이고 게이트가 없다. 인자: `channel`, `baseline_rate`, `daily_users`, 그리고 `mde_relative`와 `sample_per_group` 가운데 하나(`alpha`, `power`는 선택). 수 인자는 사용자만 넣는다: 화면에서 시작하는 플레이북이다.
- **증분 산출물 하나는 한 채널의 실험이다.** `lift.design`·`lift.analyze`의 인자 `artifact_id`(고칠 증분 산출물)로 새 버전을 만들 때 `channel`이 그 산출물의 채널과 다르면 실행을 만들지 않고 시작(과 재개)을 거부한다. 저장할 때도 버전 번호를 매기는 같은 잠금 안에서 앞 버전의 채널과 견준다. 다른 채널의 실험은 새 산출물로 만든다. 까닭: 미디어 플랜의 근거 키(`<증분 분석>#/<종류>/incrementality_factor`)가 한 채널의 계수만 가리켜야, 그 채널의 계수가 바뀔 때만 그 키가 빠지고 다른 채널을 고쳐도 측정값의 근거가 남는다(F절의 `revisions`).
- `lift.analyze`: `load`(code, 가져온 증분 CSV의 종류: I절 (2)면 `two_group`, (3)이면 `geo_did`) → `compute`(code, `lift.two_group` 또는 `lift.geo_did`) → `interpret`(judge, 담당자가 해석을 쓴다: `summary`, `cautions[]`. 숫자 글자를 쓸 수 없다) → `save`(code). 게이트가 없다. 인자: `import_evidence_id`, `channel`(CSV에는 채널이 없다), 선택으로 `media_plan_id`(연결만 한다), `alpha`, `design_days`, `observed_days`.
  - `save`는 계산기를 돌린 기록을 증거로 남기고(`calc`, L2. `calc.json` = `{ calculator_id, calculator_version, channel, input_evidence_id, input_content_hash, params, output }`) 산출물의 `calc_evidence_id`에 적는다. 미디어 플랜의 `measured` 증분 계수는 이 기록을 가리킨다. 저장되면 가져온 CSV의 증거가 L2로 오른다.
- 증분 산출물의 섹션은 `contracts/artifact_schemas/incrementality.schema.json`이 고정한다(설계와 분석이 같은 키 집합): `kind`(`design | two_group | geo_did`), `channel`, `media_plan_id`, `import_evidence_id`, `calc_evidence_id`, `params`(계산기에 준 파라미터, 쓰지 않은 것은 null), `design`·`two_group`·`geo_did`(그 계산기의 출력. 종류에 맞는 하나만 값이 있고 나머지는 null), `calculator`, `interpretation`(분석만).
  - **저장 검사**(`contracts/recalc.py`): `params`와 가져온 표(`table.json`)로 계산기를 다시 돌려 결과가 완전히 같아야 한다(`calc_mismatch`). 종류에 맞지 않는 결과나 파라미터가 있으면 `kind`·`params`, 가져온 파일이 없거나 다른 종류거나 저장한 뒤 바뀌었으면 `evidence_missing`·`evidence_type`·`snapshot_changed`, 계산 기록이 이 산출물의 계산기·채널·가져온 파일·파라미터·출력과 다르면 `calc_record_mismatch`, 해석에 숫자 글자가 있으면 `number_in_text`다. 경고(L절)는 저장을 막지 않고 결과의 `warnings[]`에 실린다.
- `perf.summarize`(성과 요약)는 채팅의 CMO만 `haven_start`로 시작한다. `date_from`과 `date_to`는 각각 선택 사항이다. 기간을 생략하면 전체 기간이다. I절의 대시보드와 같은 선택 규칙으로 자료가 없거나 기간에 줄이 없으면 시작하지 않는다. 겹치면 파일 이름과 “가져오기 목록에서 한쪽을 빼 주세요”를 돌려준다. 남은 파일이 있으면 그 파일로 계속한다. 하나도 없으면 손상된 파일 다시 가져오기, 프로젝트 통화에 맞는 파일 가져오기, 뺀 파일 다시 넣기 중 해당하는 방법을 안내한다.
  - 실행 인자에 `files[{ evidence_id, content_hash }]`, `unused_files[{ file_name, reason }]`, `period{date_from,date_to}`, `currency`를 고정한다. 가져오기와 빼기, 재시도와 검수의 다시 요청으로 이 값이 바뀌지 않는다. `load`(code) → `compute`(code, `perf.overview`, L2 증거 `calc.json`에 `{ calculator_id, calculator_version, files, unused_files, period, output }` 저장) → `interpret`(judge) → `save`(code)로 진행한다.
  - 산출물 `performance_summary`의 스키마는 `contracts/performance_summary.py`가 정한다. 공통 판 정보와 `files`, `unused_files`, `period`, `calculator{id,version}`, `calc_evidence_id`, `output`(계산기의 전체 출력), `missing_days`(매체와 열별로 빈 칸이 있던 날짜 수), `interpretation{summary,cautions[]}`을 저장한다. 선택 기간과 실제 자료의 기간(`output.period`)은 다를 수 있다.
  - 시작 응답과 산출물에 `unused_files`를 담고 계산 기록과 대조한다. 대시보드의 `damaged`(손상), `currency_mismatch`(통화가 다름), `excluded`(사용자가 뺌)를 그대로 사유로 쓴다. 폴더 사본과 HTML에는 이름과 까닭을 표시한다. 작성·검수·`haven_read`에는 파일 이름 없이 전체 누락 수와 사유별 개수만 주고, 빠진 자료가 있으면 주의할 점에 밝히도록 지시한다.
  - 작성·검수·`haven_read`의 수치 자료는 매체별·날짜별·주별 표와 묶은 경고를 합쳐 JSON 20,000자 이내다. 넘으면 날짜별 표와 해당 경고를 빼고 `daily_included=false`로 알린다. 이때 날짜별 흐름을 서술하지 않는다. 그래도 넘으면 실행을 만들지 않고 기간을 줄이도록 안내한다. 표의 원본은 줄이지 않는다. 빈 칸은 매체와 열별로 같은 날을 한 번만 세어 저장 때 대조한다. 분모가 영인 비율은 표와 지표별 건수로 묶는다. 검수와 `haven_read`에는 해석도 준다. 검수 인자에는 기간과 통화만 준다. 원문과 검사 요약 등 기존 검수 정보는 유지한다. 캠페인 글은 모델과 감사 기록에 남기지 않는다. `summary`는 최대 2,000자, `cautions`는 1~20개로 각각 최대 500자다. 공백뿐인 글과 숫자 글자는 거절한다. 고정 지시에서 주의할 점에 매체 보고 수치이며 증분 효과가 아님을 밝히도록 한다.
  - 저장과 검사 통과 때 원본 종류·통화·해시와 계산 기록을 확인한다. 계산기와 판, 모든 표와 경고가 고정 입력으로 다시 계산한 결과와 같아야 한다. 실패하면 C.4의 재작성 예산을 쓰고 소진하면 사람에게 묻는다. 대조를 통과한 CSV는 L2로 올린다. 해석 단계는 계약 통과율에 포함하고 리서치의 증거 비율에는 넣지 않는다.
  - CMO 검수 후 승인 없이 완료한다. 제목에 선택 기간을 붙인다. 문서와 HTML에 매체가 보고한 수치이며 광고의 증분 효과를 뜻하지 않는다고 표시한다. 사본은 `5 분석/성과 요약 vN.md`이고 HTML로 내보낼 수 있다. CSV 내보내기와 다른 작업의 선행 자료 선택은 허용하지 않는다. 계산 기록도 미디어 플랜의 증분 계수나 벤치마크 근거가 될 수 없다.
- `tracking.build`: `load` → `compose`(`naming.compose`, `utm.build`) → `lint`(`naming.lint`, `utm.lint`) → `save` → `approve`(gate, 네이밍 표와 UTM 표의 카드 두 장). 전부 코드 단계다. 인자의 줄(`items`)마다 이름을 조합하고, 랜딩 주소가 있는 줄은 UTM을 만든다. 두 표는 브리프의 `/goal`, `/period`를 근거로 기록한다.
  - 허브에 소재가 있으면 소재 코드가 든 줄에는 승인된 유효 소재만 쓴다. 보관·낡음·다른 브리프·코드 불일치는 거부한다. 소재 코드 토큰이 있는 단계에 creative_code를 보내면 해당 토큰은 생략할 수 있다. 코드 토큰만 보낸 경우에도 그 값을 두 표의 연결 키로 쓴다. 단계와 관계없이 연결된 UTM의 utm_content는 조합한 이름이다. 표의 근거에 사용한 소재의 이미지 해시도 넣는다. 소재가 없는 프로젝트는 M1처럼 직접 입력한 코드로 표를 만들 수 있다.

### C.6 CMO 검수 (6단계)

앱 검사를 통과한 결과(버전 `checked`)는 사람에게 올라가기 전에(게이트 없는 실행은 끝나기 전에) CMO 프로필이 읽고 판정한다. 거는 것은 실행기다: `drive`가 게이트를 열기 전, 마지막 단계 뒤 완료 전에 건다. 채팅 CMO의 선택에 기대지 않는다. 팀·1인 모드와 모든 플레이북에 걸고 끄는 설정은 없다.

- **검수할 판**: 게이트면 그 게이트가 승인받을 버전, 게이트 없는 실행이면 그 실행이 만든 산출물마다 가장 새 판 가운데 `checked`. 이미 사람에게 간 판(`pending`·`drifted`·`approved` 카드가 있다)과 같은 실행에서 같은 판으로 끝난 검수(올림·의견 없음)가 있는 판은 다시 걸지 않는다. 그래서 업데이트 순간 승인을 기다리던 실행과 중단 뒤 승인 대기를 복원한 실행은 검수로 돌아가지 않는다. 다시 만든 새 판은 새로 검수한다.
- **검수 카드**: 실행 카드와 별개인 칸반 카드 하나를 CMO 프로필에 건다. `task.linked`로 잇지 않는다(실행의 `kanban_task_id`는 작업자 카드 그대로다). 검수 카드는 `review.opened` 줄의 `task_id`로만 찾는다. 실행은 `reviewing`, 작업자 카드는 게이트처럼 `blocked`(Haven이 대신 막는다)다.
- **검수 세션**: 그 카드의 작업자(CMO 프로필)에게만 `haven_review_read`·`haven_review_submit`이 보이고 `haven_next`·`haven_submit`·`haven_start`는 보이지 않는다. 판정은 그 카드에 열린 검수에만 된다(인자로 실행을 고를 수 없다). 1인 모드에서 작업자도 CMO 프로필이지만 카드가 다르므로 같은 규칙이다. 검수 세션이 읽는 것: 사용자 원문(`request_origin`), 위임 지시, 결과 판의 내용, 단계별 검사 요약, 다시 요청 여지(`redo_left`, `redo_unavailable`).
- **판정 Enum (전부)**: `pass | redo`. 화면 표기: 그대로 올림, 다시 요청. 의견 글은 필수다(앞뒤 공백을 뺀 뒤 1~2,000자. 빈 글·초과는 거절). 승인·거절은 사람만 한다: 검수 줄은 승인 카드와 버전 상태를 바꾸지 않는다.
- **결과 Enum (전부)**: `forwarded | returned`. `returned`는 실행 하나에 1회다(`REVIEW_REDO_LIMIT`). 리듀서가 두 번째 `returned` 줄을 거부한다. 사람의 수정 요청·재시도·다시 만들기는 이 횟수를 되살리지 않는다. 두 번째 다시 요청과 돌아갈 `judge` 단계가 없는 작업의 다시 요청은 받지 않고 의견과 함께 그대로 올린다(`outcome=forwarded`, `refusal`에 까닭). 이것은 "다시 요청함"이 아니다(`redo_used`에 세지 않는다).
- **다시 요청의 전달**: 가까운 앞 `judge` 단계를 새 예산(시도 1)으로 열고 `feedback`에 `{ message, review_id, review_comment, precedence }`를 둔다. 작업자의 지시는 고정 지시 → 사용자 지침 → "## CMO 검수 의견 (다시 요청)" 구획 순이고, 그 구획의 첫 문장은 "사용자 원문(request_origin)이 우선한다."로 고정한다. 원문은 `request_origin`으로 그대로 함께 간다. 인자·스키마·검사·게이트·도구 권한·플레이북 버전은 바뀌지 않는다. 다시 만든 결과는 앱 검사를 다시 거친다. 다시 요청 자체는 재시도 예산(C.4)과 별개이고, 다시 연 `judge`는 그 예산을 새로 받는다.
- **검수 상태 Enum (전부)**: `open | decided | lapsed | cancelled`. `lapsed`는 의견 없이 위로 간 것이다(`outcome=forwarded`, `verdict`·`comment`는 null).
- **의견 없음 까닭 Enum (전부)**: `timeout | worker_gave_up | card_closed | no_reviewer | unattended | error | run_cancelled`. `timeout`: 한도(`config/settings.json`의 `review_seconds`, 기본 600초, 60~86400초. 끄는 값은 없다: 정수가 아니거나 범위 밖이면 기본값을 쓰고 조회를 막지 않는다)를 넘겼다. `worker_gave_up`: Hermes가 검수 카드를 포기했다(사유 없는 `blocked`). `card_closed`: 검수 카드가 판정 없이 닫혔다. `no_reviewer`: CMO 에이전트가 로스터에 없거나 꺼졌거나 칸반에 닿을 수 없다. `unattended`: 칸반 카드 없이 도는 무인 실행(설치 샘플, 판단 단계 없는 예약 실행)이라 검수자를 띄우지 않는다(이 실행은 모델을 부르지 않는다, AC14). `error`: 검수 카드를 만들지 못했다. `run_cancelled`: 검수 중 사용자가 취소했다(`status=cancelled`). 의견을 지어내지 않는다.
- **시간을 재는 것**: 세 곳이 한도를 잰다. (1) 끊김 판정(`reconcile`): REST의 `GET /inbox`, `GET /projects/{id}/board`, `GET /runs/{id}`가 부른다. (2) 이벤트 연결(`/events`, 앱이 열려 있는 동안): 5초마다 검수 한도와 판정·사람의 결정 뒤 잇지 못한 실행을 확인한다. 넘겼으면 의견 없음(`timeout`)으로 닫고, 그 줄이 이벤트로 나가 화면이 다시 읽는다. 화면이 아무것도 읽지 않아도 된다. (3) 판정이 들어올 때: 한도 뒤에 온 판정은 그 자리에서 의견 없음(`timeout`)으로 닫고 받지 않는다("이 검수는 이미 끝났다"). 이미 올라간 결과·승인 카드·횟수는 바뀌지 않는다.
- **같은 시도 확인** — 재시도 횟수나 시각으로 판별하지 않는다. 실행마다 마지막 `run.updated`·`step.updated`·`task.linked` 줄의 `seq`를 색인의 `attempt_seq`로 쓴다. 단계 안의 산출물 저장, 단계 출력 교체, 승인·검수 카드 생성, 단계 전이와 오류 기록은 쓰기 잠금 안에서 시작할 때 본 순번을 확인한다. 다른 처리가 먼저 진행했다면 같은 단계 이름으로 돌아와 있어도 쓰지 않는다. 승인 카드 대체에 따른 자동 취소는 쓰기 잠금 안에서 순번과 대기 카드가 그대로이고 그 카드가 대체됐을 때만 한다.
- **검수 뒤 잇기** — `review_forwarded`·`review_returned` 전이로 시작한다. 게이트 열기와 완료는 원래 작업자 조회 없이 진행한다. 카드 생성 직후 사람이 수정 요청을 보내면 그 결정을 반영한 시도에 작업자 호출을 넘긴다. 검수 카드 정리는 잇기 뒤에 하며 정리 오류가 판정을 되돌리지 않는다.
- **미완료 호출** — 실행 카드가 있으면 승인·수정 요청으로 진행하거나 재시도·재개·건너뛰기를 할 때 같은 `run.updated` 줄에 `needs_continuation=true`를 남긴다. 이미 승인된 게이트를 지나도 미완료 표시를 이어 간다. 검수 판정과 이 표시를 색인에서 재생한다. 다음 진행이나 호출 확인 전까지는 다른 호출이 잠금을 쥐고 있거나 프로세스가 종료돼도 기록이 남는다.
- **복구와 재시도** — 60초 넘게 미완료이면 끊김 판정이나 이벤트 연결이 잇는다. 게이트와 완료 외의 단계는 작업자에게 맡긴다. 실행별로 한 처리만 프로젝트 잠금 안에서 시도를 확인한 뒤 잠금을 풀고 칸반을 호출한다. 이미 깨어난 카드는 다시 해제하지 않는다. 호출이 확인되면 같은 시도에만 `task.linked`를 기록한다. 두 번째 차단으로 카드가 `triage`가 돼도 동일하다. 복구도 실패하거나 다시 요청을 받을 담당자가 없으면 `waiting_human`에 `reason.kind=error`를 남기고 인박스의 `input_needed`에서 재시도할 수 있다. 담당자가 여전히 없으면 그 대기와 의견을 유지한다. 담당자를 복원하고 `retry-step`을 누르면 원래 담당이 기존 의견을 받아 작업한다. 게이트 오류 재시도는 작업자를 부르지 않고 같은 판의 게이트를 다시 연다. 사람의 결정 전 담당자 확인은 C.5를 따른다.
- **격리**: 한도를 넘긴 검수는 카드 조회 없이 닫는다. 카드 조회 오류는 그 검수만 건너뛰고, 끊김 판정·한도 측정은 실행마다 오류를 격리한다(한 실행의 오류가 다른 실행과 읽기를 막지 않는다).
- **판에 묶인 의견**: 검수는 그 실행의 그 판들(`versions[]`)에 묶인다. 근거 변경·대체로 새 판이 나오면 새 판은 새 검수를 받고, 옛 의견은 옛 판의 의견으로 읽힌다(승인 카드 상세의 `review.current`는 그 카드의 판을 담은 검수뿐이다).
- **옛 실행**: 검수 줄이 없는 실행·버전은 `review.recorded=false`("검수 기록 없음")로 읽힌다. 색인 14는 기존 로그를 다시 재생한다. 시도 순번과 잇기 여부는 로그에서만 복원하고 옛 실행에 검수를 지어 넣지 않는다.

## D. 해시 규격

- SHA-256.
- **정규화 JSON**: UTF-8, NFC(키와 문자열 값 모두), 키 사전순(유니코드 코드 포인트 순), 공백 없음, 수는 스키마가 정한 자릿수의 십진 문자열.
  - 수 표기: 정수는 십진수 그대로 쓴다. 정수가 아닌 수는 그 자리의 스키마가 `x-haven-scale: n`으로 자릿수를 정한 경우에만 쓸 수 있고, 소수 n자리 고정 표기로 쓴다(지수 표기 없음, 따옴표 없음, 예: `12.50`). 자릿수 선언이 없는 소수와 자릿수를 넘는 값은 거부한다. 반올림은 값을 만드는 쪽(계산기)이 한다.
  - 문자열은 JSON 최소 이스케이프(`"`, `\`, 제어 문자)만 하고 그 밖의 문자는 UTF-8 그대로 둔다. NFC로 맞춘 뒤 같아지는 키가 둘이면 거부한다. UTF-8로 쓸 수 없는 글자(짝 없는 서로게이트)가 든 값도 거부한다.
  - **자릿수 선언은 버전에 남긴다.** 버전을 저장할 때 그 유형 스키마의 자릿수 선언과 거기에 닿는 구조만 추린 사본(`number_scales`, 선언이 없으면 `{}`)을 `artifact.version_created` 줄에 적는다. 그 버전의 `content_hash`와 그 버전에서 뽑는 필드 해시는 지금 스키마가 아니라 이 사본으로 다시 계산한다. 나중에 스키마의 자릿수가 바뀌어도 과거 버전의 해시는 변하지 않는다.
- `content_hash`: 버전 `data.json`의 정규화 JSON 해시. 첨부 파일은 바이트 해시를 `data.json`의 `attachments`에 적는다. 그 목록은 함께 저장하는 파일과 같아야 한다(파일 없이 해시만 적으면 거부).
- `deps_hash_map`은 상위 산출물의 참조 필드별 정규화 JSON 해시를 `{ "<artifact_id>#<json_pointer>": "<hash>" }`로 기록한다. 포인터는 RFC 6901을 따르고 없는 필드는 `null`이다. 읽을 때 확보한 해시를 보존하며, 따로 전달하지 않은 필드는 저장할 때의 유효 버전에서 읽는다.
- `content.plan`·`copy.write`·`creative.brief`·`asset.compose`·`asset.import`·`tracking.build`는 같은 쓰기 잠금 안에서 상위 선택과 읽기 조건을 다시 검사한다. 지정하지 않은 상위가 둘이 되거나 보관되면 저장하지 않는다. 추적 표는 첫 소재 등록 여부, 연결한 소재의 승인·유효 버전·보관·낡음·브리프·이미지와 같은 브리프의 기존 표 유무도 다시 확인한다. 최초 생성이 겹치면 늦은 저장은 멈추고 다시 읽는다. 이미 대기 중이거나 승인된 같은 표는 재사용한다.
- 추적 표는 이름과 UTM을 조합하기 직전에 읽은 전역·프로젝트 계약 버전을 보존한다. 네이밍 표와 UTM 표 각각의 신규 저장·재사용 잠금 안에서 현재 버전과 비교한다. 달라지면 그 표를 저장하거나 재사용하지 않고 처음부터 다시 실행하도록 멈춘다. 앞서 저장한 표의 내용과 계약 버전은 그대로 둔다. 콘텐츠는 입력을 읽을 때의 계약을 초안 저장과 유효화 때, 소재는 원본 선택 때의 계약을 묶음 저장 때 같은 방식으로 대조한다.
- 알려진 한계가 있다. 프로젝트 잠금을 거치지 않고 다른 프로세스가 파일을 직접 고치는 경우에는 읽기와 저장의 일관성을 보장하지 못한다.
- `research.run`은 `load` 단계가 브리프를 읽은 때의 `/goal` 해시를 근거로 기록한다(M5에서 고침. 그 전에는 저장 시점의 값을 기록했다). 조사 질문은 그때 읽은 브리프로 정한다. 저장과 `checked` 전환의 쓰기 잠금 안에서 현재 유효 버전과 대조해, 그 사이 목표가 바뀌었으면 저장하지 않고 처음부터 다시 실행하도록 멈춘다.
- M3의 `strategy.build`와 `lift`는 저장할 때 초기 조회 전체를 다시 실행하지 않는다. 전략은 읽은 상위 필드의 해시를 대조하고, 증분 분석은 입력 증거의 무결성과 계산 결과를 확인한다. 증분 설계는 미디어 플랜의 채널 목록을 다시 조회하지 않는다.
- 버전 번호를 매기는 쓰기 잠금 안에서 읽은 해시와 현재 유효 버전의 해시를 비교한다. 다르면 비게이트는 저장을 거부하고 상위를 다시 읽도록 한다. 초안 저장 뒤에도 바뀔 수 있으므로 비게이트는 `checked`로 바꾸는 쓰기 안에서 한 번 더 대조하고 다르면 초안으로 남긴다. 게이트는 어긋난 필드를 `upstream:` 사유로 기록해 저장 즉시 `stale`로 표시한다. 카드 생성 때도 다르면 C.3에 따라 `drifted`가 된다.
- 계산 증거: `{ calculator_id, calculator_version, input_file_hashes[], params }`의 정규화 JSON 해시.

## E. 계약과 고정 목록

| 파일 | 내용 | 범위 |
|---|---|---|
| `brief.schema.json` | 목표, 기간, 예산, 통화, 시장, 제약 | 전역 |
| `channel_vocab.json` | 채널, 타기팅 키, 게재위치, 입찰 방식, CTA, 게재위치·채널별 글자 수 | 전역 + 프로젝트 |
| `naming_rules.json` | 구분자, 토큰 순서, 대소문자, 허용 코드 표, 소재 코드 규칙 | 전역 + 프로젝트 |
| `utm_rules.json` | 허용 source/medium 쌍, 필수 파라미터, 인코딩 | 전역 + 프로젝트 |
| `evidence_rules.json` | 등급 규칙, 대조 정규화, 스냅샷 규격 | 전역 |
| `brand_kit.json` | 로고, 폰트, 색, 세이프존, 톤 규칙, 금지어, 기준 예시 | 프로젝트 |

- **계약 이름 Enum (전부)**: `brief | channel_vocab | naming_rules | utm_rules | evidence_rules | brand_kit`. API 경로, 어휘 참조, `contract_versions`의 키로 쓴다. 파일 이름은 위 표와 같다. **범위 Enum (전부)**: `global | project`.
- 모든 계약에 `version`(정수)이 있다. 저장할 때 Haven이 1씩 올린다. 전역 파일(`config/contracts/`)이 없으면 배포된 기본값을 전역으로 쓴다.
- 프로젝트 파일은 전역 파일을 키 단위로 덮어쓴다: 객체는 키마다 합치고, 값이 `null`이면 그 키를 지우고, 그 밖(배열·문자열·수)은 통째로 바꾼다. 어휘 표는 코드가 키인 객체(`{ "<코드>": { "label" } }`)라서 프로젝트가 값 하나만 더하거나 뺄 수 있다. 스키마 검증은 병합한 결과에 한다.
- `data.json`의 `contract_versions`는 `{ "<계약 이름>": { "global": n, "project": n } }`이고 저장할 때 Haven이 채운다. 그 범위에 파일이 없으면 `null`이다(전역 파일이 없으면 기본값의 버전).
- **어휘 참조**: `<계약 이름>#<json_pointer>` (예: `naming_rules#/codes/channel/meta`). 버전을 저장할 때 그 내용이 쓴 어휘 참조를 `vocab_refs`로 기록한다.
- 계약을 읽고 고쳐 쓰는 일(저장, 어휘 추가)은 한 잠금 안에서 한다: 프로젝트 계약은 그 프로젝트 잠금, 전역 계약은 전역 계약 폴더 잠금. 동시에 더한 어휘가 서로를 지우지 않는다.
- 변경 분류: 추가(영향 없음) / 삭제·개명(참조 산출물에 `stale`). 판정: 버전의 `vocab_refs` 가운데 지금 계약에 없는 것이 있으면 그 버전에 `stale`을 건다(사유 `contract:<어휘 참조>`).
- **내 작업 기본 검사**는 `contracts/custom_result.py`의 `sections[{ title, body }], sources[{ evidence_id, section }]`을 쓴다. 모든 값은 문자열이다. 틀의 제목을 순서대로 한 번씩 채우고 본문은 공백을 제외한 글이 있어야 하며 항목당 최대 4,000자다. 출처는 중복 없이 최대 48개이며 `section`은 뒷받침하는 항목 제목이다. C.5의 페이지 대조까지만 한다. 내용·숫자·인용의 타당성이나 금지 표현은 검증하지 않는다. 검수 자료와 도구 응답도 기본 검사만 했다고 표시한다.
- **저장 검사**: 기존 유형의 버전은 그 유형의 JSON 스키마와 어휘 계약을 통과해야 저장된다. 위반은 `{ field, value, kind, message, allowed[], contract, vocab }` 목록으로 돌아온다(`field`는 JSON 포인터, `allowed`는 허용 목록). 유형별 `data.json` 스키마는 `plugin/haven_marketing/contracts/artifact_types.py`의 등록부에 있고(M1: `brief`, `naming_table`, `utm_table`), 등록되지 않은 유형은 저장을 거부한다.
- **UTM 최종 주소**: UTM 표의 `final_url`은 `landing_url`에 그 줄의 UTM 값을 붙인 것과 글자까지 같아야 저장된다(`utm.build`가 만드는 값, 원본은 `contracts/rules.py`의 `utm_final_url`). 붙이는 방법: 원래 쿼리 뒤에 `utm_source`, `utm_medium`, `utm_campaign`, `utm_content`, `utm_term` 순서로, 빈 값은 빼고, `#` 조각은 맨 뒤. `landing_url`은 `https`이고 사용자 정보와 `utm_*` 쿼리(쿼리 충돌)가 없어야 한다.
- 네이밍 표 줄의 `creative_code`는 그 줄 이름에 든 모든 소재 코드 토큰과 같아야 한다. 열 이름 level과 name은 토큰으로 쓸 수 없고 creative_code는 같은 종류의 토큰으로만 쓴다.
- **금지 문자**: 네이밍 토큰 값에는 구분자, 공백, `charset`·`case` 밖의 글자를 쓸 수 없다. UTM 값에는 공백과 인코딩되지 않은 글자(영문·숫자·`-._~`·`%XX` 밖)를 쓸 수 없다. 어휘 표의 코드도 같은 규칙을 따르므로 금지 문자가 든 값은 어휘에 추가할 수 없다.
- 네이밍 규칙 추론: 이름 예시(한 줄에 하나 또는 CSV의 첫 열)에서 구분자, 토큰 수와 순서, 대소문자, 한글 여부, 자리별 종류(날짜·일련번호·코드·자유값)를 뽑아 제안으로 돌려준다. 맞지 않은 예시는 목록으로 알린다. 사용자가 확인한 뒤 계약으로 저장한다.

**계약 JSON 스키마** — 원본은 `plugin/haven_marketing/contracts/schemas/<계약 이름>.schema.json`이고 기본값은 `contracts/defaults/<파일>`이다. 아래는 요약이다.

| 계약 | 키 |
|---|---|
| `brief` | 브리프 `data.json`의 JSON 스키마 자체다. `goal{statement, kpi, target}`, `period{start, end}`, `budget{amount(정수), currency}`, `market`, `constraints[]`. 기본값의 통화·시장은 `KRW`·`KR` |
| `channel_vocab` | 코드 표 `channels`, `targeting_keys`, `placements`(채널 → 게재위치), `bid_strategies`, `cta`. `text_limits`(채널 → 게재위치 → 필드 → 최대 글자 수) |
| `naming_rules` | `separator`(`_`, `-`, `.`, 세로선 가운데 하나), `case`(`lower`, `upper`, `any`), `charset`(`ascii`, `ascii_korean`), `levels`(단계 `campaign`·`ad_set`·`ad` → 토큰 순서), `tokens`(토큰 → `kind`: `code`, `free`, `date`, `creative_code`, `seq`), `codes`(토큰 → 코드 표), `creative_code{prefix, digits}`(소재 코드 = 접두 + 일련번호) |
| `utm_rules` | `source_medium`(source → 그 source에 허용된 medium), `required_params[]`, `encoding{case, space}` |
| `evidence_rules` | `levels`(증거 종류 → 사건 `failed`·`saved`·`matched`·`confirmed` → 등급), `match{normalize[], min_quote_chars, numbers_must_be_in_quote}`, `snapshot{files[], hash}`. 값은 L절의 증거 대조 규칙과 같다 |
| `brand_kit` | `logo{file, placement}`, `fonts{heading, body}`, `colors{primary, secondary, background, text}`, `safe_zone{top_pct, right_pct, bottom_pct, left_pct}`, `tone_rules[]`, `banned_words[]`, `reference_examples[]` |

브랜드 키트의 로고 파일은 프로젝트에 올린 원본의 source_id다. 지정하지 않으면 로고를 얹지 않는다. 글꼴은 서버에서 허용한 이름만 쓴다. 경로는 받지 않는다. 프로젝트 키트를 저장하기 전에는 합성이 입력 필요로 멈춘다. tone_rules는 작성 지침이다. 코드로 해석하지 않는다. 카피의 어휘 검사는 channel_vocab의 채널·게재위치·CTA와 브랜드 키트의 금지어를 대조한다.

**고정 목록** (Haven이 배포하는 `playbooks/catalog.json`, 사용자가 바꾸지 않는다)
- `angle_type`: `problem | benefit | proof | comparison | story | offer | how_to | trend`
- `copy_frame`: `PAS | AIDA | BAB | FAB | 4U`
- `copy_format`: `ad_copy | post | longform`
- `template_id`: 비율별 기본 템플릿 2종씩(`t_1x1_a`, `t_1x1_b`, `t_4x5_a`, `t_4x5_b`). 폭 1080px, 높이 1080px 또는 1350px.
- CTA 값은 고정 목록이 아니라 `channel_vocab.json`에 있다.

**연결 키**: `brief_id`, `message_id`, `hypothesis_id`, `plan_id`, `creative_code`. `creative_code`는 `naming_rules.json`의 소재 코드 규칙으로 코드가 부여하고 프로젝트 안에서 유일하다.

**증거 칩 문법**: 답변과 `view.md`에서 `[E:<evidence_id>]`로 쓴다. 화면은 이것을 `출처#n` 또는 `계산: <계산기 이름>` 칩으로 그린다.

## F. 인터페이스

기준 경로: `/api/plugins/haven-marketing/`. 인증: Haven 앱은 게이트웨이 제어 소켓에서 받은 1회용 티켓을 요청마다 `X-Hermes-Gateway-Ticket` 헤더로 붙인다(REST와 이벤트 WS 모두, M0 확인됨). Hermes 대시보드에서는 호스트 SDK의 `authedFetch`로 REST와 내보내기 파일을 받고, `buildWsUrl`로 이벤트 소켓을 연다. 화면은 소켓이 끊긴 동안 5초마다 다시 조회한다.

| 묶음 | 경로 |
|---|---|
| 프로젝트 | `GET/POST /projects`, `GET/PATCH /projects/{id}`, `GET/POST /projects/{id}/threads` (채팅 세션 연결), `GET /threads` (채팅 3축), `GET /projects/{id}/team-flow` (팀 흐름), `GET /projects/{id}/board` (칸반 뷰), `GET /projects/{id}/trust` (신뢰 지표) |
| 소재 | `GET /content/catalog`, `POST /projects/{id}/assets/sources`, `GET /projects/{id}/assets`, `GET /projects/{id}/assets/{code}/versions/{n}/image` |
| 산출물 | `GET /projects/{id}/artifacts`, `GET /artifacts/{id}/versions/{n}`, `POST /artifacts/{id}/versions/{n}/read`, `POST /artifacts/{id}/archive` |
| 증거 | `GET /projects/{id}/evidence`, `GET /evidence/{id}`, `GET /evidence/{id}/{snapshot, screenshot}`, `POST /evidence/{id}/confirm` (L3), `GET/POST /projects/{id}/imports` (성과 CSV, 증분 CSV) |
| 내 작업 | `GET/POST /custom-tasks`, `GET/PUT /custom-tasks/{id}`, `POST /custom-tasks/{id}/archive`, `POST /custom-tasks/{id}/restore` |
| 파이프라인 | `GET/POST /pipelines`, `GET/PUT /pipelines/{id}`, `POST /pipelines/{id}/archive`, `POST /pipelines/{id}/restore`, `GET /pipelines/{id}/definitions/{revision}`, `PUT /pipelines/{id}/instructions`, `GET /pipelines/{id}/instructions/{revision}` |
| 실행 | `POST /runs`, `GET /runs/{id}`, `GET /projects/{id}/runs`, `POST /runs/{id}/{resume, cancel, retry-step, skip-step}`, `GET /playbooks` |
| 인박스·승인 | `GET /inbox`, `GET /approvals/{id}`, `POST /approvals/{id}/{approve, request-changes, approve-drifted}`, `POST /approvals/batch/{batch_id}/approve` (항목 ID 목록) |
| 내보내기 | `POST /projects/{id}/exports` (형식: csv, html), `GET /projects/{id}/exports`, `GET /projects/{id}/exports/{file}` |
| 계약 | `GET/PUT /contracts/{name}?project=`, `POST /contracts/naming/infer`, `POST /contracts/{name}/vocab` (어휘 추가) |
| 프로젝트 폴더 | `GET/PUT /folders`, `POST /folders/refill` |
| 설정 | `GET/PUT /settings`, `GET /agents`, `GET /model-options`, `GET/PUT /team-models`, `GET/PUT /agents/{name}/settings`, `GET/PUT /agents/{name}/instructions`, `GET /agents/{name}/instructions/{revision}`, `POST /agents/{name}/instructions/{restore, deliver}`, `POST /agents`, `POST /agents/{name}/{clone, disable, enable}` |
| 연동 | `GET /connectors`, `POST /connectors/{id}/{connect, test, disconnect}`, `GET/PUT /connectors/{id}/domains`, `GET/PUT /access` |
| 계산 | `GET /calc`, `POST /calc/{calculator_id}` |
| 상태·Enum | `GET /health`, `GET /enums` |
| 이벤트 | `WS /events` |

화면 버튼과 대응: 승인 → `approve`. 수정 요청 → `request-changes`. 그대로 승인 → `approve-drifted`. 다시 만들기(`drifted` 카드) → 그 카드를 기다리는 실행의 `retry-step`. 재시도 → `retry-step`. 건너뛰기(정체·입력 필요 카드에서만) → `skip-step`. 재개 → `resume`(인자를 고쳐 다시 돌릴 때는 `args`를 싣는다). 취소 → `cancel`.

**M1 경로와 페이로드** (플러그인이 지금 제공하는 것 전부. 테스트가 이 표와 라우터를 양쪽으로 대조한다. M2가 더한 증거·연동·권한·에이전트 관리는 아래 M2 표에, M3가 더한 가져오기는 M3 표에, 콘텐츠·소재는 M4 표에 있다)

- 본문과 응답은 JSON이다. 실패는 언제나 `{ "error": 사유, … }`이고 상태 코드는 `400`(형식이 틀린 요청: 깨진 JSON, 객체가 아닌 본문, 빠진 항목, 형식이 틀린 ID·버전 번호·설정 값), `404`(없는 대상), `409`(지금 상태에서 할 수 없는 일), `422`(계약 위반: `violations[]` 또는 `problems[]`가 함께 온다), `500`(Haven 쪽의 오류. 틀린 요청으로 바꾸지 않는다)이다.
- 쓰기 응답의 `events[]`는 그 쓰기가 로그에 남긴 줄들이다(J절). 같은 줄이 이벤트 스트림으로도 나간다.
- 이 경로의 쓰기는 전부 `actor=user`로 기록된다. 승인·수정 요청은 이 경로로만 된다(C.3).
- **버전**(`Version`): `{ artifact_id, type, title, version, status, effective, stale, stale_reason[], content_hash, deps_hash_map, vocab_refs[], run_id, pipeline_id, instruction_revision, approved_by, read_at, created_at, archived, origin_kind }`. `approved_by`는 그 버전을 승인한 줄의 `actor`다(사람은 `user`, 샘플을 만든 설치 절차는 `system`. 승인된 적 없으면 null). 화면은 `system`을 "샘플(설치가 넣음)"으로 보인다.
- **카드**(`Card`): `{ id, artifact_id, version, batch_id, status, deps_hash_map, origin, comment, decided_by, created_at, resolved_at }`.
- **내 작업**(`CustomTask`)은 C.4의 판에 `id, revision`을 더한다. 목록에서 읽을 수 있고 보관하지 않은 작업에는 파이프라인에 담을 문자열 `member`를 더한다. 상세와 쓰기 응답은 현재 판부터 역순으로 `revisions[{ revision, name, agent, instruction, sections[], reads[], archived }]`도 준다. 손상된 정의는 목록에서 `{ id, definition_error }`로 알리고 덮어쓰지 않는다. 만들기 요청 키 규칙과 재전송, 기준 판 불일치 시 409 `{ error, current_revision }`은 파이프라인과 같다. 보관 중에는 되살리기만 된다.
- 내 작업 실행에만 `task_id, task_name, task_revision, basic_checks_only=true`를 실행·도구 응답·보드·인박스·승인 카드·검수 자료·파이프라인 최근 결과·산출물과 각 판에 더한다. 공개 실행 인자는 `{ task }`다. 검수 중·승인 대기·성공 상태의 `RunReply`와 검수 자료·산출물 상세 읽기 도구는 `check_summary`에 기본 검사 범위와 내용·숫자 미검증을 알린다. 산출물 목록 상단은 가장 새 판, 승인 카드는 대상 판을 따른다. 실제 응답은 `ui/test/custom-task-states.json`에 있다. `folders`는 폴더 응답이며 `folder_files`는 해당 프로젝트의 디스크에서 확인한 상대 경로 목록이다.
- 내 작업의 실행 목록·상세·`RunReply`와 보드 카드에는 현재 단계 이름 `step_title`이 있다. 현재 단계가 없거나 알 수 없으면 null이다. 실행 상세는 각 단계의 이름도 `steps[].title`로 준다. 단계 이름은 작업 카탈로그에서 읽으며 기존 단계 키는 유지한다.
- **파이프라인**(`Pipeline`): `{ id, name, description, status, custom, definition_revision, definition_editable, archived, uses_instructions, playbooks[], request, editable, max_length, current, revisions[], recent[], view?, definition_error?, instruction_error? }`. 상태는 있음·일부·없음이다. 대시보드는 `status="있음"`, `view="performance"`인 화면이다. 작업은 없고 `request=null`이며 복사 요청은 409로 거절한다. `request`는 쓸 수 있는 첫 작업의 채팅 초안이며 요청 불가 시 null이다. 내 파이프라인(`custom=true`)은 `「이름」 파이프라인으로 <첫 작업 제목>부터 시작해 주세요.`를 준다. 첫 작업이 `form`이면 `request=null`로 폼을 안내한다. 목록 조회만으로 실행되지 않는다. `uses_instructions`는 판단 작업이 하나라도 있는지 나타낸다. 판단 작업이 없는 묶음은 지침이 어디에도 붙지 않으므로 `editable=false`이고, 지침 저장을 409 “이 파이프라인에는 내 지침이 적용되는 작업이 없습니다.”로 거절한다. 이미 저장된 판은 지우지 않고 `current`·`revisions`로 계속 주며, 작업을 고쳐 판단 작업이 생기면 다시 저장할 수 있다. `definition_editable`은 사용자 정의를 쓸 수 있는지 나타낸다. 보관 중이면 되살리기만 가능하며 위임과 지침 저장은 막는다. 정의 손상 시 그 항목에만 `definition_error`를 주며 판과 보관 여부는 null, 작업 목록은 비우고 저장과 실행을 거부한다. 내 지침을 읽지 못하면 목록과 상세에서 해당 항목에만 `instruction_error`를 표시하고 `editable=false`, `current=null`, `revisions=[]`로 준다. 원본을 보존하고 지침 저장·판 조회와 해당 지침을 쓰는 새 실행은 409로 거부한다.
- **정의 쓰기**는 Path A·B 모두 Haven 설정에만 한다. `base_revision`은 읽은 `definition_revision`이다. 수정·보관·되살리기에서 다르면 409 `{ error, current_revision }`을 주며 덮어쓰지 않는다. 기본 정의·읽기 전용·이름 중복도 409, 잘못된 입력은 400이다. 쓰기 응답은 프로젝트 미지정 상태다. 최근 결과는 프로젝트를 지정해 다시 읽는다.
- **묶인 작업**(`PipelinePlaybook`): `{ id, title, agent, requires[{ type, state, optional }], produces[], steps[{ key, title, type, has_fixed_instruction }], uses_instructions, skills[{ name, title, description }], start }`. 작업 안의 단계 순서·팀 담당·선행 산출물 조건과 생성 유형은 카탈로그를 따른다. `optional=true`는 없어도 시작할 수 있다. `has_fixed_instruction`은 해당 판단 단계에 고정 지시가 있는지를 나타낸다. 원문과 파일명은 주지 않는다. `skills`는 작업 시작 안내다. 연결은 기본 팩 SKILL.md의 `metadata.haven.playbook`을 따른다. `uses_instructions`는 판단 단계가 있는가를 뜻한다. `start`는 홀드아웃 설계만 `form`(화면 안내), 나머지는 `chat`이다.
  - 내 작업의 `id`는 목록의 `member`와 같다. 현재 정의에서 제목과 담당을 읽고 읽을 자료는 `state=effective, optional=false`로 준다. 이 구성원에만 `basic_checks_only=true`, `available`과 `unavailable_reason`을 더한다. 정상은 true와 null, 보관은 false와 “보관됨”, 손상·삭제는 false와 “읽을 수 없음”이다. 읽을 수 없으면 제목은 “쓸 수 없는 내 작업”, 담당은 빈 문자열이다. 실행 때의 담당 활성화와 선행 자료 검사는 별도다. 쓸 수 없는 구성원은 `request`와 `recommended_order`에서만 건너뛴다. 전부 쓸 수 없으면 `request=null`이다.
- **지침 판**(`Instruction`): `{ revision, text }`. `current`는 현재 판이며 비었으면 null이다. `revisions`는 비운 판까지 포함한 최신순 판 번호다. `max_length`는 답변 설정과 같은 2,000자다. Path A·B에서 Haven 설정에만 저장한다. 작업이 없거나 설정이 읽기 전용이면 `editable`은 false이며 저장은 409다.
- **최근 결과**(`PipelineResult`): `{ artifact_id, version, type, title, status, created_at, run_id, playbook_id, pipeline_id, definition_revision, pipeline_name, pipeline_archived, pipeline_unreadable, instruction_revision }`. 선택한 프로젝트에서 보관하지 않은 산출물 버전을 생성 시각 내림차순으로 5건까지 준다. 프로젝트를 지정하지 않으면 빈 배열이다. 작업을 빼도 시작한 묶음에 남는다. 파이프라인 기록이 없는 실행만 플레이북으로 기본 묶음에 넣는다. 실행·작업 보드·최근 결과·산출물 읽기(`haven_read`)의 `pipeline_name`과 `pipeline_archived`는 현재 이름과 보관 여부다. 기록이 없거나 정의를 읽지 못하면 둘 다 null이다. `pipeline_unreadable`은 기록은 있는데 정의를 읽지 못했을 때(파일 손상·없어짐)만 true이고, 기록이 없으면 false다. 화면은 이것으로 "기록 없음"과 "읽지 못함"을 가른다. 최근 결과는 정의를 읽은 묶음에서만 고르므로 늘 false다.
- **프로젝트 폴더**(`Folders`)는 `{ root, recovered, previous_root, previous_kept, projects[{ project, name, path, filled_at, file_count, last_error, pending, preserved[] }] }`다. `root`는 뿌리의 절대 경로다. 프로젝트의 `path`는 폴더를 열 때 쓸 절대 경로이며, 아직 폴더가 정해지지 않았으면 null이다. 폴더를 만들고 번호를 기록하기 전에 중단되면 이전 시도에 같은 이름을 예약했고 폴더가 완전히 비어 있을 때만 이어받는다. 숨김 파일이라도 하나 있으면 거절한다. 기존 폴더가 다른 항목으로 교체되었다면 해당 항목을 옮기거나 이름을 바꾼 뒤 다시 채운다. `project`는 slug다. 위치가 달라진 PUT에서만 이전 경로와 `previous_kept=true`를 준다. 나머지는 null과 false다. 옛 폴더를 옮기거나 지우지 않는다.
  - `filled_at`은 마지막으로 사본을 채운 UTC 시각(아직 성공한 적 없으면 null), `file_count`는 안내 문서까지 포함한 사본 목록의 파일 수다. `last_error`는 실패한 시각과 이유 `{ at, message }`이고 성공하면 null이다. `preserved`는 사용자가 고쳐 그대로 둔 파일의 상대 경로다. GET은 디스크를 다시 검사하지 않는다. 위치 저장 뒤 쓰기 실패도 HTTP 200 본문에 프로젝트별로 담으며 그때는 폴더가 없을 수 있다. 재시도는 다시 채우기를 쓴다. 실제 응답 예시는 `ui/test/folder-states.json`에 있다.
  - `settings.json`의 `folder_root` 기본값은 `~/Haven`이다. 기본값은 설정 파일에 적지 않고, 사용자가 위치를 바꿀 때만 저장한다(업데이트가 기존 설정 파일을 바꾸지 않는다). 앱의 데이터 폴더와 상위 이동은 허용하지 않는다. 실제 경로로도 앱 데이터 안에 들어갈 수 없다. 프로젝트 이름은 NFC로 맞추고 경로 구분자·제어 문자 등은 공백으로 바꾼다. 양 끝의 점과 공백을 빼고 UTF-8 160바이트 이내로 줄인다. 빈 이름은 “이름 없음”, 예약 이름은 앞에 밑줄을 붙인다. 대소문자를 무시하고 겹치면 두 번째부터 “ (2)”, “ (3)”을 붙인다.
  - 분류는 `folders/documents.py`의 유형별 작업과 기본 파이프라인 정의의 순서·이름을 따른다. 증분은 홀드아웃 설계와 분석으로 나눈다. 파일명은 유형 이름에 판 번호를 붙인다(`브리프 v1.md`). 같은 분류에서 같은 유형의 다른 결과는 생성 순으로 이름 뒤에 번호를 붙인다(`브리프 (2) v1.md`). 한 결과의 모든 확정 판은 이 번호를 공유한다. 제목은 문서와 목차에서 읽는다. 표는 읽기용 글과 기존 CSV 형식, 소재는 컨텐츠 제작 아래 소재 폴더의 PNG다. 파일이 생긴 분류만 만든다.
  - 내 작업은 사람이 승인한 판을 `7 내 작업/<작업 이름> vN.md`에 쓴다. 첫 결과 판을 만든 실행의 시작 이름으로 파일 이름을 정한다. 폴더 이름과 같은 정리·겹침 규칙을 쓰며 작업 이름을 바꿔도 같은 줄기를 유지한다. 글 제목과 목차의 이름은 각 판을 만든 실행의 시작 이름이다. 안내 문구·항목·출처와 민감 정보 처리는 I절의 내 작업 HTML과 같다.
  - 사람 승인 이력이 있는 판과 승인 단계가 없는 성공 실행의 산출물별 마지막 검사 통과 판을 쓴다. 검수에서 돌려보낸 판은 제외한다. 목차에는 실제 사본이 있는 판만 싣고 승인일 또는 완료일을 적는다. 설치 절차가 승인한 샘플처럼 사본이 없는 판은 목차에서도 뺀다. 문서의 시각은 프로젝트 시간대를 따른다. 리서치의 출처는 제목·주소·읽은 날짜로 적는다. 로그인 증거 인용구는 내보내기와 같이 가린다. 검수 의견에 그 인용구가 들어가면 판정과 시각은 남기고 의견 전체를 “로그인 세션으로 읽은 인용구가 들어 있어 사본에 적지 않는다. 앱에서 본다”로 바꾼다.
  - 실행·검수·승인 기록이 확정되면 프로젝트별로 백그라운드에서 갱신한다. 요청은 사본 쓰기를 기다리지 않는다. `pending=true`는 갱신 대기다. 마지막 채우기를 시작할 때 읽은 로그 위치 뒤에 사본에 반영할 사건이 있으면 이전 결과와 함께 표시한다. 작업자가 바로 종료해도 확정 기록은 디스크에 남는다. 대시보드가 떠 있으면 1초 간격으로 로그를 확인해 빠진 갱신을 예약한다. 한 프로젝트의 로그를 읽지 못해도 다른 프로젝트는 계속 갱신한다. 프로젝트의 처리 위치를 저장하지 못하면 그 프로젝트만 2초부터 최대 60초까지 간격을 두 배씩 늘려 자동으로 다시 시도한다. 공용 목록을 읽을 수 없을 때도 같은 간격으로 다시 확인한다. 같은 오류가 이어지면 추적 기록은 한 번만 남기며 성공하면 대기 간격을 초기화한다. 수동 다시 채우기는 대기 없이 시도한다. 정상 동작 시 다음 확인까지 최대 1초이며 실제 완료 시간은 파일 수와 디스크에 따라 달라진다. 기동 시 따라잡기와 수동 다시 채우기는 보관한 프로젝트도 포함한다. PUT과 다시 채우기는 쓰기를 시도한 뒤 결과를 준다.
  - 앱 안에 폴더 이름과 마지막으로 쓴 파일별 해시를 보관한다. 쓰기 전에는 새 내용의 해시와 직전에 확인한 기존 사본의 해시를 함께 기록한다. 목록 저장과 다음 교체가 연달아 중단돼도 이 기록으로 사본을 알아본다. 파일 목록이 깨지면 원래 목록을 별도로 보관하고 그 뿌리의 `recovered`를 true로 유지한다(평소 false). 파일 목록은 비우고 기존 파일 중 생성할 내용과 일치하는 것만 다시 등록한다. 다른 파일은 덮어쓰지 않고 같은 이름에 다른 내용이 있으면 `preserved`에 남긴다. 일반적인 이름 충돌은 해소될 때까지 `last_error`에도 표시한다. 목록 복구 때만 소유를 확인할 수 없었던 파일은 `preserved`로 알린다. 복구할 때 내용이 달라진 목차·읽어보기도 그대로 둔다. 사용자가 해당 파일을 다른 곳으로 옮기거나 지우면 다음 채우기에서 새로 만든다. 중단 때 남은 숨김 임시 파일은 쓰기 의도에 기록한 이름만 정리한다. 쓰는 도중 끊긴 파일은 일부만 담겨 있어도 정리한다. 완성한 뒤 내용이 바뀌었다면 그대로 둔다.
  - 새 파일은 임시 파일에 끝까지 쓴 뒤 하드링크 또는 기존 파일을 덮지 않는 배타적 이름 변경으로 공개한다. exFAT처럼 두 방법을 모두 거부하는 디스크에서만, 다른 사람이 먼저 만든 파일을 지키기 위해 최종 이름을 배타적으로 선점한 뒤 완성본으로 즉시 교체한다. 그 사이에는 빈 파일이 잠깐 보일 수 있다. 이때 중단되면 선점 예정 기록이 있고, 최종 경로가 빈 일반 파일이고, 기록된 임시 파일의 해시까지 일치할 때만 이어서 교체한다. 이 조건을 확인할 수 없는 기존 파일은 건드리지 않고 `preserved`에 표시한다. 교체 직전에 사용자가 파일을 바꾼 것이 확인되면 선점을 취소해 다음 채우기에서도 보존한다.
- **실행 응답**(`RunReply`): `{ run_id, project, playbook, status, step, reason, kanban_task_id, pipeline_name, pipeline_archived, pipeline_unreadable }`. `reason`은 C.4의 멈춘 사유다.
- **실행**(`Run`): `{ id, project_id, playbook_id, playbook_version, pipeline_id, definition_revision, pipeline_name, pipeline_archived, pipeline_unreadable, instruction_revision, args, origin, request_origin, agent, status, current_step, reason, kanban_task_id, started_at, updated_at, ended_at, active_at }`. `GET /runs/{id}`는 여기에 `steps[]`(`{ step_key, type, status, agent, input_hash, output_path, attempt, error }`, 플레이북 순서)와 CMO 검수(C.6)의 `review`(`ReviewSummary`), `reviews[Review]`(라운드 순)를 더한다.
- **검수**(`Review`): `{ id, run_id, round, versions[{ artifact_id, version }], reviewer, self_review, task_id, status, verdict, outcome, comment, refusal, close_reason{ kind, message }, opened_at, closed_at }`. **검수 요약**(`ReviewSummary`): `{ recorded, current, redo, redo_used, redo_left }`. `recorded=false`는 검수 기록 없음이다: 실행 요약(실행 상세·보드)은 그 실행에 검수가 없을 때, 판 요약(승인 카드 상세)은 그 판을 다룬 검수가 없을 때(업데이트 전에 올라간 옛 판)다. `current`는 그 판(승인 카드 상세) 또는 실행의 마지막 검수, `redo`는 이 실행에서 다시 요청으로 돌려보낸 검수(없으면 null)다. `redo_left`는 지금 실제로 받을 수 있는 다시 요청 수다: 실행이 끝났거나 돌아갈 판단 단계가 없으면(검수 중이면 그 검수 기준) 0이고, 검수 세션의 `haven_review_read`와 같은 값이다. 기록만으로 만든다.

| 메서드와 경로 | 요청 | 응답 |
|---|---|---|
| `GET /folders` | — | `Folders` |
| `PUT /folders` | `{ root }` (절대 경로 또는 `~/…`) | `Folders`. 설정을 저장하고 새 위치를 채운다 |
| `POST /folders/refill` | 생략 또는 `{}`이면 전체, `{ project }`이면 해당 프로젝트만 | `Folders` 전체. 없는 프로젝트는 404 |
| `GET /health` | — | `{ ok, plugin, version, hermes{version, commit, minimum}, haven_home, problems[] }` |
| `GET /enums` | — | `{ enums{이름: 값[]}, labels{값: 화면 표기} }` (`enums.json` 그대로) |
| `GET /custom-tasks` | 쿼리 `include_archived?`(기본 false) | `{ tasks[CustomTask], agents[{ id, name }], read_types[], limits{ name, instruction, sections, title } }` |
| `GET /custom-tasks/{id}` | — | `CustomTask` 상세 |
| `POST /custom-tasks` | `{ request_key, name, agent, instruction, sections[], reads[] }` | `CustomTask` 상세 |
| `PUT /custom-tasks/{id}` | `{ base_revision, name, agent, instruction, sections[], reads[] }` | `CustomTask` 새 판 |
| `POST /custom-tasks/{id}/archive` | `{ base_revision }` | `CustomTask` 보관 |
| `POST /custom-tasks/{id}/restore` | `{ base_revision }` | `CustomTask` 되살림 |
| `GET /pipelines` | 쿼리 `project?`, `include_archived?`(기본 false, true면 보관 포함) | `{ pipelines[Pipeline], can_create, limits }`. `limits`는 `{ name, description, playbooks }`로 이름·설명 글자 수와 작업 수의 상한(40·200·13)이다. 화면은 이 값으로 입력을 막는다 |
| `POST /pipelines` | `{ request_key, name, description, playbooks[] }` 또는 `{ request_key, name, copy_from }`(원본 ID). 키는 영숫자·밑줄·붙임표 1~128자 | `Pipeline`. 같은 키와 본문을 재전송하면 같은 항목의 현재 상태, 다른 본문이면 409 |
| `PUT /pipelines/{id}` | `{ base_revision, name, description, playbooks[] }` | `Pipeline` 새 판 |
| `POST /pipelines/{id}/archive` | `{ base_revision }` | `Pipeline` 보관 |
| `POST /pipelines/{id}/restore` | `{ base_revision }` | `Pipeline` 되살림. 이름 중복은 409 |
| `GET /pipelines/{id}/definitions/{revision}` | — | `{ definition_revision, name, description, playbooks[], archived }`. 작업은 ID 배열. 없는 판은 404 |
| `GET /pipelines/{id}` | 쿼리 `project?` | `Pipeline` |
| `PUT /pipelines/{id}/instructions` | `{ text, base_revision? }`만 허용. 공백만 있으면 빈 글로 저장. `base_revision`은 화면이 읽은 `revisions[0]`(판 없음은 0)이다. 지금 판과 다르고 글도 지금 판과 다르면 409 `{ error, current_revision }`으로 덮어쓰지 않는다. 같은 글이거나 `base_revision`이 없으면 새 판으로 받는다 | `Instruction` 새 판. 전역 설정으로 프로젝트 이벤트는 없다 |
| `GET /pipelines/{id}/instructions/{revision}` | — | `Instruction` 해당 판. 없는 판은 404 |
| `GET /playbooks` | — | `{ playbooks[] }` (`id, version, title, agent, produces[], requires[], args_schema, steps[]`). 기본 작업 13개만 준다. 맨 `custom.run`은 선택할 수 없다. `agent`는 카탈로그의 팀 담당이다. 시작한 실행의 담당은 `Run.agent`로 확인한다 |
| `GET /projects` | — | `{ projects[Project] }`. `Project`: `{ id, slug, name, status, market, currency, timezone, created_at, settings }` |
| `POST /projects` | `{ slug, name, market?, currency?, timezone? }` | `Project` |
| `GET /projects/{id}` | — | `Project` |
| `PATCH /projects/{id}` | `{ name?, status?, market?, currency?, timezone?, settings? }`. `settings.response_format`은 H절의 키 일부(프로젝트 덮어쓰기), `settings.research_browser`는 K절의 브라우저 선택 | `Project` |
| `GET /projects/{id}/team-flow` | 쿼리 `agent?`(담당 ID), `artifact_id?`, `run_id?`, `limit?`(기본 50, 1~100), `cursor?` | `{ items[], next_cursor }` (아래 팀 흐름) |
| `GET /projects/{id}/threads` | — | `{ threads[{ session_id, agent, artifact_id, version, run_id, created_at, direct }] }` |
| `POST /projects/{id}/threads` | `{ session_id, agent?, artifact_id?, version? }`. `agent`는 로스터의 에이전트 ID 또는 프로필 이름, `artifact_id`·`version`은 그 프로젝트에 있는 버전이어야 한다(`version`이 없으면 유효 버전) | `{ session_id, project_id, events[] }` |
| `GET /projects/{id}/artifacts` | — | `{ artifacts[{ artifact_id, type, title, archived, origin_kind, effective_version, versions[{ version, status, effective, stale, stale_reason[], run_id, pipeline_id, instruction_revision, approved_by, read_at, created_at }] }] }` |
| `GET /artifacts/{id}/versions/{n}` | — | `Version` + `{ project_id, data, view_md, approval_id }`. `data`는 `data.json`, `approval_id`는 그 버전의 대기 카드(없으면 null) |
| `POST /artifacts/{id}/versions/{n}/read` | — | `{ artifact_id, version, read_at, events[] }` |
| `POST /artifacts/{id}/archive` | `{ archived? }` (기본 true) | `{ artifact_id, archived, events[] }` |
| `POST /runs` | `{ project, playbook, args?, origin? }` (`origin` 기본 `user`. `sample`은 받지 않는다: 400. `custom.run`과 `perf.summarize`는 채팅 전용으로 409) | `RunReply`. 카드에 실린 실행은 `queued`, 카드 없는 실행은 멈춘 곳의 상태 |
| `GET /projects/{id}/runs` | — | `{ runs[Run] }` (최근 것부터) |
| `GET /runs/{id}` | — | `Run` + `steps[]` |
| `POST /runs/{id}/resume` | `{ args? }` | `RunReply` |
| `POST /runs/{id}/cancel` | — | `RunReply` |
| `POST /runs/{id}/retry-step` | — | `RunReply`. 입력을 기다리는 실행과 정체된 실행(C.1)에 된다 |
| `POST /runs/{id}/skip-step` | — | `RunReply`. 입력을 기다리는 실행과 정체된 실행(C.1)에, 그 단계가 `skippable`일 때만 된다 |
| `GET /inbox` | 쿼리 `project?` | `{ items[], unread[] }` (둘 다 오래된 것부터). 같은 프로젝트에서 생성 시각이 같은 승인 카드는 로그에 생성된 순서로 보여 준다. `items[]`는 내 차례이고 배지·알림은 이것만 센다. `unread[]`는 완료·안 읽음이다: 비게이트 유형(C.2)의 `checked` 버전 가운데 `read_at`이 null인 것(검수 중인 실행(`reviewing`)의 버전과, 그 판을 마지막으로 다룬 검수가 다시 요청(`returned`)이거나 실행 취소로 닫힌(`cancelled`) 버전은 뺀다, C.6) `{ project_id, artifact_id, version, type, title, run_id, since }`(`since`는 버전의 `created_at`, 보관한 산출물은 뺀다). 열어서 읽음 처리(`POST /artifacts/{id}/versions/{n}/read`)하면 빠진다. `approval` 항목: `{ tag, ref{kind:"approval", id}, origin, project_id, status, artifact_id, version, type, title, batch_id, run_id, since }`. `input_needed` 항목: `{ tag, ref{kind:"run", id}, origin, project_id, status, playbook_id, step, reason, title, kanban_task_id, actions[], since }`. `actions`는 그 항목에서 누를 수 있는 것(`retry-step`, `resume`, `skip-step`, `cancel`)이고 `skip-step`은 멈춘 단계가 `skippable`일 때만 들어 있다. `stalled` 항목(C.1의 정체 판정): `input_needed`와 같은 키에 `stall { step_type, threshold_seconds }`를 더한 것이다. `status`는 `running`, `reason`은 null, `since`는 `stalled_since`, `actions`는 `retry-step`, (`skip-step`), `cancel`이다 |
| `GET /approvals/{id}` | — | `Card` + `{ project_id, artifact: Version, changes[{ key, artifact_id, pointer, before_version, before, after_version, after }], evidence_counts{ L0, L1, L2, L3 }, checks{ passed, failed, items[{ rule, field, message }] }, warnings[] }`. `warnings[]`는 그 버전에 실린 경고다(위반과 같은 모양. 전략의 `no_baseline`, 미디어 플랜의 `llm_guess`·`unmeasured`·`undefined_ratio`: L절. 경고를 내지 않는 유형은 빈 목록). `changes`는 근거가 바뀐 필드다(`drifted` 카드가 보여 줄 차이). `review`는 그 카드의 판에 묶인 CMO 검수 요약(`ReviewSummary`, C.6)이다. `evidence_counts`는 그 버전의 사실들이 든 증거를 등급별로 센 것이다(사실 목록이 없는 유형은 null: 화면은 줄을 그리지 않는다). `checks`는 그 버전을 만든 실행의 검사 기록이다(실행이 만든 버전이 아니면 null): `passed`는 통과한 `judge`·`code` 단계 수, `failed`는 반려된 횟수(`check.failed` 줄), `items[]`는 그때의 위반(`rule`은 `단계: 위반 종류`)이다. 저장된 버전은 검사를 모두 통과한 것이므로 `items[]`는 고쳐서 다시 내기 전의 기록이다 |
| `POST /approvals/{id}/approve` | — | `{ id, status, changed[], events[], run }`. 누른 순간 근거가 달라져 있으면 `status`가 `drifted`이고 `changed[]`에 바뀐 근거 키가 온다(승인되면 빈 목록). `run`은 그 카드를 기다리던 실행의 `RunReply`(없으면 null) |
| `POST /approvals/{id}/request-changes` | `{ comment }` | `{ id, status, events[], run }` |
| `POST /approvals/{id}/approve-drifted` | — | `{ id, status, deps_hash_map, events[], run }` |
| `POST /approvals/batch/{batch_id}/approve` | `{ approval_ids[] }` | `{ batch_id, results[{ id, status, changed[] }], events[], runs[RunReply] }` |
| `POST /projects/{id}/exports` | `{ artifact_id, version?, format? }` (`version` 기본 유효 버전, `format` 기본 `csv`) | `{ file, path, format, bytes, artifact_id, version, events[] }` |
| `GET /projects/{id}/exports` | — | `{ files[{ file, bytes, format }] }` |
| `GET /projects/{id}/exports/{file}` | — | 파일 내용 (`text/csv` 또는 `text/html`) |
| `GET /contracts/{name}` | 쿼리 `project?` | `{ name, project, scopes[], effective, global, project_layer, default, versions{global, project}, schema }`. `effective`는 병합된 계약, `global`·`project_layer`는 그 범위의 파일(없으면 null) |
| `PUT /contracts/{name}` | 쿼리 `project?`(주면 프로젝트 덮어쓰기), `{ content, expected_version? }` | `{ name, scope, version, content, events[], pending_projects[] }` |
| `POST /contracts/{name}/vocab` | 쿼리 `project?`, `{ table, code, label? }` (`table`은 어휘 표의 JSON 포인터, 예: `/codes/channel`) | `PUT`과 같다 |
| `POST /contracts/naming/infer` | `{ examples[] 또는 text, level?, project? }` | `{ rules, report{ level, examples, matched, unmatched[], separator, token_count, notes[], changes[], problems[] } }`. 저장하지 않는다 |
| `GET /settings` | — | `{ response_format, team_mode }` (H절) |
| `PUT /settings` | `{ response_format?, team_mode? }` 중 하나 이상. 답변 형식은 키 전부, 운용 방식은 `team` 또는 `solo` | `GET /settings`와 같다. 생략한 항목은 유지하며 다른 키나 잘못된 값은 `400` |
| `GET /agents/{name}/settings` | — | `{ response_format, effective }`. `response_format`은 그 에이전트가 덮어쓴 키만, `effective`는 전역에 덮은 결과. `name`은 로스터의 에이전트 ID |
| `PUT /agents/{name}/settings` | `{ response_format }` (키 일부) | `GET`과 같다 |
| `GET /calc` | — | `{ calculators[{ id, version, title, input_schema, output_schema }] }` |
| `POST /calc/{calculator_id}` | `{ input, project? }` | `{ calculator, output }`. `evidence.match`의 수치 문장 판정과 위반은 L절을 따른다 |
| `WS /events` | — | 이벤트 봉투의 흐름 |

이벤트 봉투: `{ "type", "project_id", "ts", "payload" }`.
`type`: `run.updated`, `step.updated`, `artifact.version_created`, `artifact.status_changed`, `artifact.stale`, `approval.created`, `approval.resolved`, `inbox.changed`, `task.stalled`, `review.opened`, `review.decided`, `review.closed`, `access.changed`, `project.created`, `project.updated`, `sample.seeded`, `artifact.read`, `artifact.archived`, `task.linked`, `thread.linked`, `contract.changed`, `check.failed`, `citation.broken`, `tool.denied`, `export.completed`, `import.completed`, `import.excluded`, `import.restored`, `evidence.saved`, `evidence.level_changed`, `connector.connected`, `connector.disconnected`.
로그의 줄은 그 `action`이 `type`이고 `payload`가 그 줄 그대로다(J절). 코어 쓰기 함수가 돌려주는 `events`와 같은 것이다. 실행은 다른 프로세스(작업자)에서도 돌기 때문에 이벤트 스트림은 각 프로젝트의 `state_log.jsonl`을 따라 읽어 보낸다. `inbox.changed`는 인박스에 영향을 주는 줄(`approval.*`, `run.updated`, `task.stalled`) 뒤에 따라 나가는 파생 이벤트이고 `payload`는 `{}`다. 연동 상태의 변화는 `connector.connected`·`connector.disconnected` 줄로 나간다(M2. 따로 두려던 `connector.status_changed`는 없앴다).

**M2 경로와 페이로드** (M2가 더한 것. M1 표와 같은 규칙이고 테스트가 같은 방식으로 라우터와 대조한다)

| 경로 | 요청 | 응답 |
|---|---|---|
| `GET /connectors` | — | `{ connectors[Connector] }`. 연동 한 개(`Connector`): `{ id, kind, provider, title, login_session, planned, status, account_label, scopes, expires_at, last_checked_at, last_used_at, last_error, command, endpoint, readers }`. 저장된 상태만 읽는다(브라우저를 찾거나 띄우지 않는다). `planned`가 true면 "준비 중"이라 연결할 수 없다. `login_session`이 true면 사용자의 로그인 세션을 쓰는 브라우저다. `readers[]`는 읽기 권한이 있는 에이전트 ID다(이 연동에 의존하는 에이전트) |
| `POST /connectors/{id}/connect` | `{ command?, endpoint? }` (`command`는 Aside·ego CLI의 실행 인자 목록, `endpoint`는 ego의 로컬 CDP 끝점) | `Connector` + `{ hint, events[] }`. 명령과 끝점 중 하나만 지정한다. 시험 후 저장하며 입력 오류나 교체 실패 시 기존 연결을 보존한다. 연결되지 않았으면 `hint`가 할 일을 말한다 |
| `POST /connectors/{id}/test` | — | `connect`와 같다 |
| `POST /connectors/{id}/disconnect` | — | `connect`와 같다. 내장 브라우저는 끊을 수 없다(`409`) |
| `GET /connectors/{id}/domains` | — | `{ allow, block, default_block }`. `allow[]`가 비어 있지 않으면 거기 있는 도메인만 연다. `default_block[]`은 언제나 막히는 기본 차단 목록이다(K절) |
| `PUT /connectors/{id}/domains` | `{ allow[], block[] }` (도메인 이름. 하위 도메인은 저절로 포함된다) | `GET`과 같다 |
| `GET /access` | — | `{ grants[{ agent, connector_id, level, updated_at }], grantable[] }`. 로스터의 에이전트 × 모든 연동. `grantable[]`은 지금 줄 수 있는 수준이다(MVP는 `none`, `read`) |
| `PUT /access` | `{ agent, connector_id, level }` | `{ agent, connector_id, level, updated_at, events[] }`. 회수는 바로, 부여는 다음 세션부터 통한다(B절) |
| `GET /agents` | — | `{ agents[{ id, profile, name, description, builtin, disabled, guard_pending, installed, model, active_runs, access[{ connector_id, level }] }] }`. `name`은 기본 4개 ID에는 [배포된 표시 이름](../desktop/src/agent-names.json)을, 나머지에는 로스터 이름을 반환한다. 기존 사용자 로스터는 다시 쓰지 않는다. `builtin`은 기본 4개인가, `disabled`는 꺼졌는가(사용자가 껐거나 차단 훅 확인 대기), `guard_pending`은 그중 차단 훅 확인 대기인가(F절의 '훅이 비는 창': 켜기가 다시 확인한다), `installed`는 그 Hermes 프로필이 있는가, `model`은 그 프로필의 모델(읽을 수 없으면 null), `active_runs`는 끝나지 않은 실행 수다 |
| `GET /model-options` | `?provider={id}` | Path A 구독 연결 화면의 `{ models[] }`. 에이전트별 조회와 같은 Hermes `/api/model/options` 생성 함수를 쓴다. 해당 구독 행의 모델 이름 중 이용 불가·Claude를 뺀다. 온보딩의 추천 기본값은 에이전트 목록에 추가하지 않는다 |
| `GET /team-models` | — | `{ method, provider, default_model, editable, reason, models[], assignments, has_overrides, bundles, selected }`. 키의 provider는 주소 프리셋 ID(그 밖은 `custom`). 주소·키는 주지 않는다. `assignments`는 켜진 에이전트 ID → 프로필 모델(1인 모드는 CMO 에이전트만), `has_overrides`는 꺼진 에이전트를 포함해 루트 기본값과 다른 배정이 있는가. Path B·미연결·목록 없음은 읽기 전용과 사유 |
| `PUT /team-models` | `{ assignments: { <에이전트 ID>: <모델 이름>, … } }` | 에이전트 1개 이상. 묶음도 미리 본 배정 그대로 보낸다. 부록 A의 시험·저장 뒤 같은 형식으로 다시 읽는다. 형식 오류는 400, 대상·연결·목록·시험·저장 오류는 409와 `{ error }` |
| `POST /agents` | `{ id, name, description? }` (그 밖의 항목은 `400`) | `GET /agents`의 `agents[]` 한 항목. 에이전트를 더한다(B절의 에이전트 관리): 프로필 `haven-<id>`를 만들고 구성한다. 연동 권한은 전부 `none`. 이미 있는 ID·프로필 이름은 `409`, Haven이 설치돼 있지 않으면 `409`. 그 프로필에 차단 훅이 실린 것을 확인할 때까지 꺼진 것으로 다룬다(F절의 '훅이 비는 창'). 확인하지 못하면 `409`이고 에이전트는 `disabled: true`로 남는다(다시 더하지 않고 켠다) |
| `POST /agents/{name}/clone` | `{ id, name, description? }` (`description`이 없으면 원본의 것) | `POST /agents`와 같다. `name`의 모델 이름과 설명을 옮긴 새 에이전트. 권한은 옮기지 않는다 |
| `POST /agents/{name}/disable` | — | `GET /agents`의 `agents[]` 한 항목. 끈다. 끝나지 않은 실행을 맡고 있으면 `409` |
| `POST /agents/{name}/enable` | — | `GET /agents`의 `agents[]` 한 항목. 다시 켠다. 꺼져 있던(또는 확인을 기다리던) 에이전트는 그 프로필에 차단 훅이 실린 것을 확인하고, 확인하지 못하면 `409`(F절). 이미 켜진 에이전트는 확인 없이 그대로 답한다 |
| `GET /agents/{name}/instructions` | — | `AgentInstructions`: `{ agent, max_length, editable, current, revisions[{ revision, saved_at, empty, first_line }], delivery{ status, revision, at, message, can_redeliver }, import_candidate, instruction_error? }`(H절). 저장한 적이 없으면 `current`는 null이고 `revisions`는 비어 있다. 아무것도 쓰지 않는다 |
| `GET /agents/{name}/instructions/{revision}` | — | `{ revision, saved_at, personality, rules }`. 없는 판은 `404` |
| `PUT /agents/{name}/instructions` | `{ personality, rules, base_revision }` (셋 다 필수. 각 칸 4,000자, `base_revision`은 읽은 판 번호이고 저장한 적이 없으면 0) | `AgentInstructions`. 두 칸을 한 판으로 저장하고 전달한다. 두 칸을 비우면 빈 판이다. 그 사이 다른 글이 저장됐으면 `409` `{ error, current_revision }`. 전달만 실패하면 `200`이고 `delivery`가 까닭을 말한다 |
| `POST /agents/{name}/instructions/restore` | `{ revision, base_revision }` | `PUT`과 같다. 옛 판의 내용으로 새 판을 만든다. 옛 판은 지우지 않는다 |
| `POST /agents/{name}/instructions/deliver` | — | `AgentInstructions`. 지금 판을 다시 전달한다. 판은 늘지 않는다 |
| `GET /projects/{id}/evidence` | — | `{ evidence[Evidence] }` (읽은 순서). 증거 한 개(`Evidence`): `{ id, project_id, source_type, source_uri, via, sensitive, captured_at, snapshot_path, content_hash, level, title }` |
| `GET /evidence/{id}` | — | `Evidence` + `{ meta{ final_url, links[], fallback, error }, text, calc, intact, verified_files[], has_snapshot, has_screenshot, cited_by[{ artifact_id, version, claim_id, text, quote }] }`. `text`와 `meta`·`title`은 남의 페이지에서 온 데이터다: 화면은 글로만 그린다. `intact`가 false면 파일이 저장한 뒤 바뀐 증거다(B절의 `content_hash`와 다름). 가져온 파일(`local_file`)은 `text`가 null이고 `meta.import`에 가져오기의 기록이 있다(B절). 계산 증거(`calc`)는 `text`가 null이고 `calc`에 그 계산의 기록 `{ calculator_id, calculator_version, channel, input_evidence_id, input_content_hash, params, output }`이 있다(계산 증거가 아니거나 파일이 바뀐 증거는 null). `verified_files[]`는 기록한 해시로 확인된 파일 이름이다(바뀐 증거는 빈 목록). `cited_by[]`는 이 증거를 든 유효 버전의 사실과 그 인용구다(인용구의 자리는 `text` 안에서 찾는다) |
| `POST /evidence/{id}/confirm` | — | `Evidence` + `{ meta, text, calc, intact, verified_files, has_snapshot, has_screenshot, events[] }`. 사용자의 "확인함": 등급이 L3이 된다. 파일이 저장한 뒤 바뀐 증거는 확인할 수 없다(`409`) |
| `GET /evidence/{id}/snapshot` | — | 저장한 원문 HTML을 `text/plain`으로(첨부. 화면이 문서로 열지 않는다). 로그인 세션으로 읽은 증거에는 없다(`404`) |
| `GET /evidence/{id}/screenshot` | — | `image/png`. 없으면 `404` |
| `GET /projects/{id}/trust` | — | `{ window_days, contract_pass_rate, evidence_ratio, unmeasured }`. 두 비율은 `{ count, total, rate }`이고 분모가 0이면 `rate`가 null이다(산식은 L절). `unmeasured`는 미측정·추정 건수 `{ count, llm_guess, not_measured, plans }`다(L절): `llm_guess`는 추정 가정치 수, `not_measured`는 측정값이 아닌 증분 계수 수, `count`는 둘의 합, `plans`는 센 유효 미디어 플랜 수. 유효 미디어 플랜이 없으면 null이다(0건과 다르다) |
| `GET /projects/{id}/board` | — | `{ cards[{ run_id, project_id, playbook_id, agent, pipeline_name, pipeline_archived, pipeline_unreadable, origin, status, step, reason, tag, kanban_task_id, artifacts[{ artifact_id, version, type, title, status }], started_at, updated_at, ended_at, review, lane, flag, turn, block_kind, step_known }] }` (최근에 시작한 것부터). `review`는 그 실행의 검수 요약(`ReviewSummary`, C.6)이다. 작업 보드가 그릴 실행들이고 칸반 카드 없는 실행도 들어 있다. `tag`는 그 실행이 인박스에 올라 있을 때의 태그다(없으면 null). `lane`(열)·`flag`(표시, 없으면 null)·`turn`(내 차례)·`block_kind`(`flag=blocked`일 때 카드의 막힘 사유, 아니면 null)·`step_known`(열을 표에 있는 단계로 정했거나 단계와 무관하면 true)은 C.1의 "작업 보드의 열"대로 플러그인이 정한다. 화면은 열을 다시 계산하지 않는다 |
| `GET /threads` | 쿼리 `project?`, `agent?`(프로필 이름), `artifact_id?` | `{ threads[{ project_id, session_id, agent, artifact_id, version, run_id, created_at, direct, last_message_at? }] }` (연결이 최근인 것부터). 채팅 3축(B절)의 목록이다: 프로젝트 축은 `project`, 에이전트 축은 `agent`, 산출물 축은 `artifact_id`로 거른다 |

`bundles`는 `quality`(품질 우선, 모두 상위), `balanced`(균형, CMO·리서치 에이전트는 상위 모델, 퍼포먼스·콘텐츠 에이전트는 가벼운 모델), `economy`(절약, 모두 가벼운 모델)별 `{ assignments, reason }`이다. 만들 수 없으면 배정은 null이고 사유가 있다. 목록이 두 개 미만이거나 필요한 등급·역할을 모르면 만들지 않는다. 직접 입력 주소와 미분류 공급자는 직접 선택만 지원한다. 등급 근거는 `plugin/haven_marketing/team_models.py`의 표에 있다. Hermes의 가격과 계정 이용 등급은 품질 등급이 아니다. `selected`는 현재 배정과 같은 묶음 ID(동일할 때 위 순서), 없으면 null(직접 고름)이며 저장하지 않는다. 절약 묶음의 품질 안내에는 “전략·조사 품질이 낮아질 수 있습니다”만 쓴다(PRD §5.4).

`scripts/e2e-team-models.sh`는 v0.3.1 자료와 로컬 고정 응답 서버로 검증한다. 격리한 사본에서만 OpenAI 프리셋을 그 서버로 연결한다. `ui/test/team-models.json`은 그 실행에서 얻은 모델 목록과 배정·거부 응답이다. 실계정의 목록·등급과 실제 모델 품질 차이는 미검증: 실계정 필요.

**M3 경로와 페이로드** (M3가 더한 것. 위 두 표와 같은 규칙이다. 경로는 `test_rest_api.py`가, 페이로드는 `test_imports.py`와 `test_mix_plan.py`가 이 표와 대조한다)

| 경로 | 요청 | 응답 |
|---|---|---|
| `GET /projects/{id}/performance` | 쿼리 `date_from?`, `date_to?`(YYYY-MM-DD, 양끝 포함). 날짜 오류·역순은 422 | `{ state, currency, files[], excluded[], currency_mismatch[], damaged[], overlaps[], available, period, output }`. I절의 파일 선택 결과. `ready`에서만 `output`이 L절의 `perf.overview` 출력이다. 자료가 없는 `empty`, 겹치는 `overlap`에서는 null이다 |
| `GET /projects/{id}/imports` | — | `{ imports[{ evidence_id, level, captured_at, kind, file_name, currency, rows, bytes, rounded, warnings[], summary, excluded }], columns{ <종류>: [{ name, type, required }] }, presets[{ id, title, verified }], limits{ bytes, rows, columns, cell_chars } }`. 그 프로젝트가 가져온 파일들(읽은 순서)과 가져오기 화면이 그릴 것(I절의 표준 열, 매핑 프리셋, 상한) |
| `POST /projects/{id}/imports/{evidence_id}/exclude` | — | `{ evidence_id, excluded }`. 성과 CSV를 대시보드·성과 요약과 미디어 플랜 기본 선택에서 뺀다(true). 증거와 기존 플랜·계산 기록의 저장 검사는 그대로다. 두 경로 모두 없는 증거는 404, 성과 CSV가 아니면 409다 |
| `POST /projects/{id}/imports/{evidence_id}/restore` | — | `{ evidence_id, excluded }`. 다시 넣는다(false). 같은 선택을 반복해도 기록을 늘리지 않는다 |
| `POST /projects/{id}/imports` | `{ kind, file_name, content_base64, currency, mapping?, preset?, constants?, channel_map?, dry_run? }`. `kind`는 `performance`, `lift_two_group`, `lift_geo`(I절 (1)~(3)). `content_base64`는 파일의 바이트다. `currency`는 **사용자가 매핑 화면에서 확인한 그 파일의 금액 통화**(ISO 4217, 대문자 세 글자)다: 세 종류 모두, 미리보기에도 있어야 한다(없거나 모양이 틀리면 `400`). 프로젝트의 통화와 다르면 `422`(`currency_mismatch`, `field`가 `/currency`)이고 저장하지 않는다(환산하지 않는다). `mapping`은 `{ 표준 열: 원본 열 }`, `preset`은 프리셋 ID, `constants`는 파일에 없는 열의 고정 값(성과 CSV의 `channel`만), `channel_map`은 `{ 원본의 채널 값: 채널 코드 }`. 요청이 정한 것이 프리셋보다 먼저다(I절) | `{ kind, file_name, bytes, encoding, columns[], mapping, constants, channel_map, currency, unmapped[], missing[], rows, rounded, rounded_cells[{ line, column, from, to }], warnings[], summary, preview[], dry_run, evidence_id, level, events[] }`. `dry_run`이 true면 검증과 미리보기만 하고 저장하지 않는다(`evidence_id`가 null: 화면이 매핑을 확인받는 단계). 이때 매핑이 더 필요한 표준 열(원본 열을 찾지 못한 필수 열, 후보가 여럿이라 고르지 못한 열)은 오류가 아니라 `missing[]`으로 돌아온다(프리셋이나 열 이름이 맞지 않은 파일은 매핑 화면으로 간다. 줄은 아직 검증하지 않아 `preview`가 비고 `rows`는 읽은 줄 수다). `dry_run`이 아닌데 그런 열이 있으면 `422`(`missing_column`, `ambiguous_column`)다. 금액 열의 이름이 다른 통화를 밝힌 파일은 미리보기에서도 `422`(`currency_mismatch`)다(보조 검사, I절). 저장하면 증거(`local_file`, L1)가 생기고 `evidence.saved`와 `import.completed` 줄이 남는다. 검증 오류는 `422`와 `violations[]`(위반의 모양에 `line`(파일의 줄 번호), `column`(표준 열)을 더한 것. 100건까지)로 돌아오고 아무것도 저장되지 않는다. 응답의 `currency`는 그 파일의 금액 열이 적힌 통화다(사용자가 확인한 통화 = 가져올 때의 프로젝트 통화. `table.json`에도 남는다). 깨진 base64, 없는 `kind`·프리셋·표준 열, 타입이 틀린 옵션(`dry_run`이 참·거짓이 아님, `mapping`·`constants`·`channel_map`이 글의 객체가 아님), 같은 열을 `mapping`과 `constants`로 함께 정한 요청은 `400`이다 |
| `POST /artifacts/{id}/revisions` | `{ base_version, total_budget?, channels?[{ channel, share?, min_share?, max_share?, assumptions?{ cpm?, ctr?, cvr?, aov?, incrementality? } }], apply_lift?{ artifact_id, acknowledge_warnings? } }`. 미디어 플랜만 받는다. `base_version`은 그 산출물의 가장 최근 버전이어야 한다. `channels[]`는 고칠 채널만, 채널마다 한 번 적는다(없는 채널은 `422`: 채널을 더하거나 빼는 것은 `mix.plan`을 다시 돌리는 일이다. 같은 채널을 두 번 적으면 `400`). 가정치는 수 하나이고 `aov`·`incrementality`는 null로 비울 수 있다. `total_budget`, `channels`, `apply_lift` 가운데 하나는 있어야 한다 | `{ artifact_id, version, approval_id, status, warnings[], events[] }`. **모델을 부르지 않는다. 실행도 만들지 않는다.** 고친 입력으로 계산기(`mix.allocate`, `mix.forecast`)를 다시 돌린 새 버전을 저장하고(저장 검사는 `mix.plan`과 같다) 승인 카드를 올린다(`status`는 카드의 상태). 이전 버전은 바뀌지 않는다. 값이 달라진 가정치는 출처가 `user_input`이 되고, 손대지 않은 값은 출처와 근거를 그대로 가진다. `apply_lift`는 그 증분 분석(유효 버전)의 채널의 증분 계수를 그 분석의 값으로 바꾸고 출처를 `measured`로 한다(flow 6-9). 분석 결과에 경고가 있으면 `acknowledge_warnings: true`가 있어야 반영한다(없으면 `422`, `violations[0].kind`가 `needs_acknowledgement`이고 `allowed`에 경고 종류가 실린다: 화면의 확인 절차). 새 버전은 고친 버전이 읽은 근거(`deps_hash_map`)를 그대로 물려받는다: 그 뒤에 상위(브리프, 전략, 증분 분석)가 바뀌었으면 새 버전의 카드는 `drifted`로 올라와 일반 승인이 되지 않는다(`status`가 `drifted`. 사용자가 그대로 승인하거나 다시 만든다). `apply_lift`로 다시 읽은 증분 분석만 읽은 그 버전의 해시가 되고, 증분 계수가 바뀌거나 지워진 채널의 종전 증분 분석은 근거에서 빠진다. 저장 검사 위반은 `422`(`violations[]`), 계산기가 받지 않는 값(자릿수를 넘는 수, 범위 밖, 결과를 정확히 담을 수 없는 크기)은 `422`(`problems[]`), 최근 버전이 아니거나 미디어 플랜이 아니면 `409`, 본문 형식이 틀리면 `400`이다. 같은 버전을 보고 고친 두 요청은 하나만 버전을 만든다: 최신 버전의 비교는 버전 번호를 매기는 같은 잠금 안에서 하고, 늦은 쪽은 `409`이며 버전도 카드도 생기지 않는다. (버전을 만든 뒤 카드를 만들기 전에 다음 요청이 더 새로운 버전을 만든 드문 경우에는 앞 요청도 `409`다: 그 버전은 카드 없이 남고, 그 내용을 읽고 만든 최신 버전의 카드 하나가 기다린다.) 화면의 즉시 재계산(저장 전 미리보기)은 `POST /calc/mix.allocate`·`mix.forecast`를 쓴다 |

**M4 경로와 페이로드**

| 메서드와 경로 | 요청 | 응답 |
|---|---|---|
| `POST /projects/{id}/assets/sources` | `{ content_base64 }` 원본·로고·가져올 파일마다 한 번 | `{ source_id, width, height, bytes }` |
| `GET /projects/{id}/assets` | — | `{ assets[] }` 각 버전의 Version에 data와 image_url을 더한다 |
| `GET /projects/{id}/assets/{creative_code}/versions/{n}/image` | — | `image/png`, nosniff, private no-store |
| `GET /content/catalog` | — | `{ angle_type, copy_format, copy_frame, template_id }` |

기존 범용 경로(M1 표)의 M4 사용법

| 메서드와 경로 | 요청 | 응답 |
|---|---|---|
| `GET /contracts/brand_kit?project=<id>` | — | M1 계약 조회 형식. 이전 키트가 유효하지 않으면 422에 기존 project_layer와 migration 안내를 함께 준다 |
| `PUT /contracts/brand_kit?project=<id>` | `{content, expected_version?}` 프로젝트 범위만 허용한다. 로고가 없으면 file을 생략한다 | M1 계약 저장 형식 |
| `POST /calc/copy.qa` | `{project,input:{channel,placement,format,variants[]}}` 변형은 `{hook,body,cta}` 또는 `{sections[{heading,body}]}`이고 각 줄은 L절 형식이다 | `{calculator,output:{ok,counts,overlaps[{left,right,percent}],violations}}` 번호는 0부터 센다 |
| `POST /calc/image.qa` | `{project,input:{content_base64,template_id?,hook?,body?}}` 합성 레이어를 대조할 때는 세 문자열을 모두 준다 | `{calculator,output:{ok,width,height,bytes,format,manual_review,violations}}` |
| `POST /calc/image.compose` | `{project,input:{content_base64,template_id,hook,body}}` | `{calculator,output:{content_base64,qa}}` 합성 PNG와 image.qa 결과다 |
| `POST /runs` | `{project,playbook,args}` 아래 인자 목록을 따른다 | RunReply |
| `POST /approvals/batch/{batch_id}/approve` | `{approval_ids[]}` 선택한 카드 ID를 보낸다 | M1 묶음 승인 형식 |

- 실행 인자는 `content.plan {strategy_id?, request?, angle_type?}`, `copy.write {plan_id?, count?, frame?, request?}`(count는 사용자만 지정, 기본 2개), `creative.brief {plan_id?, copy_id?, request?}`다. artifact_id를 주면 시작·재개 전에 같은 프로젝트에서 보관하지 않은 동일 유형의 수정 대상인지 검사한다. 새로 만들 때는 생략한다.
- `asset.compose {creative_brief_id?, source_id}`는 브리프에 지정한 템플릿마다 한 장씩, `asset.import {source_ids[]}`는 폴더에서 올린 원본 1~10장을 묶는다. 수정 요청 후에는 같은 순서와 수량으로 원본을 바꿔 재개한다. 이미 승인한 항목은 그대로 둔다.
- 예약 열과 충돌하는 이전 naming_rules도 조회 시 422와 기존 global·project_layer 및 migration을 준다. 해당 범위에서 토큰과 단계 순서를 함께 수정한다.
- 이전 브랜드 키트의 로고 경로는 열지 않는다. 422 응답의 project_layer에서 version을 expected_version으로 옮긴다. 로고를 다시 업로드한 source_id로 file을 바꾸거나 file을 생략하고, 지원하지 않는 글꼴은 default로 바꾼 뒤 나머지 설정을 포함해 PUT한다.
- 소재 버전은 일반 조회, 에이전트 읽기, 승인 카드, 근거 대조와 내보내기에서도 경로와 data.json의 기록된 해시를 검사한다. 내보내기 경로의 심볼릭 링크는 쓰기와 다운로드에서 거부하고 파일 목록에서 제외한다.
- 소재 코드는 프로젝트마다 다시 시작한다. M1 산출물 버전 조회·읽음·보관은 `?project=<id>`로 구분한다. 생략하고 같은 ID가 여럿이면 409다.

`GET /threads`의 `last_message_at`은 직접 연결에만 붙이는 읽기 전용 값이다. 해당 프로필의 Hermes 표시 기록에서 마지막 사용자·답변 메시지의 시각(Unix 초)을 세션별로 모은다. 없거나 읽지 못하면 필드를 생략한다. 화면은 이 값이 없을 때만 연결 시각으로 정렬한다. `created_at`, 직접 연결 여부, 로그는 바꾸지 않는다.

칸반과 채팅 스트림은 Hermes API를 그대로 쓴다.

- 작업 보드는 Hermes 칸반 API를 읽지 않는다. 플러그인이 끝나지 않은 실행의 카드 상태(`status`, `block_kind`)를 직접 읽어 `GET /projects/{id}/board`의 열에 반영한다(C.1).
- 버전별 대화는 그 버전의 `run_id`에 연결된 세션과 `artifact_id`·`version`이 일치하는 연결을 함께 찾는다. Hermes 기록은 `GET /api/sessions/{session_id}/messages?profile={프로필 이름}&inline_images=false`의 `messages[]`다. 최근 대화의 첫 요청을 따로 확인할 때만 같은 경로 뒤에 `&order=oldest&limit=8`을 붙인다. 데스크톱은 게이트웨이가 보고한 해당 프로필로 티켓을 받는다.
- 채팅은 `/api/ws`(JSON-RPC, `interactive` 티켓)다. 화면은 프로젝트 안에서 세션을 만들면 첫 메시지를 보내기 전에 `POST /projects/{id}/threads`로 그 세션을 프로젝트에 잇는다(B절의 프로젝트 축, 답변 형식의 프로젝트 설정이 그 세션에 적용된다).

**에이전트 도구** (플러그인이 등록, 프로필별로 허용)

| 도구 | 쓰는 에이전트 | 하는 일 |
|---|---|---|
| `haven_start` | CMO (채팅 세션. 카드를 맡은 작업자 세션에는 보이지 않는다) | 플레이북과 인자로 실행을 만들고 담당 에이전트의 칸반 카드를 만든다. `{ playbook, project, args, pipeline? }`. 사용자가 「이름」 파이프라인을 지목하면 `pipeline`에 이름만 넘긴다. 이름은 열거형으로 고정하지 않는다. 실제 귀속 이름과 권장 순서(`recommended_order`, 작업 제목 배열)를 돌려준다. CMO가 일을 위임하는 길은 이것 하나다 |
| `haven_next` | 담당 에이전트 | 현재 단계의 지시·입력·스키마를 받는다. `code`·`call` 단계는 이 안에서 실행된다 |
| `haven_submit` | 담당 에이전트 | 현재 `judge` 단계의 결과를 낸다. 검증 실패 시 위반 내용이 돌아온다. 결과를 적기 전에 쓰기 잠금 안에서 단계와 시도 수를 다시 본다: 겹쳐 들어온 결과 가운데 늦은 것은 받지 않는다(반려 하나가 시도 하나다) |
| `haven_read` | 전원 | 산출물 유효 버전과 증거를 읽는다. `{ project, artifact_id?, version?, evidence_id? }`. `artifact_id`가 없으면 산출물 목록. 증거는 `{ evidence_id, level, source_uri, via, sensitive, captured_at, intact, error, content }`이고 `content`는 K절의 신뢰할 수 없는 데이터 포장이다. `intact`가 false인 증거(파일이 저장 뒤 바뀜)는 사실의 근거로 쓸 수 없다 |
| `haven_review_read` | CMO 검수 카드의 작업자만(C.6) | 그 카드의 열린 검수 자료: `{ review_id, read_token, run_id, project, playbook, round, redo_left, redo_unavailable, self_review, request_origin, request, args, results[{ artifact_id, version, type, title, status, stale, stale_reason, data }], checks[{ step, type, status, attempt }], check_summary, instruction, how }`. 끝난 검수면 오류 |
| `haven_review_submit` | CMO 검수 카드의 작업자만(C.6) | `{ verdict(pass|redo), comment, read_token }` → `RunReply` + `review{ id, verdict, outcome, refusal }`. 승인이 아니다. 받지 않은 다시 요청은 `outcome=forwarded`와 `refusal`로 돌아온다. `read_token`이 그 검수의 `haven_review_read` 응답 값과 다르면(자료를 읽지 않았으면) 판정하지 않는다 |
| `haven_research_open` | 전원에게 보이고, 부를 때마다 권한표로 확인한다(읽기 권한이 없으면 거부하고 `tool.denied`를 남긴다) | K절의 `open`. `{ project, url, screenshot? }` → `{ evidence_id, level, url, final_url, via, sensitive, fallback, content }`. 그 페이지만 못 읽었으면 `{ evidence_id, level: "L0", url, via, error }` |

**도구 정책** (모든 Haven 프로필: 기본 4개와 사용자가 더한 에이전트. 판정은 호출마다 한다(B절의 에이전트 관리). **기본 거부**: 아래 "허용" 줄에 없는 도구는 `pre_tool_call` 훅이 거부하고 `tool.denied` 줄을 남긴다. Hermes가 나중에 더하는 도구, MCP 도구, 누가 프로필 설정에서 다시 켠 도구셋의 도구도 같다. 사용자의 다른 프로필은 건드리지 않는다. 목록의 원본은 `plugin/haven_marketing/__init__.py`이고 테스트가 이 표와 대조한다)

| 묶음 | 도구 | 프로필 설정 |
|---|---|---|
| 허용: Haven 도구 | `haven_start`, `haven_next`, `haven_submit`, `haven_read`, `haven_research_open`, `haven_review_read`, `haven_review_submit` | 플러그인이 등록한다. 도구마다 호출자 검사가 따로 있다(위 표) |
| 허용: Hermes 도구 | `clarify`, `todo_list`, `skills_list`, `session_search`, `kanban_show`, `kanban_list`, `kanban_heartbeat`, `kanban_comment` | 사용자에게 묻기, 세션 안의 메모, 스킬 목록·지난 세션·칸반 조회, 카드에 진행 알리기다. 스킬 글을 여는 `skill_view`는 막는다: 기본 스킬 팩(PRD §6.5)은 목록의 설명 줄이 가리키는 플레이북으로 들어가고, 글 전체는 사용자가 슬래시 호출이나 화면의 스킬 탭으로 연다. Hermes의 칸반 목록 조회는 기한이 된 카드를 준비 상태로 올릴 수 있다. `kanban_comment`는 자기가 맡은 카드에만 된다(`task_id`가 그 작업자의 카드이고 `board` 인자가 없을 때). 맡은 카드가 없는 채팅 세션에서는 거부한다: Hermes는 댓글을 다음 작업자의 시스템 프롬프트에 넣으므로 남의 카드에 지시문을 남기지 못하게 한다 |
| 조건부 허용: Haven 실행이 실리지 않은 카드의 작업자 | `kanban_complete`, `kanban_block`, `kanban_schedule`, `kanban_request_review`, `kanban_request_changes` | 실제로 맡은 카드에서만 허용한다. 다른 카드나 별도 보드를 지정하면 거부한다. Haven 실행이 실린 카드의 작업자가 부르면 거부한다(Haven이 대신 부른다, C.1) |
| 잠금 (권한 화면에서도 켤 수 없다, PRD §3.2) | 도구셋 `terminal`, `code_execution`, `file`의 도구 전부 | `agent.disabled_toolsets`에서도 끈다 |
| 거부: 도구가 전부 막히는 도구셋 | 도구셋 `delegation`, `cronjob`, `memory`, `project`, `catalog`, `browser`, `connections`, `web`, `search`, `vision`, `tts`, `image_gen`, `computer_use`, `video`, `video_gen`, `x_search`의 도구 전부 | `agent.disabled_toolsets`에서도 끈다(모델에게 보이지 않는다). `connections`(`manage_connections`)는 MCP 서버 설치 = 임의 명령 실행이고, `browser`의 `browser_exec`는 호스트에서 임의 코드를 돌리며 `browser_vault`는 저장된 로그인을 채운다. `web`·`search`는 Haven 리서치 도구 밖의 외부 읽기다 |
| 거부: 그 밖 전부 | `skill_manage`, `kanban_create`, `kanban_unblock`, `kanban_link`, `kanban_attach`, `kanban_attach_url`, `kanban_attachments`, 도구셋 `desktop_ui`(`read_terminal`, `close_terminal`, 미리보기·창 제어 등)의 도구, 이름을 적지 않은 모든 도구 | `skills`·`kanban` 도구셋은 허용하는 도구가 함께 있어 끄지 않는다. `desktop_ui`는 Hermes가 앱 채팅 세션(`source=gui`)에 프로필 설정과 무관하게 넣으므로 끌 수 없다: 모델에게 보이지만 호출은 훅이 거부한다. `kanban_create`는 작업자가 아무 프로필(잠금이 없는 사용자의 프로필 포함)에게 카드를 위임하는 길이다. Haven은 카드를 Hermes 칸반 저장소에 직접 만든다 |

**훅이 비는 창** (Hermes 1.0.2. 재적재 중에 훅이 비는 것은 Hermes 코어의 순서라 Haven이 없애지 못한다): Hermes는 한 프로필의 플러그인을 강제로 다시 실을 때 전부 내린 뒤 다시 싣는다. 그 사이 그 프로필에서 나간 도구 호출에는 `pre_tool_call` 훅이 불리지 않는다. 다시 싣는 계기는 `reload-plugins` 제어 동사(그 프로필에 플러그인을 설치·켜기·갱신하면 Hermes가 보낸다)와 Hermes가 스스로 하는 플러그인 갱신이다. 길이는 격리 설치에서 한 번에 0.19초였다(실제 Hermes에서 다섯 번 잰 중앙값, 재적재 전체는 0.26초. 재적재를 붙잡아 두고 `skill_manage`를 부르면 훅 수 0, 차단 없음으로 재현된다). 새 프로필은 만든 직후 이 재적재를 서너 번 겪는다: Hermes가 기본 플러그인을 뒤에서 마저 깔며(약 16초) 하나 깔 때마다 떠 있는 게이트웨이에 다시 싣게 한다.

- 이 창에서도 막히는 것: `agent.disabled_toolsets`로 끈 도구셋(위 표의 잠금 줄과 "도구가 전부 막히는 도구셋" 줄)의 도구. 모델에게 보이지 않고 훅과 무관하다.
- 이 창에서 막히지 않는 것: 위 표의 "거부: 그 밖 전부" 가운데 모델에게 보이는 도구(`skill_view`, `skill_manage`, `kanban_create`·`kanban_unblock`·`kanban_link`·`kanban_attach`·`kanban_attach_url`·`kanban_attachments`, 앱 채팅 세션의 `desktop_ui`, 그 프로필에 켜진 다른 플러그인·MCP의 도구), 자기 카드 밖의 `kanban_comment`, 꺼진 에이전트의 허용 도구. Haven 도구는 같은 재적재로 함께 내려가 있어 부를 수 없다.
- Haven이 하는 일: 차단 훅이 실린 것을 확인하지 못한 프로필을 설치 기록(`state.json`의 `guard_pending`, 프로필 이름 목록. 비면 키가 없다)에 적고, 거기 있는 동안 꺼진 것으로 다룬다(일을 위임하지 않고, 훅이 도는 동안에는 도구가 전부 막히고, `GET /agents`는 `disabled: true`로 보인다). 사용자가 끄는 것(로스터의 `disabled`)과는 따로다. 로스터에 없는 에이전트에게도 일을 위임하지 않는다.
  - 설치·갱신·제거와 에이전트 추가·켜기는 설치 기록을 읽기 전부터 변경을 저장하거나 기록을 지울 때까지 같은 Haven 잠금을 잡는다. 추가·복제는 로스터에 이름을 올리기 전에, `hermes haven setup`은 새 프로필을 만들기 전에 보류 목록에 적는다. 보류 기록을 쓰지 못하면 새 에이전트를 등록하지 않는다.
  - 두 경로 모두 프로필을 만들어 플러그인 연결과 금지 도구셋을 쓴 다음, Hermes의 기본 플러그인 설치가 끝나기를 기다리고(한도 300초, Haven 잠금 밖), Haven 잠금을 다시 잡아 기록을 다시 읽은 뒤 보류 목록에 남아 있는 프로필만 확인하고 뺀다. 기다리는 동안 켜기가 먼저 확인한 프로필은 다시 싣지 않는다. 설치가 제거되어 기록이 사라졌으면 실패한다(더하기는 `409`).
  - 프로필을 확인하는 조건은 세 가지다. 프로필이 Haven이 만든 그 폴더다(기록의 폴더 식별자), 잠금이 다 쓰였다(플러그인 연결, 플러그인 켜짐, 금지 도구셋 꺼짐), 떠 있는 게이트웨이가 그 프로필의 플러그인을 한 번 다시 싣고 Haven의 `pre_tool_call` 훅이 실렸다고 답했다. 게이트웨이는 프로필 폴더가 생기자마자 그때의 설정으로 플러그인을 싣기 때문에, 이 재적재가 없으면 Haven이 뒤에 쓴 플러그인 연결이 그 게이트웨이에 반영되지 않을 수 있다. 떠 있는 게이트웨이가 없으면 앞의 둘만 본다(다음에 뜰 때 프로필 설정대로 싣는다).
  - 확인하지 못하면 기록에 남는다. 더하기는 `409`, `setup`은 실패로 끝나고, 다시 돌린 `setup`과 켜기가 남은 프로필만 다시 확인한다. 확인이 끝나도 사용자가 그새 꺼 둔 에이전트는 켜지 않는다. 켜기는 꺼져 있거나 기록에 남은 에이전트에만 확인을 한다: 이미 켜진 에이전트는 그대로 답한다(확인이 곧 재적재 한 번이고 그동안 훅이 비기 때문이다). 확인과 켜기는 Haven 잠금 안에서 하므로 동시에 온 켜기 둘에 재적재는 한 번이고, 그 사이에 온 끄기는 뒤에 적용된다.
- 남는 노출: (1) 이미 켜진 에이전트의 프로필이 나중에 다시 실릴 때마다 같은 길이의 창이 열린다. 그 순간에 나간 호출만 위 "막히지 않는 것"에 닿는다. (2) 프로필을 만드는 동안(게이트웨이가 새 폴더를 싣기 시작한 때부터 Haven이 설정을 쓸 때까지. 격리 설치의 두 실행에서 11초와 12초였다. Hermes의 프로필 생성이 기본 플러그인 일부를 기다리는 시간이다)에는 금지 도구셋도 아직 꺼지지 않았고 Haven 플러그인도 연결되지 않았다. 이 동안 Haven은 그 에이전트에게 일을 위임하지 않지만(`guard_pending`에 있다), 사용자가 `hermes -p <프로필>`로 직접 연 세션은 막지 못한다.
- 검토한 대안: 새 프로필에서 Hermes의 지연 설치(`security.allow_lazy_installs`)를 꺼서 만든 직후의 재적재를 없애는 것. 실행으로 확인하지 않았고 모델 제공자를 포함한 기본 플러그인이 깔리지 않게 되므로 쓰지 않는다.

외부로 나가는 읽기는 Haven 리서치 도구(`haven_research_open`, K절) 하나이고 연동 권한표(§4.4)를 거친다. Hermes의 브라우저·웹 도구는 권한표로 켤 수 없다.

위임은 `haven_start` 하나로 한다: CMO가 실행을 만들면 담당 에이전트의 칸반 카드가 생기고 Hermes 디스패처가 그 에이전트를 띄운다. Hermes의 `delegate_task`는 Haven 실행 밖에서 하위 에이전트를 만들어 계약 검사와 승인을 비켜 가므로 쓰지 않는다.

활성 CMO 프로필과 같은 세션에 다른 프로젝트의 직접 연결이 있으면 `haven_start`는 원문을 읽거나 실행·카드를 만들기 전에 거절한다. 직접 연결이 없는 CLI 채팅은 기존처럼 프로젝트를 지정할 수 있다. `haven_read`로 생긴 연결은 직접 연결에 해당하지 않는다.

위임 전에 대상·범위·예산·기간을 좁히거나 바꿀 때 CMO는 대화에서 먼저 묻고 답을 기다린다. 입력 필요는 실행이 있어야 만들 수 있다. 이 질문과 첫 응답은 모델에 주는 지시로, 코드가 준수를 보장하지 않는다. 실제 모델의 준수는 미검증: 실키 필요.

**팀 흐름 응답**은 다음과 같다.

- 항목 공통 키는 `{ seq, kind, ts, agent, run_id, artifact_id, version, artifacts }`다. 시각은 UTC ISO 8601, 없으면 null이다. 최신 시각부터, 동시각은 로그 순번 역순, 같은 순번 안에서는 kind 역순이며 시각 없는 항목은 마지막이다. 다음 쪽은 같은 필터와 `next_cursor`로 읽고 끝은 null이다. 잘못된 커서·범위는 400이다. `artifacts`는 해당 실행이 만든 `{ artifact_id, version }` 목록이다. 특정 버전 사건은 그 버전에, 나머지는 그 실행의 산출물에 연결해 거른다. 참조가 없으면 null 또는 빈 목록이다.
- `delegation`은 `from`(시작 프로필 또는 주체), `to`(담당 ID), `playbook_id`, `title`, `request`, `origin`(B절), `session_id`, `status`를 준다. 직접 대화는 원문 외에 세션만 참조하고 대화 본문은 Hermes에서 읽는다.
- `reply`는 작업자의 `session_id`, `text`다. `progress`는 실행의 `status`, `step`, `cause`다. 상태가 같은 단계 이동과 도구 호출 등 내부 기록은 주지 않는다.
- `result`는 당시 버전의 `status`와 `differences[]`를 준다. 잘리지 않은 원문에 한 줄씩 명시한 단일 `예산: 정수원`(KRW), `기간: YYYY-MM-DD~YYYY-MM-DD`만 브리프와 대조한다. 차이마다 `{ field, requested, actual }`을 표시용으로 남긴다. 판정할 수 없는 값은 건너뛰며 빈 목록은 일치 보증이 아니다.
- `review`는 CMO 검수(C.6)의 그 줄이 적힌 뒤 검수 기록이다: `review_id`, `status`, `round`, `verdict`, `outcome`, `comment`, `refusal`, `close_reason`, `self_review`, `reviewer`, `versions`. 열림·판정·의견 없음마다 한 항목이다.
- `inbox`는 당시의 `tag`(approval 또는 input_needed), `ref`(인박스와 같은 kind와 id)다. 처리한 사건도 남는다. 지금 처리할 수 있는지는 `GET /inbox`에서 확인한다.

## G. 실패 복구

| 상황 | 동작 |
|---|---|
| 게이트웨이·앱 재시작 | 칸반 카드에 실린 실행은 Hermes가 카드를 다시 배정하면 새 작업자가 현재 단계부터 잇는다. 이어지지 못한 실행은 끊김 판정(C.4)으로 `interrupted`가 되어 인박스(입력 필요)에 재개 버튼이 뜬다. 완료된 단계는 다시 돌지 않음 |
| 단계 도중 쓰기 실패 | 임시 파일만 남아 버전이 생기지 않음. 단계 재시도. 버전 폴더는 생겼는데 로그 줄이 붙기 전에 끊겼으면 그 폴더는 버전이 아니다: 같은 번호를 다시 만들 때 치우고 `doctor --reindex`는 보고만 한다 |
| 로그 쓰기 도중 끊김 | 파일 끝의 줄바꿈 없는 줄과 `txn_len`보다 짧은 마지막 묶음은 없던 것으로 읽고, 다음 쓰기가 잠금 안에서 잘라낸다. 끝이 아닌 곳의 손상(읽을 수 없는 줄, 건너뛴 번호)은 재생을 멈추는 오류다 |
| 로그에 붙이다 실패 (디스크에 내리지 못함 포함) | 붙인 바이트를 걷어내고 그 쓰기를 실패로 돌린다. 만든 버전 폴더도 치운다. 폴더 없는 버전이 로그에 남지 않는다 |
| 전역 계약 저장 도중 끊김, 또는 읽을 수 없는 프로젝트 | 전역 계약 변경은 의도 기록(`config/contracts/.journal.json`) → 전역 파일 → 프로젝트마다 `contract.changed` 줄 순서로 쓴다. 의도 기록이 확정 지점이다. 줄을 남기지 못한 프로젝트만 기록에 남고(나머지 프로젝트는 반영된다), 다음 전역 계약 쓰기·게이트웨이 기동·`doctor`가 이어서 끝낸다. 같은 줄은 프로젝트마다 한 번만 남는다. 저장 결과의 `pending_projects`가 남은 프로젝트다 |
| DB와 파일 불일치 | `doctor --reindex`로 DB 재생성: 상태는 `state_log.jsonl`에서, 내용에서 뽑는 표는 파일에서(A절). 폴더가 사라진 프로젝트의 행은 지운다(같은 이름으로 다시 만들 때도 지운다) |
| 스냅샷 실패 (차단, 로그인 필요, 시간 초과) | 증거 L0으로 기록, 해당 주장은 `open`으로 내림 |
| 연동 오류 (브라우저 미실행 등) | 내장 Chromium으로만 자동 대체하고 증거에 `via=builtin` 기록. 대체도 안 되면 `waiting_human`(입력 필요)과 연결 도우미 안내 |
| LLM 오류·한도 | `waiting_human`(입력 필요), 사유 표시. 무한 재시도 없음 |
| 같은 산출물 동시 쓰기 | 프로젝트 단위 잠금(한 프로젝트의 상태 쓰기는 프로세스가 여럿이어도 한 번에 하나). 늦은 쪽이 다음 버전 번호를 받음 |
| Hermes 버전 불일치 | 플러그인이 로드 시 최소 버전을 검사해 거부하고 `doctor`로 안내 |

## H. 답변 형식 설정과 운용 방식

```json
{ "team_mode": "team", "response_format": { "conclusion_first": true, "key_summary": true,
    "cite_sources": true, "separate_fact_inference": true, "custom_instructions": "" } }
```

- `settings.json`의 `team_mode`는 설치 전체에 적용한다. `team`(기본)과 `solo`만 받는다. 새 실행의 담당만 바꾸며 프로필, 권한표와 기존 실행은 그대로 둔다(C.5). CMO의 읽기 권한은 `GET /agents`의 `access`로 확인하고 사용자가 동의하면 `PUT /access`로 별도로 부여한다.
- 답변 형식 우선순위: 에이전트 > 프로젝트(`project.json`) > 전역(`settings.json`). 키 단위로 덮어쓴다. 에이전트의 `custom_instructions`만은 내 지침을 처음 저장한 뒤로 적용하지 않는다(H.1).
- 저장 자리: 전역 값은 `settings.json`의 `response_format`, 에이전트의 덮어쓰기는 같은 파일의 `agents.<에이전트 ID>.response_format`, 프로젝트의 덮어쓰기는 `project.json`의 `settings.response_format`. 덮어쓰기는 바꿀 키만 가진다. `custom_instructions`는 2000자 이내다.
- 프로젝트 설정은 그 프로젝트에 이어진 세션(B절의 ThreadLink)에 적용된다. 어느 프로젝트에도 이어지지 않은 세션은 전역과 에이전트 설정만 따른다.
- 구현: 플러그인 시스템 프롬프트 섹션. 세션 시작 시 고정되므로 변경은 새 세션부터 적용된다.
- 어휘: `fact | inference | open`. 화면 표기는 사실, 추론, 미확인. 리서치 산출물과 같고 등급 이름은 [화면 용어표](design.md#7-용어표-화면에-쓰는-말)를 따른다.
- 코드 검사: 답변의 `[E:<id>]`가 그 세션이 이어진 프로젝트의 증거 저장소(`evidence/<id>/meta.json`)에 있는지 턴이 끝날 때 확인한다. 없으면 "깨진 출처" 표시와 로그 기록(`citation.broken`. `target`: 세션, `detail`: `evidence_ids[]`, `agent`). 답변을 막지는 않는다.
- 적용 제외: 100자 미만의 확인·진행 응답.
- 산출물의 구조·검사(본문 §5)에는 영향이 없다.

### H.1 에이전트 내 지침과 소개 글

에이전트마다 두 칸(`personality` 성격과 말투, `rules` 일하는 규칙)을 한 판으로 저장한다. 기본 4개와 사용자가 더한 에이전트 모두에 있고, 모든 프로젝트의 대화·작업·CMO 검수에 적용된다.

- **우선순위**: 고정 지시 > 산출물 계약 > 파이프라인 내 지침 > 에이전트 내 지침 > 답변 형식 > 대화. 답변 형식 안에서는 에이전트가 고른 항목 > 프로젝트 > 전역이다. 전역과 프로젝트의 자유 글(`custom_instructions`)은 답변 형식이므로 에이전트 내 지침과 어긋나면 에이전트 내 지침이 앞선다. 사용자의 원래 요청(`request_origin`)과 순서·검사·승인·검수 횟수·도구 권한은 지침으로 바뀌지 않는다.
- **원본**: `config/agent-instructions/<agent_id>.json` = `{ schema_version: 1, revisions[{ saved_at, personality, rules }] }`. 오래된 순이고 첫 항목이 1판이다. 빈 판도 남긴다. 처음 저장하기 전에는 기동·설정·업데이트가 이 파일을 만들지 않는다. 지금 판과 같은 글을 저장하면 새 판을 만들지 않는다. 읽을 수 없는 파일(저장한 때가 시각이 아닌 판이 있는 파일 포함)은 보존하고 `instruction_error`로 알리며 저장·전달은 `409`다.
- **전달**: 그 에이전트 프로필의 `SOUL.md` 끝에 `<!-- haven:agent-instructions:start -->`부터 `<!-- haven:agent-instructions:end -->`까지의 구획으로 쓴다. Hermes가 이 파일을 시스템 글 맨 앞에 싣는다. 구획 안에는 고정된 머리 글(사용자가 적은 선호이고 무엇이 우선하는지)과 두 칸의 글이 있다. 빈 칸은 빼고, 둘 다 비면 구획을 뺀다. 구획 밖의 글은 한 바이트도 바꾸지 않는다. 구획 앞의 빈 줄 하나와 뒤의 줄바꿈은 구획의 것이다. 표식 두 개가 저마다 줄 전체이고, 시작 표식 바로 다음이 그 머리 글이고, 파일에 다른 표식이 없을 때만 Haven 구획으로 본다. 그 밖의 표식은 사용자가 적은 글일 수 있으므로 그 파일에는 아무것도 쓰지 않는다. 읽은 뒤 쓰기 직전에 파일이 바뀌었으면 덮지 않는다. 사용자의 글에 Haven 표식이나 Hermes가 읽을 때 빼는 제목(`## Messaging other agents`)이 있으면 파일에만 띄어쓰기를 넣어 쓴다.
- **전달 상태**(`delivery.status`): 기록이 아니라 지금 파일로 정한다.
  - `none`: 전달할 글이 없고 파일에도 없다.
  - `delivered`: 파일의 구획이 지금 판과 같다. `revision`은 그 판, `at`은 쓴 때다(기록이 없으면 null).
  - `failed`: 지금 판을 쓰지 못했다. `message`가 까닭이고 `revision`은 파일에 아직 실려 있는 앞 판이다(없으면 null). 까닭은 프로필 없음, Haven이 만든 폴더인지 확인할 수 없음, 심볼릭 링크, 파일이 아님, 읽기·쓰기 권한 없음, UTF-8 아님, 쓰는 사이 다른 곳에서 바뀜, 길이 초과다. 길이는 `SOUL.md` 전체 20,000자이고 프로필 설정에 쓸 수 있는 `context_file_max_chars`가 있으면 그 값이다(넘으면 Hermes가 가운데를 잘라 지침이 조용히 사라진다).
  - `changed_outside`: 마지막으로 쓴 구획과도 다르다. Haven 구획으로 볼 수 없는 표식이 있으면(인용한 표식, 깨진 표식, 여러 개) 고쳐 쓰지 않고 `can_redeliver`가 false다. 저장한 적이 없어도 그렇게 답한다. 사용자가 파일에서 그 표식을 지우면 다시 전달할 수 있다. 그 밖에는 다시 전달하면 구획만 다시 쓰고, 저장한 판이 없으면 구획만 뺀다.
  - 전달 실패는 저장을 되돌리지 않고 실행·검수·승인을 막지 않는다. `setup`·`update`는 저장한 지침이 있으면 다시 전달하고, 쓸 수 없는 파일은 그대로 둔 채 보고에 까닭을 적는다. 이미 맞으면 파일을 건드리지 않는다. 마지막으로 쓴 구획의 해시와 실패 까닭은 `agent-deliveries/`에 두며, 저장한 뒤에만 생긴다.
- **옮겨 올 글**(`import_candidate`): 그 에이전트의 답변 형식 자유 글(`agents.<ID>.response_format.custom_instructions`)이 있고 내 지침을 저장한 적이 없으면 `{ text, source: "agent" }`, 아니면 null이다. 저장하기 전까지는 그 글이 지금처럼 적용된다. 처음 저장한 뒤에는(빈 판도 저장이다) 그 글을 적용하지 않는다. `settings.json`은 바꾸지 않는다. 전역과 프로젝트의 자유 글은 옮기지 않으며 저장한 뒤에도 그대로 적용된다. 화면 참고: 첫 저장의 전달이 실패하면 다시 전달될 때까지 에이전트의 옛 자유 글도 새 지침도 적용되지 않는다. 이때는 `delivery`의 실패를 바로 보여 준다.
- **소개 글**: `SOUL.md`가 설치된 Hermes의 기본 글과 바이트까지 같을 때만 그 글을 Haven 소개 글로 바꾼다. `setup`·`update`와 에이전트 더하기가 한다. 고친 파일, 없는 파일, 링크는 그대로 둔다. 기본 글을 읽을 수 없는 Hermes에서는 바꾸지 않는다. 지침을 전달할 때 파일이 없으면 소개 글과 구획으로 만든다. 글은 `plugin/haven_marketing/souls.py`에 있고 맡는 작업의 이름은 테스트가 플레이북의 담당과 대조한다. 루트 `SOUL.md`는 건드리지 않는다.
- **지우기와 다시 만들기**: 에이전트를 끄거나 `uninstall`해도 판 기록은 남고, 다시 설치하면 같은 에이전트에 다시 전달한다. 로스터에서 빠진 뒤 같은 ID로 새로 더한 에이전트는 옛 지침을 이어받지 않는다: 빈 새 판으로 시작하고 옛 판은 기록에 남아 되돌릴 수 있다. 복제는 내 지침을 옮기지 않는다.
- **반영되는 때**: Hermes는 세션을 시작할 때 시스템 글을 한 번 만들고 그 세션에서 계속 쓴다. 새 대화와 새로 시작하는 작업은 저장한 판을 바로 쓴다. 이어 가는 대화는 게이트웨이를 다시 띄운 뒤에도 처음의 글을 쓴다(긴 대화를 Hermes가 압축하면 그때 새 글로 바뀔 수 있다). 진행 중인 작업은 시작할 때의 판에 묶이지 않는다: 수정 요청이나 다시 시도로 새 작업 세션이 열리거나 CMO 검수가 시작되면 그 세션부터 새 판을 쓴다. 이 점이 실행을 만들 때 고정하는 파이프라인 내 지침과 다르다. 화면 문장: "새 대화와 새로 시작하는 작업부터 적용됩니다. 진행 중인 대화에는 바로 반영되지 않고, 진행 중인 작업에는 다음 작업 단계나 검수부터 반영될 수 있습니다."
- 지침 원문은 로그·이벤트에 남기지 않는다. 실제 응답 예시는 `ui/test/agent-instruction-states.json`에 있다.

## I. CSV 스키마

**(1) 성과 가져오기** — 표준 열로 변환해 증거(`local_file`)로 저장

| 표준 열 | 형식 | 필수 |
|---|---|---|
| `date` | `YYYY-MM-DD` | 예 |
| `channel` | 문자열 (`channel_vocab`의 채널) | 예 |
| `campaign` | 문자열 | 아니오 |
| `spend` | 수 (프로젝트 통화) | 예 |
| `impressions`, `clicks`, `conversions` | 수 (건수. 기여 모델에 따라 소수일 수 있다) | `conversions`만 필수 |
| `revenue` | 수 | 아니오 |

가져오기 화면에서 원본 열을 표준 열에 매핑하고 사용자가 확인한다(F절의 `dry_run`). 매핑을 주지 않은 표준 열은 프리셋의 후보 이름들과 표준 열의 이름으로 원본 열을 찾는다(호환 정규화 NFKC와 대소문자 무시: 전각으로 적은 `ｓｐｅｎｄ`도 `spend`다. 열 이름을 견주는 곳은 이 기준 하나를 쓴다). **그렇게 찾은 원본 열이 하나일 때만 고른다.** 둘 이상이면(`spend`와 `Spend`, 프리셋 `meta`의 `Results`와 `Purchases`) 고르지 않는다: 그 표준 열은 없는 열이 아니라 사용자가 정할 열이다. 필수가 아닌 열도 같고, 프리셋의 상수가 그 자리를 채우지도 않는다. 미리보기는 그 열을 `missing[]`에 돌려주고, 저장하는 요청은 `422`(`ambiguous_column`, `allowed`에 후보 열)다. 원본에 채널 열이 없으면 `constants.channel`로 정하고, 원본의 채널 값이 계약의 코드와 다르면 `channel_map`으로 잇는다. **파일과 요청이 프리셋보다 먼저다**: 프리셋의 상수는 파일에서 그 열을 찾지 못했을 때만 쓴다(요청의 매핑, 프리셋의 후보, 같은 이름 가운데 어느 것으로든 찾았으면 그 열을 읽는다: 프리셋 `meta`의 `channel=meta`가 다른 채널의 줄을 덮지 않는다). 요청의 `constants`는 비어 있어도 프리셋의 상수를 대신하고, 사용자가 정한 것이므로 파일의 같은 열보다 먼저다. **통화의 보증은 사용자의 확인이다.** 금액 열(`spend`, `revenue`. 세 종류 공통)의 통화는 파일만 보고는 알 수 없다: 요청의 `currency`(사용자가 매핑 화면에서 확인한 그 파일의 금액 통화, 필수)를 받아 프로젝트의 통화와 다르면 저장하지 않는다(`422` `currency_mismatch`. 환산하지 않는다). 받은 통화는 `table.json`과 응답의 `currency`에 적고, 다른 통화의 미디어 플랜은 그 파일의 값을 쓰지 못한다(C.5). **열 이름 검사는 보조다**: 금액 열에 매핑된 원본 열의 이름이 다른 통화를 밝히면 사용자의 확인과 어긋나므로 읽지 않는다(`422` `currency_mismatch`. 프리셋이 찾은 열, 사용자가 매핑한 열, 미리보기가 같다). 위의 기준(NFKC와 대소문자 무시)으로 맞춘 이름을 글자가 아닌 곳에서 끊은 낱말 가운데 ISO 4217 통화 코드가 있고 프로젝트의 통화와 다를 때다(`Amount spent (KRW)`, `spend_krw`, `Cost USD`, 켈빈 기호 K나 전각 글자로 적은 것). **못 알아보는 표기는 한계다**(이 검사가 통화를 보증하지 않는다): 기호(`₩`, `$`, `원`), 붙여 쓴 이름(`spendKRW`), 다른 문자의 닮은 글자, 통화를 따로 적은 열(`Currency code`)은 알아보지 못하고 사용자가 확인한 통화로 읽는다. 통화 코드와 같은 낱말이 든 금액 열 이름(`Cost (all)`: ALL)은 거부된다(열 이름을 고쳐 올린다). Meta·GA4 매핑 프리셋(`plugin/haven_marketing/import_presets.json`)은 열 이름의 **후보**이고 실제 내보내기 파일로 확정하지 못했다(`verified: false`. 계정 언어와 열 설정에 따라 이름이 다르면 사용자가 직접 매핑한다).

**성과 파일 선택** (F절의 `performance`, 응답 예시는 `ui/test/performance-states.json`)

- 프로젝트의 성과 CSV만 읽는다. 해시가 맞지 않으면 `damaged[{ evidence_id, file_name, excluded, reason: "snapshot_changed" }]`로 따로 알린다. 나머지는 사용자가 뺀 파일(`excluded`), 현재 프로젝트와 통화가 다른 파일(`currency_mismatch`, 같은 이름의 `reason`을 붙인다), 합칠 후보 순으로 나눈다. 환산하지 않는다. 각 파일은 `{ evidence_id, file_name, currency, rows, date_from, date_to, channels[] }`이며 줄 수·기간·매체는 파일 전체 기준이다.
- 후보 전체에서 같은 매체와 날짜가 서로 다른 증거에 있으면 기간을 좁혀도 계산하지 않는다. `files`에는 후보 전체, `overlaps[{ evidence_ids, channel, date_from, date_to }]`에는 파일 쌍별 겹치는 연속 날짜 구간을 준다. 한 파일 안의 여러 줄은 허용한다. 겹침이 없으면 `files`에는 선택 기간의 줄이 있는 파일만 싣는다.
- `available`은 후보 전체의 첫날과 끝날, `period`는 선택한 범위(생략한 쪽은 전체 범위의 해당 끝, 역순이 되면 지정한 하루)다. 둘 다 `{ date_from, date_to }`이며 후보가 없으면 null이다. 실제로 값이 있는 기간은 `output.period`다. 선택 기간에 줄이 없으면 빈 상태다. 화면을 조회해도 실행·승인·모델 호출이 생기지 않는다.

**CSV는 믿을 수 없는 입력이다** (세 종류 공통. 원본은 `plugin/haven_marketing/imports.py`와 `import_checks.py`)
- 상한: 파일 5MiB, 데이터 줄 50,000개, 열 100개, 칸 1,000자. 넘으면 읽지 않는다.
- 인코딩: UTF-8(BOM은 있어도 없어도 된다)과 BOM이 있는 UTF-16. 그 밖(CP949 등)은 거부한다. 구분자는 쉼표다. 첫 줄은 열 이름이고 빈 줄은 건너뛴다. 머리말 줄이 있는 내보내기는 그 줄을 지우고 올린다.
- 파일 이름은 기록(증거의 `title`)으로만 남는다. 폴더 부분과 제어 문자를 떼고 200자까지다. 저장하는 경로는 Haven이 정한 이름(`source.csv`, `table.json`)뿐이다.
- 수는 숫자와 소수점, 천 단위 쉼표(`1,234.5`)만으로 쓴 것만 수로 읽는다. 부호, 지수 표기, 통화 기호, `%`, 수식(`=1+1`)이 붙은 칸은 수가 아니다(음수는 `negative`, 그 밖은 `format` 오류). 날짜는 `YYYY-MM-DD`만 읽는다.
- **긴 소수는 거부하지 않는다**(L절의 계산기 입력과 다르다: 매체 내보내기는 긴 소수를 흔히 준다). 금액과 건수는 L절의 자릿수로 반올림해 `table.json`에 쓰고, 올린 값은 `source.csv`에 그대로 남는다. 반올림한 칸 수(`rounded`)는 응답, 증거의 `meta.import`, `import.completed` 줄에 남고, 그 칸들(`rounded_cells[]`: 줄, 열, 올린 값, 읽은 값. 100칸까지)은 응답과 `table.json`에 남으며 `rounded` 경고가 붙는다. 정수여야 하는 열((2)·(3)의 `users`, `conversions`)의 소수는 반올림하지 않고 오류다.
- 글 칸(`campaign`, `geo`)은 글로만 저장하고 모델에게 주지 않는다(플레이북의 judge 입력에는 계약으로 검증된 채널 코드와 계산기가 낸 수만 실린다). `=`, `+`, `-`, `@`로 시작하는 글 칸은 그대로 저장하되 `formula_like` 경고로 건수를 알리고, CSV로 내보낼 때는 (4)의 규칙대로 앞에 `'`를 붙인다.

**(2) 2집단 홀드아웃** — 집단별 집계

| 열 | 형식 | 설명 |
|---|---|---|
| `group` | `test` \| `control` | 각 1행 이상 |
| `users` | 정수 | 대상 수 |
| `conversions` | 정수 | |
| `revenue` | 수 | 선택 (iROAS용) |
| `spend` | 수 | `test`에 필수 |

**(3) 지역 전후 비교** — 일자 × 지역

| 열 | 형식 | 설명 |
|---|---|---|
| `date` | `YYYY-MM-DD` | |
| `geo` | 문자열 | |
| `group` | `test` \| `control` | 지역별 고정 |
| `period` | `pre` \| `post` | |
| `conversions` | 정수 | |
| `spend`, `revenue` | 수 | 선택 |

검증 오류(가져오기 즉시. 하나라도 있으면 저장하지 않고 줄 번호·열·사유를 돌려준다): 필수 열 없음(`missing_column`), 후보가 여럿이라 고르지 못한 열(`ambiguous_column`), 금액 열 이름의 통화가 프로젝트 통화와 다름(`currency_mismatch`), 빈 필수 값(`required`), 집단 누락(`missing_group`), 음수(`negative`), 수·날짜 형식(`format`), 계약에 없는 채널(`vocab`), 한 지역이 두 집단에 소속(`geo_in_two_groups`), 같은 지역·날짜의 줄이 둘(`duplicate`), 사전이나 사후 줄이 없는 지역(`missing_period`), 사전 기간이 사후 기간보다 뒤(`period_order`), `test` 줄에 `spend` 없음, 전환이 대상 수보다 많음. 경고(저장은 된다): 사전·사후 기간 길이 불일치(`period_mismatch`), 표본 부족(`small_sample`), 집단당 지역 4개 미만(`ci_unavailable`), 반올림(`rounded`), 수식처럼 시작하는 글(`formula_like`). (2)는 집단별로 줄을 더해 쓰고, 매출·지출이 빈 줄이 있는 집단은 그 합이 없다.

**(4) 내보내기** — 표 산출물의 버전 하나를 `exports/<type>-<artifact_id>-v<n>.csv`로 쓴다. UTF-8(BOM 있음), 줄 끝 CRLF, 첫 줄은 열 이름이다. `=`, `+`, `-`, `@`로 시작하는 칸은 앞에 `'`를 붙인다(스프레드시트 수식 방지).

| 산출물 | 열 |
|---|---|
| `naming_table` | `level`, `name`, 이어서 토큰 이름들(이름순. 그 단계에 없는 토큰은 빈 칸), 끝에 `creative_code`(연결 키). `creative_code`라는 토큰이 있으면 그 열에 행의 연결 키를 기록한다. 별도 연결 키가 없는 이전 줄은 동명 토큰을 쓴다. 중복 열과 값 충돌은 거부한다 |
| `utm_table` | `landing_url`, `utm_source`, `utm_medium`, `utm_campaign`, `utm_content`, `utm_term`, `final_url`, `creative_code` |

그 밖의 유형은 CSV로 내보낼 수 없고 HTML(`.html`)로 내보낸다. 등록된 모든 유형은 HTML을 지원한다. 알 수 없는 유형과 내 작업의 CSV 요청은 409로 사유를 알린다. 내보내기는 `export.completed` 줄로 남는다(`target`: 산출물 + 버전, `detail`: `format`, `file`, `bytes`).

내 작업 HTML과 폴더 사본은 첫머리에 “기본 검사만 했습니다(틀의 항목, 출처가 실제로 연 페이지인지). 내용과 숫자는 검증되지 않았습니다.”를 적는다. 틀 순서대로 제목과 본문을 쓰고 마지막에 출처마다 항목 이름·페이지 제목·주소를 적는다. 출처가 없으면 “없음”으로 표시한다.

로그인 페이지를 출처로 단 항목과 출처 기록을 찾을 수 없는 항목은 본문 길이와 관계없이 가린다. 작업 이름·파일 이름·틀의 항목 이름·출처 줄은 대조하거나 가리지 않는다. 로그인 페이지의 제목과 주소도 출처 줄에 그대로 보인다. 폴더에서는 리서치 사본과 같이 프로젝트 시간대로 읽은 날도 적는다.

대조 원본은 **그 판을 만든 실행**이 연 모든 로그인 페이지의 저장된 글과 그 판이 읽을 자료로 쓴 리서치 판의 로그인 인용구다. 출처에 달지 않은 페이지도 증거 저장 기록에서 찾는다. 다른 실행이나 읽을 자료로 쓰지 않은 리서치 판은 제외한다. 로그인 페이지의 원문을 읽거나 무결성을 확인할 수 없으면 그 판의 사본 생성을 멈춘다. 폴더의 `last_error.message`와 HTML 요청의 409 응답에 같은 까닭을 알린다.

대조 원본을 줄과 문장 단위로 나누고 부록 L에 따라 NFC로 맞춘 뒤 연속 공백을 하나로 줄인다. 한 줄이나 문장 안에서 앞뒤 공백을 뺀 **연속 16자 이상**이 항목 본문이나 폴더에 실을 검수 의견에 그대로 들어 있으면 그 본문 또는 의견 전체를 가린다. 직접 출처를 단 경우와 원문이 겹친 경우 모두 “로그인 자료를 보호하기 위해 이 글을 가렸습니다.”로 표시한다. 바꿔 쓴 글과 16자 미만 조각은 놓칠 수 있고, 우연히 같은 표현이 16자 이상 이어지면 함께 가려질 수 있다. 앱 안의 원본은 그대로 둔다.

## J. 상태 로그

`state_log.jsonl` 한 줄(JSON 객체 하나, 줄바꿈으로 끝난다): `{ "seq", "txn", "txn_len", "ts", "actor"(agent|user|system), "agent", "origin", "action", "target", "run_id", "hashes", "result", "detail" }`.

- `seq`: 그 프로젝트 로그 안에서 1부터 빠짐없이 이어지는 줄 번호.
- `txn`, `txn_len`: 한 동작이 낳은 줄 묶음의 첫 `seq`와 줄 수. 묶음은 한 번에 붙고, 전부 있거나 전부 없는 것으로 읽는다(G절).
- `ts`: UTC ISO 8601(밀리초). 한 묶음의 줄은 같은 값이다. 인덱스의 `created_at`·`read_at`·`resolved_at`은 이 값이다.
- `agent`: `actor`가 `agent`일 때의 프로필 이름, 아니면 `null`. `origin`: `user | routine | proactive | sample`. `sample`은 설치가 샘플 프로젝트를 만드는 줄과 그 실행에서 이어진 줄에만 쓴다: 샘플 프로젝트(Project의 `sample`이 null이 아닌 프로젝트) 밖의 `origin=sample` 줄은 거부한다. 화면·CLI·에이전트 도구는 이 값을 넣지 못한다.
- `target`: `{ "kind", "id", "version"(있으면) }`. `hashes`: 그 줄이 확정한 해시. `detail`: action별 내용.
- `result` Enum (전부): `ok | refused | failed`. 상태를 바꾸는 줄은 `ok`다.
- 쓰는 순서: 프로젝트 잠금 → 파일 쓰기 → 줄 묶음을 붙이고 디스크에 내림(여기가 확정 지점) → 인덱스 DB 반영. 상태를 담는 표는 줄을 순서대로 적용해서만 바뀌므로 지우고 재생하면 같은 내용이 된다. 그 적용은 줄에 적힌 것만 쓴다(시계, 새 ID, 그때의 파일·계약을 읽지 않는다).
- 연쇄 효과(대체됨, 근거 낡음, 카드 `drifted`)는 쓰는 쪽이 계산해 같은 묶음의 줄로 남긴다.
- 인덱스에 반영되는 줄은 반영 전에 검사한다: 상태·원인·사건 값이 Enum에 있는지, 전이가 C.2·C.3·C.4의 표에 있는지, 출발 상태가 지금 상태와 같은지, 사람만 하는 결정이 `actor=user`인지(예외는 C.3의 하나뿐), `origin=sample`이 샘플 프로젝트 안인지. 맞지 않는 줄은 쓰기에서는 거부되어 아무것도 남지 않고, 재생에서는 깨진 로그로 재생을 멈춘다.
- 전역 계약의 변경은 각 프로젝트의 로그에 `contract.changed` 줄로 남긴다(전역 로그는 없다).

**`action` Enum (전부)**: `project.created | project.updated | sample.seeded | artifact.version_created | artifact.status_changed | artifact.read | artifact.stale | artifact.archived | evidence.saved | evidence.level_changed | approval.created | approval.resolved | run.updated | step.updated | task.linked | task.stalled | thread.linked | review.opened | review.decided | review.closed | contract.changed | check.failed | citation.broken | tool.denied | connector.connected | connector.disconnected | access.changed | import.completed | import.excluded | import.restored | export.completed`

| action | target | hashes | detail | 인덱스 |
|---|---|---|---|---|
| `project.created`, `project.updated` | `project` | — | `name`, `status`, `market`, `currency`, `timezone`. 샘플 프로젝트의 `project.created`에만 `sample: true`(설치 절차의 줄이어야 한다) | Project |
| `sample.seeded` | `project` | — | — | Project.`sample`(`seeding → seeded`). 만드는 중인 샘플 프로젝트에 설치 절차가 한 번 낸다 |
| `artifact.version_created` | `artifact` + `version` | `content_hash`, `deps_hash_map` | `type`, `title`, `origin_kind`, `vocab_refs[]`, `number_scales`, 브리프의 `differences?` | Artifact, ArtifactVersion(`draft`) |
| `artifact.status_changed` | `artifact` + `version` | — | `from`, `to`, `cause`(C.2의 원인 키) | ArtifactVersion.`status`, Artifact.`effective_version` |
| `artifact.read` | `artifact` + `version` | — | — | ArtifactVersion.`read_at` |
| `artifact.stale` | `artifact` + `version` | `deps_hash_map`(그대로 승인할 때만) | `stale`, `reasons[]` | ArtifactVersion.`stale`, `stale_reason` |
| `artifact.archived` | `artifact` | — | `archived` | Artifact.`archived` |
| `evidence.saved` | `evidence` | `content_hash`(실패한 수집은 null) | `source_type`, `source_uri`, `via`, `sensitive`, `event`(`saved`, `failed`), `level`, `snapshot_path`, `title` | Evidence |
| `evidence.level_changed` | `evidence` | — | `event`(`matched`, `confirmed`), `from`, `to` | Evidence.`level` |
| `approval.created` | `approval` | `deps_hash_map` | `artifact_id`, `version`, `batch_id` | Approval(`pending`) |
| `approval.resolved` | `approval` | `deps_hash_map`(그대로 승인할 때만) | `status`, `event`(C.3의 사건 키), `comment` | Approval.`status`, `comment`, `resolved_at` |
| `thread.linked` | `thread`(Hermes 세션 ID) | — | `agent`, `artifact_id`, `version` (실행은 줄의 `run_id`), 작업자의 `reply?`(`text`, `ts`) | ThreadLink |
| `review.opened` | `review` | — | `run_id`, `versions[]`, `reviewer`, `self_review`, `task_id`(C.6) | Review(`open`). 실행에 열린 검수가 이미 있으면 거부한다 |
| `review.decided` | `review` | — | `run_id`, `verdict`, `outcome`, `comment`, `refusal`. `actor`는 `agent`뿐이다 | Review(`decided`). 두 번째 `returned`, 빈 글·상한 초과, 열려 있지 않은 검수는 거부한다 |
| `review.closed` | `review` | — | `run_id`, `status`(`lapsed`, `cancelled`), `reason{ kind, message }` | Review(`lapsed`·`cancelled`) |
| `run.updated` | `run` | — | `from`, `to`, `cause`(C.4의 원인 키), `current_step`, `reason`(C.4). 생성 줄에는 `playbook_id`, `playbook_version`, `args`, `agent`, `origin?`, `session_id?`, `title?`. 인자를 고친 재개에는 `args` | Run |
| `step.updated` | `step`(`<run_id>/<step_key>`) | `input_hash`(code·call) | `type`, `status`, `agent`, `attempt`, `output_path`, `error` | StepResult, Run.`updated_at` |
| `task.linked` | `task`(칸반 카드 ID) | — | `run_id`, `stage`, `artifact_ids[]`, `approval_id` | TaskExtra, Run.`kanban_task_id` |
| `task.stalled` | `task`(칸반 카드 ID) | — | `run_id`, `stage`, `step_type`, `threshold_seconds`, `stalled_since`, `stall_retry_done` | TaskExtra.`stalled_since`, `stall_retry_done` (그 실행의 `run.updated` 줄이 지운다) |
| `contract.changed` | `contract`(계약 이름) | `content_hash` | `scope`, `from_version`, `to_version`, `added[]`, `removed[]`, `changed[]` | — (근거 낡음은 `artifact.stale` 줄로 따로 남는다) |
| `check.failed` | `step`(`<run_id>/<step_key>`) | — | `message`, `violations[]`, `step`(되돌린 judge에 남길 때) | — (감사 기록) |
| `citation.broken` | `thread`(Hermes 세션 ID) | — | `evidence_ids[]`, `agent` | — (감사 기록) |
| `tool.denied` | `tool`(도구 이름) | — | `session_id`. 리서치 도구의 거부는 `reason`(`no_access`, `not_yet`, 또는 URL 관문의 사유 `blocked_domain`, `not_allowed`, `internal`, `unresolved`, `secret`, `userinfo`, `scheme`, `malformed`), `connector_id`, `url`(비밀 값은 가린다)도 가진다 | — (감사 기록. 훅의 거부는 그 세션이 이어진 프로젝트의 로그에, 리서치 도구의 거부는 호출이 가리킨 프로젝트의 로그에 남는다) |
| `export.completed` | `artifact` + `version` | `content_hash` | `format`, `file`, `bytes` | — (감사 기록) |
| `connector.connected`, `connector.disconnected` | `connector`(연동 ID) | — | `status`(B절의 연동 상태), `via`(`connect`, `test`, `disconnect`, `use`), `error` | — (감사 기록. 연동이 `connected`가 되면 앞의 것, `connected`에서 벗어나거나 사용자가 끊으면 뒤의 것) |
| `access.changed` | `access`(`<에이전트 ID>:<연동 ID>`) | — | `agent`, `connector_id`, `from`, `to`(B절의 권한 수준) | — (감사 기록. `actor`는 `user`뿐이다) |
| `import.excluded`, `import.restored` | `evidence`(성과 CSV 증거 ID) | — | — | — (프로젝트 로그에서 파일별 마지막 선택을 읽는다. 기본은 포함, 사용자와 시각은 공통 필드에 남는다) |
| `import.completed` | `evidence`(가져온 파일의 증거 ID) | `content_hash` | `kind`(F절의 가져오기 종류), `file`, `rows`, `bytes`, `rounded` | — (감사 기록. 증거 행은 같은 묶음의 `evidence.saved` 줄이 만든다) |

인덱스에 반영할 것이 없는 줄은 감사 기록으로만 남는다. 새 action은 이 표와 Enum에 먼저 더한 뒤 쓴다.

마스킹: 토큰, 키, 비밀 값이 실린 URL은 기록 전에 가린다. `target`과 `detail`에서 이름이 비밀 값을 뜻하는 말로 끝나는 키(`token`, `secret`, `password`, `api_key`, `authorization` 등. `access_token`은 가리고 `tokens`·`token_count`는 가리지 않는다)의 값, URL의 사용자 정보와 비밀 쿼리의 값만 `***`로 바꾼다. 나머지 쿼리의 순서·인코딩과 포트 뒤의 괄호·조사도 그대로 둔다.

## K. 리서치 브라우저 도구 (읽기 전용)

세 브라우저 연동(Aside, ego, 내장 Chromium)은 하나의 Haven 도구로 감싼다. 에이전트에게 보이는 동작은 하나다.

| 동작 | 입력 | 출력 |
|---|---|---|
| `open` | URL, 화면 캡처 여부 | 변경 불가 페이지: URL, 제목, 보이는 텍스트(상한 있음), 보이는 링크 목록(상한 있음), 선택적 PNG |

- 클릭, 입력, 키 입력, 파일 첨부, 다운로드, 임의 스크립트 실행은 도구에 없다. 다음 페이지는 링크 목록의 URL로 `open`을 다시 부른다.
- 캡처는 고정된 추출 식으로만 한다. 가드: 페이지 스크립트 실행 끔, 다운로드 거부.
- URL 검사(열기 전과 캡처 후): 연동별 허용·차단 도메인, 비밀 값이 실린 URL, 사용자 정보가 든 URL, 내부 주소.
- 반환하는 제목·텍스트·링크는 "신뢰할 수 없는 데이터"로 표시하고 출처 URL을 붙인다: `content { untrusted: true, source, notice, title, text, links[] }`. 저장된 증거를 에이전트에게 다시 줄 때(`haven_read`, judge 단계의 입력)도 같은 포장을 쓴다.
- 상한: 텍스트 16,000자, 링크 200개, 원문 HTML 500,000자, 페이지 하나에 20초.
- 요청은 하나씩 멈춰 세워, 그 탭의 같은 출처 GET 문서·스타일·그림·글꼴만 보낸다. 다른 출처로 가는 이동은 따라가지 않는다(그 페이지는 읽지 못한 것으로 남는다: L0 증거). 같은 호스트의 `http`(80)에서 `https`(443)로 올라가는 문서 이동만 같은 사이트로 보고 따라가며, 그 뒤에는 `https` 출처를 지킨다.
- 페이지의 링크 가운데 비밀 값이 실린 주소(토큰·서명 쿼리)는 증거의 `links`와 에이전트에게 주는 내용에 남기지 않는다. 비밀 값 링크가 검출되면 HTML과 캡처도 보관하지 않는다.
- 내부 주소: 루프백·사설·링크 로컬·예약 대역의 IP(10진·16진·8진·짧은 표기, IPv4가 든 IPv6 포함), `localhost`와 내부용 접미사(`.local`, `.internal`, `.lan`, `.home.arpa` 등), 점 없는 호스트 이름. 우회 설정은 없다.
  - IPv6는 안에 든 IPv4(IPv4 대응·호환, NAT64, 6to4, Teredo)도 본다.
  - **공개 이름이 내부 주소로 풀리는 경우**(`localtest.me`처럼)도 막는다. 관문이 이름을 풀어(3초 안에) 나온 주소 가운데 하나라도 내부 주소면 `internal`로 거부하고 브라우저에 요청을 보내지 않는다. 한 번의 읽기 안에서는 풀이의 답을 다시 쓴다.
  - 내장 Chromium은 한 번의 읽기에 전용 프로세스 키를 쓰고 관문에서 확인한 공개 주소 하나에 이름을 고정한다. 주소를 확인할 수 없거나 설정이 고정과 충돌하면 기동 전에 거부하고 `tool.denied`를 남긴다. CDP 경로에서는 응답 주소도 검사한다. 문서의 주소를 알 수 없거나 내부 응답이 있으면 내용을 읽지 않고 L0로 남긴다.
  - 외부 ego CDP 끝점은 브라우저 자체에서 이름을 풀 수도 있다. 외부 브라우저의 이름 풀이는 고정할 수 없어 관문과 다른 주소로 요청이 나갈 수 있다. CDP는 응답을 검사하지만 CLI는 응답 주소를 알 수 없어 이름이 풀리지 않으면 거부한다.
- **브라우저 선택**: 프로젝트의 기본 리서치 브라우저 설정(`project.json`의 `settings.research_browser`: `auto | builtin_chromium | aside_browser | ego_browser`, 없으면 `auto`)을 따른다. `auto`는 로그인 세션을 쓰지 않는 내장 브라우저다. 로그인 세션을 쓰는 연동(Aside, ego)은 사용자가 그 프로젝트에서 이름으로 골랐을 때만 쓴다. 전역 기본값은 없다. 고른 연동을 쓸 수 없으면(끊김, 오류) 내장 브라우저로 대신하고 증거의 `fallback`에 적는다. 내장 브라우저가 안 될 때 Aside·ego로 넘어가지는 않는다. Aside·ego는 사용자의 프로필과 쿠키를 그대로 쓰는 브라우저라 세션을 공유하는 것으로 다룬다(실제 연결은 M2에서 운영자 브라우저 없이 확인하지 못했다).
- 로그인 세션으로 읽은 증거는 `sensitive=true`로 표시하고 텍스트만 저장한다. 이 증거를 하나라도 든 항목은 내보낼 때 `quote`를 가린다. `text` 전체가 인용구에 그대로 들어 있으면(L절의 NFC와 공백 정규화 적용) `text`도 같은 표시로 가린다. 바꿔 쓴 주장과 증거 ID는 남는다. 증거의 스냅샷 자체는 어느 내보내기에도 들어가지 않는다.
- 기본 차단 도메인 범주: 메일, 계정·로그인, 결제·은행, 광고 관리자(목록은 `connectors/default_domains.json`), 그리고 내부 주소. 기본 차단은 지울 수 없고 연동의 허용 목록으로도 풀리지 않는다. 사용자는 연동마다 차단 도메인을 더하거나 허용 목록을 둔다(허용 목록이 있으면 거기 있는 도메인만 열린다). 하위 도메인은 함께 걸린다.
- 근거: 이전 빌드의 `haven_marketing/browser` 구조(core, cdp, repl, settings)를 따른다.

## L. 계산기 카탈로그

모든 계산기는 `id`, `version`, 입력·출력 JSON 스키마를 가진다(`GET /calc`). 출력의 수는 스키마가 정한 자릿수로 반올림한다. 계산기는 결정론적이고 모델을 부르지 않는다. 위반 한 건의 모양은 저장 검사와 같다: `{ field, value, kind, message, allowed[], contract, vocab }`. M1에는 `naming.*`과 `utm.*`이, M2에는 `evidence.match`가 들어 있다.

| ID | 하는 일 |
|---|---|
| `naming.compose`, `naming.lint` | 토큰 조합, 규칙 위반 검사. `compose`: `{ items[{ level, tokens, creative_code? }] }` → `{ rows[{ …, name }], violations[] }`(조합할 수 없는 줄은 `name`이 null). `lint`: `{ rows[] }` → `{ ok, violations[] }`. 저장 검사와 같은 규칙에 이름 중복을 더해 본다 |
| `utm.build`, `utm.lint` | UTM 생성, 인코딩·중복·쿼리 충돌·미등록 값 검사. `build`: `{ items[{ landing_url, utm_source, utm_medium, utm_campaign?, utm_content?, utm_term?, creative_code? }] }` → `{ rows[{ …, final_url }], violations[] }`. 값을 계약의 인코딩 규칙으로 바꾸고(NFC, 앞뒤 공백 제거, 소문자, 공백은 정한 글자, 나머지는 퍼센트 인코딩. 이미 인코딩된 `%XX`는 그대로 둔다) 최종 주소를 붙인다(E절). `lint`: `{ rows[] }` → `{ ok, violations[] }`. 저장 검사와 같은 규칙에 최종 주소 중복을 더해 본다 |
| `mix.allocate` | 예산 배분, 합계·비중, 상·하한 제약 확인. `{ currency, total_budget, channels[{ channel, share, min_share?, max_share? }] }` → `{ currency, total_budget, rows[{ channel, share, budget }], share_total, allocated, unallocated, warnings[] }` |
| `mix.forecast` | 가정치로 노출·클릭·전환·CPA·ROAS 산출, 증분 계수 적용. `{ currency, channels[{ channel, budget, assumptions{ cpm, ctr, cvr, aov?, incrementality? } }] }`(가정치 하나는 `{ value, source }`) → `{ currency, rows[{ channel, budget, impressions, clicks, conversions, cpa, revenue, roas, incremental_conversions, icpa, incremental_revenue, iroas }], total{ 줄과 같은 수 키 }, warnings[] }` |
| `mix.actuals` | 가져온 성과 줄(I절 (1))을 채널별로 더해 관측 지표를 낸다. `imported` 가정치의 원본이다. `{ currency, rows[{ channel, spend, impressions?, clicks?, conversions, revenue? }] }` → `{ currency, rows[{ channel, spend, impressions, clicks, conversions, revenue, cpm, ctr, cvr, aov, cpa, roas }], total{ 줄과 같은 수 키 }, warnings[] }` |
| `perf.overview` | 성과 CSV 요약. `{ currency, rows[{ date, campaign?, …mix.actuals의 입력 열 }], date_from?, date_to? }` → `{ currency, total, rows[], daily[], weekly[], campaigns[], period, warnings[] }`. 모든 묶음은 `mix.actuals`와 같은 지표와 자릿수를 쓴다 |
| `lift.design` | 2집단 홀드아웃 표본·기간 산출. `{ baseline_rate, mde_relative 또는 sample_per_group, daily_users, alpha?, power? }` → `{ baseline_rate, expected_rate, mde_absolute, mde_relative, sample_per_group, total_sample, days, alpha, power, warnings[] }` |
| `lift.two_group` | 2집단 분석. `{ test{ users, conversions, revenue?, spend }, control{ users, conversions, revenue? }, alpha?, design_days?, observed_days? }` → `{ rate_test, rate_control, rate_diff, rate_diff_low, rate_diff_high, z, p_value, significant, lift, lift_low, lift_high, incremental_conversions, incremental_conversions_low, incremental_conversions_high, icpa, incremental_revenue, iroas, incrementality_factor, alpha, warnings[] }` |
| `lift.geo_did` | 지역 전후 비교. `{ rows[I절 (3)의 줄], alpha? }` → `{ estimate, ci_low, ci_high, t, df, p_value, significant, test_change, control_change, geos{ test, control }, days{ pre, post }, incremental_conversions, incremental_conversions_low, incremental_conversions_high, icpa, incremental_revenue, iroas, incrementality_factor, alpha, warnings[] }` |
| `evidence.match` | 인용구·수치 문장 대조 (L2 판정). `{ quote, text, claim? }` → `{ matched, quote_found, quote_long_enough, numeric_sentence_matched, violations[] }`. `text`는 스냅샷 글(`text.txt`), `claim`은 사실의 `text`다. 계산기는 상태를 바꾸지 않는다 |
| `copy.qa` | 글자 수, 금지어, 어휘, 변형 간 중복률 |
| `image.compose`, `image.qa` | 템플릿 합성, 규격·세이프존·넘침·용량 검사 |

**이미지 검사와 합성**

- 요청마다 PNG 또는 JPEG 한 장을 내용으로 판별한다. 입력과 정리된 원본은 각각 8MiB 이하, 1,200만 픽셀 이하, 각 변 8,192px 이하로 제한한다. 여러 프레임, SVG, 파일 경로와 심볼릭 링크는 받지 않는다. EXIF 방향을 반영한 뒤 픽셀만 새 PNG로 저장한다. 로그·모델에 원본 파일을 넘기지 않는다. 소재의 첨부는 image.png 한 장이다.
- 완성본은 E절의 두 규격과 5MiB 상한을 지켜야 한다. 가로세로와 비율은 헤더와 디코딩 결과로 확인한다. a는 위 사진, b는 아래 사진이다. 기본 글꼴은 설치된 Apple SD Gothic Neo, Noto Sans CJK KR, Pillow 내장 글꼴 순이다. 같은 Pillow·폰트 환경과 원본·계약에서 같은 픽셀을 보장한다. 합성은 선택 카피의 후킹과 본문을 한 줄씩 그리며 장문·없는 글리프·글자 넘침·세이프존 침범은 저장을 거부한다. 로고가 있으면 지정 모서리에 둔다.
- 가져온 완성본과 사진 자체에는 레이어가 없다. 글자·로고 위치와 사진 안의 문구는 판별하지 못하므로 승인 카드에서 사람에게 확인을 요청한다. 합성 레이어를 지정하면 문구 칸과 로고를 다시 그린 픽셀이 입력과 같아야 한다. 가져오기와 합성 모두 manual_review가 true다. 합성은 레이어 검사를 통과해도 배경 사진 안의 문구와 로고를 사람이 확인한다.

**카피 검사** (`copy.qa`)

- NFC 뒤 유니코드 코드 포인트를 센다. 한글 조합 자모는 합쳐지는 만큼 한 글자, 남은 자모·공백·전각·줄바꿈·이모지 구성 문자(결합자와 변형 선택자 포함)는 각각 한 글자다. 광고와 게시글의 hook은 headline, body는 primary_text(없으면 description) 상한을 쓴다. 상한이나 어휘가 없으면 거부한다. 장문은 기획 단계와 같은 순서의 목차를 쓰고 본문 글자 수 합이 게재위치의 longform_min~longform_max 범위 안이어야 한다.
- 중복 비교는 NFC 뒤 NFKC, casefold, 문자·숫자 외 제거, 다시 NFKC 순서로 한다. 금지어·중복·빈 문구 검사에서는 호환 확장한 한글 채움 문자(초성 U+115F, 중성 U+1160)를 제외한다. 글자 수에는 포함한다.
- 금지어와 카피는 NFC 뒤 원문 한 글자씩 NFKD와 casefold를 적용해 문자·숫자만 남긴다. 현대 한글 종성은 이름이 같은 초성으로 맞춘다. 금지어는 호환 기호를 확장한 형태와 기호를 뺀 형태 중 비어 있지 않은 것을 쓴다. 카피에서는 원문 기호마다 확장된 글자를 읽거나 기호 전체를 건너뛴다. 어느 한 경로에서라도 금지어가 부분 문자열로 나오면 거부한다. 예를 들어 S™ⓐLE에서 ™는 건너뛰고 ⓐ는 a로 읽는다.
- 음절 경계와 일부 발음 구별 기호가 사라져 다른 말도 걸릴 수 있다. 동음이의어, 다른 문자로 바꾼 모양, 의역은 판별하지 못한다. 합성은 렌더링 전에 현재 계약으로 카피를 다시 확인하고, 저장할 때도 같은 검사를 한다.
- 고정 CTA와 목차를 뺀 변형의 글을 이어 중복 비교 규칙으로 맞춘 뒤 연속 두 글자 집합(한 글자는 그 자체)의 교집합 크기 / 합집합 크기를 모든 쌍에 적용한다. 80% 이상이면 거부한다. 표시는 정수 %로 버린다. 증거 부족 외의 위반은 저장 거부이며 두 번 다시 써도 해결되지 않으면 입력을 요청한다.
- 광고·게시글의 hook, body와 장문의 각 heading, body는 각각 `{text, evidence_ids[]}`, CTA는 `{code, evidence_ids[]}`다. 줄의 원문 또는 CTA 표시명에 유니코드 숫자 글자(isnumeric)가 있으면 그 줄에 증거 ID가 필요하다. 입력한 증거는 모두 원본 해시가 맞는 이 프로젝트의 L2 이상이어야 한다. 계산기만 부르면 ID 누락까지, 제출·저장 때는 증거 파일과 등급까지 확인한다.
- 증거가 부족한 변형은 제출 시 제외하고 `excluded[{index, fields[], reason}]`에 원래 번호(0부터)와 사유를 남긴다. 선택한 것이 탈락하면 남은 첫 변형을 선택한다. 전부 탈락하거나 남은 변형에 다른 위반이 있으면 재작성을 요청한다. 광고 문구는 바꿔 쓰므로 원문 일치나 효능의 진위는 판정하지 않는다. 숫자가 없는 효능 주장에는 작성 지시로 근거를 요구한다. 사람은 문구 옆의 증거를 직접 확인한다.

**수의 규칙** (M3. 원본은 `plugin/haven_marketing/calc/numbers.py` 하나이고 `mix.*`·`lift.*` 계산기, 산출물 스키마의 `x-haven-scale`, 저장 검사의 재실행 대조가 함께 쓴다. `test_calc_mix.py`가 아래 표와 대조한다)
- 수는 숫자 타입의 구조화된 필드로만 오간다. 단위를 값에 붙이지 않는다: 금액은 `currency`(ISO 4217 코드) 필드가 따로 있고, 비율은 0~1의 수다(12.5%는 `0.125`). 계산기는 통화를 환산하지 않고 받은 `currency`를 출력에 그대로 싣는다(한 번의 계산은 한 통화다). 금액은 통화와 무관하게 소수 2자리까지다(통화별 최소 단위를 따로 두지 않는다. 원화 예산이 100원 단위가 아니면 배분에 소수가 나올 수 있다).

| 종류 | 소수 자릿수 | 쓰는 값 |
|---|---|---|
| `money` | 2 | 예산, 지출, 매출, CPM, 객단가(`aov`), CPA·iCPA |
| `count` | 2 | 노출, 클릭, 전환(예측·증분), 지역·일당 전환 |
| `share` | 4 | 비중 |
| `multiple` | 4 | ROAS·iROAS |
| `stat` | 4 | z, t |
| `rate` | 6 | CTR, CVR, 전환율과 그 차이, Lift, 증분 계수, 유의수준, 검정력 |
| `p_value` | 6 | p 값 |

- **반올림**: 출력만 위 자릿수로 반올림한다. 버리는 자리가 정확히 절반이면 0에서 먼 쪽이다(`ROUND_HALF_UP`: 0.125 → 0.13). 표본 수와 기간(일)만 올림이다. 한 계산기 안의 중간값은 자르지 않는다(노출 → 클릭 → 전환은 자르기 전 값으로 잇는다). 합계는 반올림한 줄 값의 합이고(표가 그대로 더해진다), 합계의 비율(전체 CPA 등)은 그 합으로 구한다. 계산기 사이는 저장된(반올림된) 값으로 잇는다(`mix.forecast`의 예산은 `mix.allocate`가 낸 값이다).
- **계산**: 계산기는 입력을 받은 때부터 마지막 반올림까지 배정밀도(float)로 계산하지 않는다. JSON 수는 그 가장 짧은 십진 표기로 읽고(`numbers.dec` 한 곳: `0.1`은 0.1이다), 유리수로 정해지는 값은 **분수로 정확히** 계산한다: `mix.*`의 전부, `lift.*`의 전환율·차이·Lift·증분 전환·매출·iCPA·iROAS·증분 계수, `lift.design`의 효과·기대율과 표본 식의 유리수 부분. 나눗셈을 자릿수에서 끊지 않으므로 절반의 경계가 정확하다(예산 1, CPM 9, CTR 0.000855의 클릭은 정확히 0.095 → 0.10). 무리수인 값(정규·t 분포의 분위수와 꼬리 확률, 제곱근이 든 검정 통계량과 신뢰구간의 폭, 역산의 효과)만 **십진 60자리**로 계산한다(`stats.py`. 분위수는 소수 50자리까지 맞는다. π는 소수 80자리 상수다). 그 값이 반올림의 경계에서 10⁻⁵⁰ 안에 있는 경우는 가리지 못한다(한계. 무리수는 경계에 정확히 놓이지 않는다). 양측 꼬리 확률은 |z| > 15이면 0으로 낸다(10⁻⁴⁹보다 작다). 배정밀도는 마지막 반올림에서 JSON 수로 나갈 때만 쓰고(`numbers.rounded` 한 곳), 그 함수는 배정밀도 수를 받지 않는다: 계산 중간에 float가 섞이면 값이 나가지 않고 멈춘다. 잠금: `test_calc_exact.py`(소스에 float 리터럴·`math`·`float(`가 없음, 연산이 막힌 수를 넣어도 결과가 같음), `test_calc_properties.py`(무작위 입력을 구현과 독립인 분수 계산과 대조).
- **입력**: 자릿수를 넘는 수는 반올림하지 않고 거부한다(`422`, 예: 비중 `0.33333`). 음수, 허용 범위 밖의 값, 문자열로 쓴 수, 값이 있어야 하는 자리의 `null`도 거부한다. 금액과 건수는 10¹² 이하다. 같은 채널이 두 번 있으면 거부한다. **결과의 한계: 정한 자릿수로 반올림한 뒤 |값 × 10^자릿수| < 10¹⁵ 인 값만 낸다**(금액·건수는 9,999,999,999,999.99 까지, 비율은 999,999,999.999999 까지). 넘으면 계산하지 않고 거부한다(`422`. 가져온 줄을 더한 값이 넘을 때도 같다: 플레이북은 추정으로 바꾸지 않고 사유와 함께 멈춘다). 정수 인자(표본, 일평균 대상, 기간의 일수)도 10¹² 이하다. 이 범위에서는 JSON 수(배정밀도)가 십진값을 그대로 담아서 어느 쪽에서 읽어도(정수 변환, 십진 변환, 화면의 수) 같은 값이다. 범위를 넘으면 가장 짧은 십진 표기는 되돌아와도 정수로 읽은 값이 달라질 수 있다(60,599,999,999,998,990 은 …998,992 로 읽힌다): 근사값을 저장하지 않는다. 한계: 입력 상한 안의 예산(10¹²)이라도 매출이 10¹³ 이상이 되는 플랜은 저장되지 않는다.
- **0으로 나눔**: 분모가 0인 값은 `null`이고 `undefined_ratio` 경고가 붙는다(예산이 0인 채널의 CPA, 전환이 0인 CPA). 분자나 분모가 없는 값(`null`)은 경고 없이 `null`이다(객단가를 주지 않은 채널의 매출).
- **대조**: 산출물의 수와 계산기를 다시 돌린 수는 허용 오차 없이 같아야 한다(둘 다 위 자릿수의 값이다). 미디어 플랜, 증분 분석과 성과 요약은 저장할 때마다 이 대조를 한다(C.5의 저장 검사, AC6).
- **서술**: 미디어 플랜의 `rationale`과 증분 분석·성과 요약의 `interpretation`(모델이 쓰는 글)에는 숫자 글자를 쓸 수 없다(유니코드의 수 글자 전부. `number_in_text`). 글에서 수를 읽어 대조하지 않는다: 수는 구조화된 필드에만 있고, 사람이 읽는 `view.md`의 수는 코드가 그 필드 값을 틀에 끼워 만든다(한 함수가 필드의 십진값 그대로, 천 단위 쉼표만 넣어 적는다. 지수 표기나 이진 근사의 정수 변환을 거치지 않는다. HTML 내보내기도 십진값을 적는다). 한글로 풀어 쓴 수("절반", "삼천만")는 잡지 못한다(한계). 전략에는 이 금지가 없다: 전략의 서술에 든 수는 계산기가 검증하지 않는다(C.5).
- **경고**: 계산기는 계산할 수 있으면 답을 내고 조건을 `warnings[]`에 싣는다(위반과 같은 모양, `value`는 수 하나 또는 `null`). 화면의 즉시 재계산이 고치는 중의 표에도 답을 받게 하려는 것이다. "저장"이 "막음"인 경고가 있으면 그 산출물 버전은 저장되지 않고, "남김"인 경고는 산출물에 실려 화면과 승인 카드에 보인다.

| 경고 | 내는 계산기 | 조건 | 저장 |
|---|---|---|---|
| `share_sum_mismatch` | `mix.allocate` | 비중의 합이 1이 아니다 | 막음 |
| `below_min`, `above_max` | `mix.allocate` | 비중이 그 채널의 하한(`min_share`)보다 작거나 상한(`max_share`)보다 크다 | 막음 |
| `llm_guess` | `mix.forecast` | 가정치(`cpm`, `ctr`, `cvr`, `aov`, 증분 계수)의 출처가 `llm_guess`다 | 남김 |
| `unmeasured` | `mix.forecast` | 증분 계수가 없거나 출처가 `measured`가 아니다(미측정 가정). 모델이 추정한 증분 계수에는 `llm_guess`와 함께 둘 다 붙는다 | 남김 |
| `missing_values` | `perf.overview` | 한 묶음의 열에 빈 칸이 있다. `field`는 결과의 묶음과 열을 가리키는 JSON 포인터, `value`는 빈 줄 수다. 합과 그 값이 필요한 지표를 비운다 | 남김 |
| `undefined_ratio` | 전부 | 분모가 0이라 값을 낼 수 없다 | 남김 |
| `small_sample` | `lift.*` | 표본 부족: 집단당 전환이 100건 미만이다(설계는 예상 전환, 지역 비교는 사후 기간의 전환) | 남김 |
| `short_period` | `lift.two_group` | 관측 기간(`observed_days`)이 설계 기간(`design_days`)보다 짧다 | 남김 |
| `period_mismatch` | `lift.geo_did` | 사전 기간과 사후 기간의 길이(일 수)가 다르다 | 남김 |
| `ci_unavailable` | `lift.geo_did` | 집단당 지역이 4개 미만이다: "신뢰구간 산출 불가" | 남김 |
| `no_variance` | `lift.two_group`, `lift.geo_did` | 분산이 0이라 검정할 수 없다(전환이 전부 0이거나 전부 전환, 지역별 변화량이 전부 같음) | 남김 |
| `not_significant` | `lift.two_group`, `lift.geo_did` | p 값이 유의수준 이상이다 | 남김 |
| `no_lift` | `lift.two_group`, `lift.geo_did` | 증분 전환이 0 이하다. 증분 계수는 0이다 | 남김 |
| `factor_capped` | `lift.geo_did` | 증분 전환이 실험 집단의 전환보다 많다. 증분 계수는 1이다 | 남김 |

`lift.*`의 경고가 하나라도 있는 분석 결과를 배분표에 반영하려면 사용자의 확인이 따로 있어야 한다(F절의 `revisions`).

**미디어믹스 정의**
- `mix.allocate`: 채널 예산 = 총예산 × 비중. 금액의 가장 작은 단위(0.01)로 내림한 뒤, 목표 합계(총예산 × 비중의 합을 반올림한 값)에서 모자란 금액을 0.01씩, 버린 나머지가 큰 채널부터(같으면 입력 순서) 더한다(최대 잔여법). 비중의 합이 1이면 예산의 합은 총예산과 같다. `unallocated` = 총예산 − 배분한 합(비중의 합이 1을 넘으면 음수). 계산기는 상·하한을 확인만 하고 비중을 고치지 않는다.
- `mix.forecast` (채널마다): 노출 = 예산 ÷ CPM × 1000, 클릭 = 노출 × CTR, 전환 = 클릭 × CVR, CPA = 예산 ÷ 전환, 매출 = 전환 × 객단가, ROAS = 매출 ÷ 예산, 증분 전환 = 전환 × 증분 계수, iCPA = 예산 ÷ 증분 전환, 증분 매출 = 매출 × 증분 계수, iROAS = 증분 매출 ÷ 예산. 객단가나 증분 계수가 없는 채널은 그것을 쓰는 값이 `null`이고, 그런 채널이 하나라도 있으면 그 열의 합계도 `null`이다.
- `mix.actuals`: 채널별로 지출·노출·클릭·전환·매출을 더한다. 값이 빈 줄이 하나라도 있는 열은 그 채널의 합이 없다(일부만 더하지 않는다). CPM = 지출 ÷ 노출 × 1000, CTR = 클릭 ÷ 노출, CVR = 전환 ÷ 클릭, 객단가 = 매출 ÷ 전환, CPA = 지출 ÷ 전환, ROAS = 매출 ÷ 지출.
- `perf.overview`는 양끝을 포함한 날짜(YYYY-MM-DD)로 거른다. `period`는 실제 줄의 첫날과 끝날(`date_from`, `date_to`)이다. 해당 줄이 없으면 계산을 거절한다. `rows`는 매체별로 첫 등장 순서, `daily`는 날짜(`date`), `weekly`는 ISO 주의 월요일(`week_start`) 오름차순이다. 빈 날·주는 만들지 않는다. `campaigns`는 이름이 있는 줄만 매체와 이름(`channel`, `campaign`)으로 묶어 지출 내림차순으로 싣는다. 이름 없는 줄도 다른 묶음과 합계에는 포함한다.
- **가정치**는 `cpm`, `ctr`, `cvr`, `aov`이고 **증분 계수**(`incrementality`, 0~1: 전환 가운데 광고가 없었으면 일어나지 않았을 몫)는 따로 센다. 둘 다 `{ value, source }`로 계산기에 들어간다. 비중은 가정치가 아니라 계획의 결정값이다(출처가 없고 사람이 승인한다).

**통계 정의** (유의수준 `alpha` 0.05 양측, 검정력 `power` 0.8 기본. 정규·t 분포는 십진 60자리로 구한다: 정규 분포는 erf의 급수, t 분포는 정수 자유도의 닫힌 식, 분위수는 뉴턴법. 공표된 분포표(`test_calc_lift.py`)와, 다른 방법으로 구한 값(`test_calc_exact.py`)과 대조한다)
- 유리수로 정해지는 값(전환율, 차이, Lift, 증분 전환·매출, iCPA, iROAS, 증분 계수, 지역 변화량, 설계의 절대 효과 d = p₁ × 상대 효과와 기대율 p₂ = p₁ + d)은 분수로 정확히 계산해 반올림한다: 증분 전환 8건에 지출 1이면 iCPA는 0.125 → 0.13이고, 기준 전환율 0.01075에 상대 효과 0.05면 절대 효과는 0.0005375 → 0.000538이다. 설계의 표본은 k = (z 합)²만 십진 60자리의 값이고 나머지 식은 분수라 올림까지 정확하다(p₁ 0.25, 상대 효과 0.00001이면 집단당 470,934,353,830명). 무리수인 값의 계산은 "수의 규칙"의 "계산"을 따른다.
- `lift.two_group`: 전환율 p = 전환/대상. 검정은 합동 분산 두 비율 z 검정(p̄ = 두 집단의 전환 합 ÷ 대상 합, SE = √(p̄(1−p̄)(1/n_t + 1/n_c)), 양측 p 값). 전환율 차이의 95% 신뢰구간은 비합동 Wald(SE = √(p_t(1−p_t)/n_t + p_c(1−p_c)/n_c)). Lift % = (p_t − p_c) / p_c, 신뢰구간은 델타 방법: 비율 p_t/p_c의 선형 척도 근사 Var = Var(p_t)/p_c² + p_t²·Var(p_c)/p_c⁴ (Var(p) = p(1−p)/n)로 Lift ± z·√Var다(로그 척도가 아니다). 증분 전환 = (p_t − p_c) × n_t, 구간은 차이의 구간 × n_t. iCPA = 지출 / 증분 전환(증분 전환이 0 이하면 `null`). 증분 매출 = (대상당 매출의 차이) × n_t, iROAS = 증분 매출 / 지출. 대조 집단의 전환이 0이면 Lift는 `null`이다.
- `lift.design`: 집단당 표본 n = (z₀.₉₇₅ + z₀.₈)² × [p₁(1−p₁) + p₂(1−p₂)] / (p₁ − p₂)²의 올림(p₂ = p₁ × (1 + `mde_relative`)). 두 집단은 같은 크기이고 일평균 대상 수(`daily_users`)는 두 집단의 합이다: 기간 = 2n ÷ 일평균 대상 수의 올림(일). 주어진 표본(`sample_per_group`)에서의 최소 검출 효과는 같은 식을 차이 d = p₂ − p₁에 대해 푼 (n + k)d² − k(1 − 2p₁)d − 2k·p₁(1−p₁) = 0의 양의 근이다(k는 위 z 합의 제곱). `mde_relative`와 `sample_per_group` 가운데 하나만 준다. 설계가 될 수 없는 입력은 거부한다(`422`): z(1−α/2) + z(power)가 0 이하(검정력이 낮고 유의수준이 높다), 기대 전환율 p₂가 1 이상(정방향과 역산 모두), 집단당 표본이 2 미만이거나 10¹² 초과(역산이 받는 표본의 상한과 같다).
- `lift.geo_did`: 지역별 일평균 전환의 (사후 − 사전)을 구해 실험 지역 평균에서 대조 지역 평균을 뺀다(추정치의 단위는 지역·일당 전환). 일평균은 그 지역·기간에 줄이 있는 날의 평균이다. 신뢰구간은 지역별 변화량에 대한 두 집단 t 검정이고 합동 분산이다(Welch가 아니다): s² = 두 집단의 편차 제곱합 ÷ (n_t + n_c − 2), SE = √(s²(1/n_t + 1/n_c)), 자유도 n_t + n_c − 2. 집단당 지역이 4개 미만이면 추정치만 내고 "신뢰구간 산출 불가"를 표시한다(`ci_low`·`ci_high`·`t`·`df`·`p_value`가 `null`). 증분 전환 = 추정치 × 실험 지역의 사후 기간(지역 × 일). iCPA = 실험 지역의 사후 지출 / 증분 전환, 증분 매출은 매출로 같은 계산을 한 것이다(지출·매출이 빈 줄이 있으면 `null`). 계산하지 않고 거부하는 것(`422`): 한 지역이 두 집단에 소속, 같은 지역·날짜의 줄이 둘, 사전이나 사후 줄이 없는 지역, 사전 기간이 사후 기간보다 뒤, 한 집단의 지역이 없음.
- **증분 계수**(`incrementality_factor`)는 `lift.two_group`·`lift.geo_did`의 출력이다: 증분 전환 ÷ 실험 집단의 전환(2집단은 (p_t − p_c) / p_t, 지역 비교는 증분 전환 ÷ 실험 지역의 사후 전환). 증분 전환이 0 이하면 0(`no_lift`), 실험 집단의 전환보다 많으면 1(`factor_capped`)이다. 유의하지 않은 결과에도 값은 나오고 `not_significant` 경고가 붙는다. 미디어 플랜의 `measured` 증분 계수는 이 출력만 쓴다(플레이북이 따로 유도하지 않는다). 증분 CSV에는 채널 열이 없으므로 어느 채널의 실험인지는 분석을 시작할 때 인자로 정한다(C.5).
- 표본 부족 경고: 집단당 전환 100건 미만, 또는 관측 기간이 설계 기간보다 짧음.

**증거 대조 규칙** (`evidence.match`)
- 인용구는 20자 이상이어야 하고 정규화한 스냅샷 글에 있어야 한다. 인용구 검사에는 `evidence_rules.match.normalize`의 NFC, 공백 축약, 따옴표 통일, 대소문자 무시, 천 단위 쉼표 제거와 대시·마이너스, 물결, 전각 숫자의 표기 통일을 쓴다. 숫자가 든 낱말 중간에서 자른 인용은 인정하지 않는다. 최소 길이는 늘릴 수만 있고 공백 축약과 천 단위 구분 기호 제거는 필수다.
- `numbers_must_be_in_quote`는 항상 true다. 사실의 `text`에 유니코드 숫자 범주(Nd·Nl·No, 전각·원문자 포함) 글자가 하나라도 있으면 **인용구 안에 원문 한 문장 또는 연속된 여러 문장이 통째로** 있어야 하고 그 문장을 그대로 써야 한다. 출처마다 같은 인용구가 여러 번 나오면 그중 한 자리에서 모든 조건을 만족해야 한다. 유효 버전으로 올리기 직전에도 다시 검사한다.
- 이 추가 검사에서는 원래의 스냅샷 글, 인용구와 주장을 각각 NFC로 맞추고 연속 공백을 한 칸으로 줄이며 양끝 공백만 뺀다. 마침표도 생략할 수 없다. 수치의 값, 부호, 단위, 대소문자, 따옴표, 천 단위 쉼표를 바꾸지 않는다. 문장을 고쳐 쓰거나 떨어진 구절을 합치면 미확인으로 내린다. 해석과 요약은 `inferences`에 적는다.
- 문장의 시작은 글 처음 또는 앞 문장의 종결 부호 뒤 공백 다음이다. 종결 부호 뒤에는 공백이나 글 끝이 와야 한다. 한국어 서술문은 한글 음절에 이어진 `다.`를 경계로 인정한다. `12.5%`, `No. 5`, `1. 2024년`의 점은 경계가 아니다. 줄바꿈과 탭은 공백이다. 수집 중 잘릴 수 있어 글 끝 자체는 종결 부호가 아니다. 제목이 바로 앞에 있으면 제목부터 옮겨야 한다. 다른 종결 방식이나 표·목록은 맞는 내용도 미확인이 될 수 있다.
- 3.0.0부터 `numbers_missing[]`·`numbers_unclear[]` 대신 `numeric_sentence_matched`를 읽는다. 수치 문장 일치는 true, 불일치·판단 불가는 false(`numeric_sentence_mismatch`, `/claim`, 저장 검사에서는 해당 사실의 `text`), 숫자 없는 주장이나 주장 생략은 null이다. 인용구 위반은 `quote_too_short`와 `quote_not_found`(`/quote`)다. 위반이 하나라도 있으면 `matched`는 false다.
- 숫자 글자 없이 말로 쓴 수(`절반`, `두 배`) 등은 인용구만 검사한다. L2는 스냅샷과의 대조 결과다. 원문의 진위나 문맥상 뜻은 사람이 확인한다(L3).
- 증거 저장소는 대조하기 전에 그 증거의 파일이 저장한 그대로인지 본다(B절의 `content_hash`). 대조할 글이 없으면 `no_snapshot`, 파일이 바뀌었으면 `snapshot_changed` 위반이고 등급은 오르지 않는다.
- 등급: `web_url`은 실패 L0, 저장 L1, 대조 통과 L2, 사람 확인 L3. `local_file`은 저장 L1, 참조한 행·열의 값이 일치하면 L2다: 가져온 표(`table.json`)에서 선택자(채널·기간)로 고른 줄을 계산기(`mix.actuals`, `lift.*`)에 넣어 다시 계산한 값이 산출물에 적힌 값과 같을 때다(한 칸이 아니라 고른 줄들의 집계를 대조한다). `calc`는 재현 가능하므로 L2. `user_input`은 사용자가 직접 넣은 값이므로 L3이며 "사용자 제공"으로 표시한다.

**신뢰 지표 산식** (홈 화면)
- 계약 통과율 = 첫 시도에 모든 검사를 통과한 `judge` 단계 수 / 전체 `judge` 단계 수 (프로젝트, 최근 30일). 기본 검사만 하는 `custom.run`은 분자와 분모에서 모두 뺀다. 내 작업만 있으면 `{ count: 0, total: 0, rate: null }`이다. 결과가 난 단계(`succeeded`, `failed`)만 세고, 기간은 그 실행이 시작된 때로 가른다. 사람이 재시도시킨 단계는 그 재시도의 시도 횟수로 본다.
- 증거 비율 = 증거 등급 L2 이상인 `fact` 주장 수 / 전체 `fact` 주장 수 (유효 버전 기준). 주장이 든 증거가 전부 L2 이상이어야 센다. 보관한 산출물은 뺀다. 두 비율은 분수로 나눈 뒤 계산기의 `share` 자릿수(소수 4자리, 0에서 먼 쪽 반올림)로 맞춘다(수의 규칙).
- 미측정·추정 건수 = 유효 미디어 플랜의 `source=llm_guess` 가정치(`cpm`, `ctr`, `cvr`, `aov`) 수 + `measured`가 아닌 증분 계수 수. 증분 계수가 비어 있는 채널도 측정값이 아닌 것으로 센다. 모델이 추정한 증분 계수는 뒤의 것으로 한 번만 센다(경고는 `llm_guess`와 `unmeasured`가 따로 붙지만 집계는 합이다). 보관한 산출물은 뺀다.
