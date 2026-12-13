# Haven MVP 인수 보고서 (M5)

- 기준: [haven-mvp-prd.md](haven-mvp-prd.md) §10의 인수 기준 1~14. 실행한 날 2026-12-13.
- 검증한 코드: 브랜치 `feat/m5-accept`. 제품 코드(플러그인·앱·UI)는 커밋 `7aa3af4`에서 멈췄다. 그 뒤 `87ec143`까지는 PRD의 AC1 (c) 문구, 부록, 검증 스크립트 둘(`e2e-path-b.sh`의 주석, `e2e-path-a.sh`의 키 검사)만 달라졌고, 그 뒤의 커밋은 이 보고서와 화면 캡처뿐이다. 아래 표의 명령은 전부 `7aa3af4` 이후에, **전부 새로 만든 격리 HOME에서** 다시 돌렸다(검증 1라운드 뒤의 재실행. §2).
- 기기: macOS(Darwin 25.5, arm64) 한 대. Hermes는 고정 커밋 v1.0.2(`750c82d8c6ea`).
- 판정 말: **통과**(기준 전부를 이 저장소의 명령으로 확인) · **부분**(자동으로 볼 수 있는 부분은 통과, 나머지는 사람이 해야 함) · **미충족** · **미검증**.

## 1. 결론

MVP는 **조건부로 인수할 수 있는 상태**다. 14개 기준 가운데 10개가 통과, 4개가 부분이고 미충족은 없다.
부분 4개의 남은 조각은 전부 이 작업에서 할 수 없는 것이다: 서명·공증(인증서), 실제 모델(실키), 실제 Aside·ego 브라우저.
그 조각들은 §6에 사람이 할 순서로 적었다.

**운영자가 2026-12-13에 문구 변경으로 확정한 것**: AC1 (c). 처음 Haven을 까는 Hermes에서는 제거 뒤에도 Hermes가 스스로 적은 기록이 남아 옛 문구("설정 파일이 설치 전과 같음")는 글자 그대로 충족되지 않았다. 제품은 그대로 두고 문구를 "Haven이 쓴 것이 모두 되돌려지고, 남는 것은 Hermes가 스스로 적는 기록뿐"으로 고쳤다(PRD §10의 1). 아래 AC1 (c)는 새 문구로 판정했다.

| AC | 기준 | 판정 | 남은 것 |
|---|---|---|---|
| 1 | 듀얼 설치 | 부분 | Gatekeeper(서명·공증), 실제 새 macOS 계정 |
| 2 | 계약 강제 | 통과 | |
| 3 | 버전과 승인 | 통과 | |
| 4 | 인박스 분리 | 통과 | |
| 5 | 리서치 신뢰 | 통과 | |
| 6 | 수치 결정론 | 통과 | |
| 7 | 3축 추적 | 통과 | |
| 8 | 소재·추적 일관성 | 통과 | 실제 매체 CSV(더미로만 봄) |
| 9 | 답변 형식 | 부분 | 사람 판정 20개 표본(실키) |
| 10 | 품질 고정 | 부분 | 실제 모델로 5회(실키) |
| 11 | 연동·권한 | 부분 | 실제 Aside·ego 연결·시험 |
| 12 | 칸반과 정체 | 통과 | |
| 13 | 에이전트 관리 | 통과 | |
| 14 | 무인 실행 전제 | 통과 | |

## 2. 무엇을 어떻게 돌렸나

모든 실행은 `scripts/new-home.sh`가 만든 격리 HOME에서 했다. 운영자의 `~/.hermes`·`~/.haven`·`/Applications`·브라우저에는 닿지 않았고,
앱과 Chromium은 바깥 샌드박스(`sandbox-exec`) 안에서 띄워 실제 계정의 `~/Library` 11개 경로가 실행 전후 같은지 검사했다.
`launchctl`로 등록한 것은 없다(실행 전후 `launchctl list | grep -i -E "hermes|haven"` 같음). 통과는 종료 코드가 아니라
각 스크립트의 마지막 줄 `<이름>: 통과`로 가렸다(macOS의 bash 3.2는 EXIT 트랩이 있으면 죽은 스크립트도 0을 낼 수 있다).

HOME은 넷을 새로 만들어 썼다: (가) 고정 커밋 Hermes를 새로 깔아 호환성 4개와 플레이북·화면·데스크탑 검증을 차례로, (나) Path A, (다) Path B 두 번(첫 설치, 같은 HOME에서 다시), (라) 회귀 세트. 최신 Hermes만 앞서 그 커밋을 깔아 둔 HOME을 다시 썼다.

| 명령 | 본 것 | 결과 | 커밋 |
|---|---|---|---|
| `bash scripts/check.sh` | 단위 테스트 전부, 타입 검사, UI 번들, 셸 문법 | 통과: pytest 1188, node 39, UI 138 | 이 보고서의 커밋 |
| `python evals/run.py` (가짜 공급자) | 유형 6가지 × 사례 5개 × 5회, 키 집합·검사 | 통과: 30개 사례 전부 ✓ | `87ec143` |
| `scripts/compat-hermes.sh pinned` (새 HOME 가) | Hermes 계약 테스트 4개(install·setup·kanban·agents), 설치부터 | 통과 4/4 | `7aa3af4` |
| `scripts/e2e-research.sh` (가) | 리서치 한 줄기, 권한, 정체 판정, 인박스 | 통과 | `7aa3af4` |
| `scripts/e2e-mix.sh` (가) | 전략 → 미디어 플랜 → 증분, 계산기 재실행 대조 | 통과 | `7aa3af4` |
| `scripts/e2e-content.sh` (가) | 콘텐츠 고정 단계, 부분 승인, 추적 표 | 통과 | `7aa3af4` |
| `scripts/e2e-ui.sh` (가) | Hermes 대시보드의 Haven 화면 M1~M4(실제 Chromium) | 통과 | `094d036` |
| `scripts/e2e-chromium.sh` (가) | 내장 Chromium으로 공개 페이지 읽기, 내부 주소 거부 | 통과 | `094d036` |
| `scripts/e2e-desktop.sh` (가) | 데스크탑 앱 안의 화면(M3·M4 포함), 묶인 앱 | 통과 | `094d036` |
| `scripts/e2e-path-a.sh` (새 HOME 나) | Path A: DMG, 설치, 모델 연결, 샘플 화면과 그 승인 표시, 키가 남은 자리, 자동 시작, 제거 | 통과 | `87ec143` |
| `scripts/e2e-path-b.sh` (새 HOME 다, 첫 설치) | Path B: 플러그인 설치, Hermes 화면 승인, Attach, 제거 후 파일 비교 | 통과 (원본 비교: 다르다. 다른 것은 Hermes의 기록뿐) | `094d036` |
| `scripts/e2e-path-b.sh` (같은 HOME 다, 두 번째) | 같은 것 | 통과 (원본 비교: 같다) | `87ec143` |
| `scripts/compat-hermes.sh latest` | 최신 Hermes에서 같은 계약 테스트 | 통과 4/4 | `87ec143` |

**검증 1라운드에서 드러나 바로잡은 것**

- **재사용한 HOME이라 통과한 근거가 있었다.** Path B의 파일 비교는 Hermes의 기록이 이미 남아 있던 HOME에서만 "전부 같음"이었고, "Hermes가 첫 기동 때 그 줄을 적는다"는 전제가 틀렸다(적는 때는 프로필이 둘 이상이 된 뒤의 첫 기동이다). 스크립트는 이제 원본 바이트 비교의 결과와 남은 차이의 진단을 따로 내고, 표의 두 줄처럼 첫 설치와 두 번째를 나눠 적는다.
- 같은 종류의 전제가 더 있는지 보려고 공유 설치(`/private/tmp/hv-0aXYf6`)에서 돌렸던 검증 일곱 개를 전부 새 HOME (가)에서 다시 돌렸다. 결과: 일곱 개 전부 통과했다(고정 커밋 호환성 4개, 리서치, 미디어 플랜·증분, 콘텐츠, 대시보드 화면, 내장 Chromium, 데스크탑 앱). 재사용 HOME에 기대고 있던 근거는 Path B의 파일 비교 하나였다. 실제 게이트웨이의 응답 둘(`GET /agents`, `GET /evidence/{id}`, §4)은 공유 설치에서 읽은 그대로이고 검증자가 따로 다시 읽었다.
- 끊긴 설치가 빈 샘플 프로젝트를 남기던 것, 샘플의 승인이 사람의 승인과 구분되지 않던 것, 공급자가 되돌려 보낸 키가 오류 글에 일부 남을 수 있던 것을 고쳤다(§4).
- 그 전에 고친 검증 스크립트 쪽 둘: `e2e-research.sh`의 단계 목록(리서치에 `load` 단계가 생김), `compat-hermes.sh`의 통과 판정(마지막 줄 뒤의 정리 메시지).

`e2e-content.sh`와 `e2e-ui.sh`는 다른 Hermes가 돌고 있으면 스스로 거부하므로 혼자 돌린다. 공유 설치는 이번 재실행에 쓰지 않았다. 그 설치의 플러그인 연결은 이 작업 트리를 가리키고(전에는 지워진 `haven-m4-ui`였다), 그 안의 `sample` 프로젝트는 이전 방식으로 만든 것이라 아래의 승인 표시가 없다.

## 3. 기준별 결과

### AC1 듀얼 설치 — 부분

**(a) Path A** `scripts/e2e-path-a.sh` 통과. Hermes도 Haven도 없는 새 HOME에서:

- `npm run dmg` → `Haven-0.1.0-arm64.dmg`(116MB). `hdiutil verify` VALID, 형식 UDZO. 서명 없음(`Signature=adhoc`, `TeamIdentifier=not set`). 마운트하지 않았다.
- `.app`을 격리 HOME의 `Applications/`로 복사해 실행 → 준비 화면(고르기 → 진행 → 모델 연결) → Hermes 설치·기동 → 샘플 프로젝트 화면.
  **앱 시작부터 샘플 화면까지 234초**(기준 15분. 여섯 번의 실행이 221~263초였다. 앱 묶기는 따로 23~35초).
- 화면: 프로젝트 `샘플 · 담소 티 봄 정기배송`, 내 차례 1장(미디어 플랜 승인 대기), 완료·안 읽음 2건(리서치, 콘텐츠 기획). 캡처 `captures/m5/path-a-sample.png`, `path-a-setup.png`.
- 샘플의 승인 표시: 샘플 로그 147줄이 전부 `actor=system, origin=sample`이고 사람의 줄은 없다. 승인된 버전 4개의 `approved_by`가 `system`이고, 앱의 산출물 목록은 "승인 · 샘플(설치가 넣음)"으로 보인다(캡처 `path-a-sample-approvals.png`). 내 차례 카드에도 같은 출처 표시가 붙는다.
- 설치 결과: Hermes 고정 커밋, `.managed` 잠금, 플러그인은 `~/.haven/plugin`(앱에서 복사)에 연결, 앱 묶음 안 `__pycache__` 0개, CMO 프로필에 Haven 스킬 11개.
- 모델 연결: 앱이 넣은 주소·모델·키가 루트와 프로필 4개의 `config.yaml`(권한 600)에 적혔다. 가짜 공급자는 키가 틀리면 401을 내는데, 시험 호출 1건과 CMO 한 턴의 요청 2건이 모두 저장한 키를 실어 왔다. 그 키를 격리 HOME 전체(Hermes의 로그·대화 기록, 앱의 결과 파일 포함. Hermes를 설치한 폴더만 뺌)에서 찾으면 그 설정 파일 다섯 곳과, Hermes가 설정 파일을 스스로 떠 두는 사본(`backups/config/config.yaml.*`) 다섯 개에만 있다. 전부 권한 600이다.
- 로그인 자동 시작: 켜면 격리 HOME의 `Library/LaunchAgents/com.haven.desktop.login.plist`가 생기고(`plutil -lint` OK, 이 앱을 가리킴) 끄면 없어진다. 파일만 봤다.
- 제거: 앱 묶음의 `haven-uninstall.sh` → 게이트웨이 종료, 프로필 4개 삭제, 설치 기록·자동 시작 파일 삭제, 워크스페이스는 남음.

**(b) Path B** `scripts/e2e-path-b.sh` 통과. Hermes만 있는 HOME(`~/.hermes`, 공식 설치 스크립트로 설치)에서:

- `hermes plugins install file://<배포 묶음 저장소> --enable --yes-deps` → `hermes haven setup`(프로필 4개, 샘플 프로젝트) → `doctor` 전부 ✓. Haven 전용 런타임은 생기지 않았다.
- `hermes dashboard`의 Haven 탭을 실제 Chromium으로 열어 미디어 플랜 카드의 "승인"을 눌렀다 → 내 차례 0, 버전 `approved`. 캡처 `captures/m5/path-b-hermes-before.png`, `path-b-hermes-approved.png`.
- Haven 앱(서명 없는 묶음)은 이 계정의 Hermes를 찾아 "기존 Hermes에 연결"을 보였고, 그 버튼을 누르니 붙었다(`mode: attached`, 설치·기동 없음). 다시 열면 묻지 않고 붙는다. 캡처 `captures/m5/path-b-attach.png`.
- 사용자의 Hermes에는 Haven이 모델 설정을 쓰지 않는다(`hermes haven model` 거부 확인).

**(c) 제거 후 파일 비교 — 새 문구로 통과.** 같은 스크립트가 `hermes haven uninstall` → `hermes plugins remove haven-marketing` 뒤에 원본 바이트 비교와 남은 차이의 진단을 따로 낸다. 통과 조건은 "다른 것이 정확히 아래 목록"이고 목록 밖의 차이는 하나라도 실패다.

- **첫 설치(새 HOME)**: 원본 비교는 **다르다**. 설치 전의 설정 파일 440개 가운데 `config.yaml`을 뺀 439개와 `.env`는 SHA-256이 같다. 다른 것은 이 일곱 가지뿐이다.
  - `config.yaml`의 `gateway.multiplex_profiles: true` 한 줄(1427행 추가, 있던 줄은 그대로). Haven이 아니라 Hermes가 적는다: 프로필이 둘 이상이 된 뒤의 첫 게이트웨이 기동에서 그 값을 설정 파일에 스스로 적는다(`hermes_cli/gateway_multiplex_mode.py`). Haven이 프로필 4개를 만들어서 생기는 일이다.
    사용자에게 미치는 영향: 프로필이 하나로 돌아간 Hermes에서는 동작이 달라지지 않는다(고정판 소스 기준: 프로필이 하나면 Hermes는 그 값과 상관없이 게이트웨이를 묶지 않는다). 사용자가 나중에 프로필을 더 만들면 Hermes가 어차피 적는 값이다.
  - 새 파일 6개: `profiles/.deleted/haven-{cmo,planner,producer,researcher}`(Hermes의 프로필 삭제 표식, 내용 `deleted`), `cron/.jobs.lock`·`cron/.tick.lock`(0바이트 잠금 파일).
- **같은 HOME에서 두 번째 설치·제거**: 원본 비교도 **같다**(설정 파일 446개 전부).
- Haven은 자기가 쓰지 않은 그 기록을 지우지 않는다. 옛 문구("설치 전과 같음")로는 첫 설치가 충족되지 않았고, 운영자가 문구를 고쳤다(§1).

한계와 조건:

- **Gatekeeper 경고 없음은 미검증: 서명 필요.** 서명 없는 DMG는 다른 Mac에서 열 때 Gatekeeper가 막는다.
- 새 macOS 사용자 계정이 아니라 새 격리 HOME이 대역이다. 키체인, TCC 권한 창, 로그인 항목의 실제 동작, DMG를 끌어다 놓는 과정은 보지 못했다. 검증의 앱은 바깥 샌드박스 안에서 `--no-sandbox`로 돈다(출시 설정과 다르다).
- 준비 화면은 창을 보이지 않게 띄우고 사람 대신 그 화면의 버튼·입력 칸을 눌러서 봤다("준비하기", "기존 Hermes에 연결", 모델 연결 폼과 "확인하고 저장", 자동 시작 체크 상자). 눌러 보지 않은 것: 실패 화면의 "다시 시도"·"연결 방식 다시 고르기"와 "나중에"(순서는 단위 테스트 `setup-flow.test.js`가 본다), 앱 메뉴의 "AI 모델 연결…"·"로그인할 때 Haven 시작"·"연결 방식 다시 고르기"(한 번도 돌려 보지 않았다).
- 모델 연결의 시험 호출은 가짜 공급자로만 통했다. 실제 공급자가 이 요청(모델과 메시지 하나)을 받는지는 미검증: 실키 필요.
- (c)는 두 명령을 다 했을 때다. `hermes haven uninstall`만 하면 `plugins.enabled`의 `haven-marketing` 한 줄이 남는다(그 줄은 Hermes의 `plugins install --enable`이 쓴 것이라 `plugins remove`가 지운다).
- 비교 범위는 `config.yaml`, `.env`, `SOUL.md`, `auth.json`, `profiles/`, `plugins/`, `skills/`, `cron/`, `hooks/`, `memories/`다. 로그·캐시·대화 기록·실행 중 상태 파일은 설정이 아니라서 넣지 않았고, `cron/ticker_*`(게이트웨이가 돌 때마다 고쳐 쓰는 시각 파일)도 뺐다. 기준선은 게이트웨이를 한 번 띄워 본 Hermes다. Hermes가 남기는 기록의 목록은 고정 커밋에서 본 것이다: 다른 버전의 Hermes가 다른 것을 남기면 스크립트가 실패로 알린다.
- Path B의 플러그인은 격리 HOME 안의 Git 저장소에서 받았다. 공개 저장소에서 받는 것과 다른 점은 주소뿐이지만 배포 주소는 아직 없다.

### AC2 계약 강제 — 통과

`plugin/tests/test_contract_enforcement.py`: 계약 밖 어휘·금지 문자 20건이 모두 저장 거부되고 위반 필드와 허용 목록이 돌아온다. "어휘에 추가" 뒤 같은 값이 통과한다(금지 문자는 추가도 거부). `check.sh`에 포함.

### AC3 버전과 승인 — 통과

`test_approvals.py`, `test_state_versions.py`: 승인된 버전의 해시 불변, 상위 유효 버전이 바뀌면 `drifted`와 차이, 같은 산출물의 대기 카드 1장.
화면은 `e2e-ui.sh`가 본다(브리프 수정 요청 → v2 → 승인, 근거가 바뀐 표의 "그대로 승인").

### AC4 인박스 분리 — 통과

`test_research_run.py`, `test_rest_m2.py`, `e2e-research.sh`: 리서치 완료물은 "완료·안 읽음"에만 나오고 승인 카드·알림이 없다. 열면 읽음이 된다.
샘플 프로젝트의 홈도 같은 모양이다(내 차례 1 · 완료·안 읽음 2, `test_sample_project.py`).

### AC5 리서치 신뢰 — 통과

`test_research_type.py`, `test_research_run.py`, `evals/run.py`의 리서치 세트: 저장된 사실의 증거가 전부 L2 이상이고, 인용구가 스냅샷에 없는 사실은 저장되지 않는다(미확인으로 내린다).
이번에 고친 것: 리서치가 브리프를 **읽은 때**의 근거 해시를 기록한다(§4). 화면의 사실 글 앞에 딸려 온 원문 제목 줄은 문장과 떼어 보인다.

### AC6 수치 결정론 — 통과

`test_mix_plan.py`, `test_lift_playbooks.py`, `test_plan_integrity.py`, `e2e-mix.sh`: 미디어 플랜과 증분 분석의 모든 수가 계산기 재실행과 같다. `llm_guess` 가정치에 경고가 붙는다.
화면에서 수 → 계산기·입력·파라미터로 가는 길은 `ui/test/planning.test.tsx`와 `e2e-ui.sh`가 본다. 신뢰 지표의 비율도 이제 계산기와 같은 분수 반올림이다(§4).
한계: 매체 프리셋의 `verified`는 false다. 실제 매체에서 내려받은 CSV로는 확인하지 않았다(미검증: 실제 매체 CSV).

### AC7 3축 추적 — 통과

`ui/test/research.test.tsx` "산출물 10개 중 과거 버전에서 한 번에 위임 대화, 두 번에 그 버전의 증거를 본다"(화면 테스트). 실제 화면은 `e2e-ui.sh`.

### AC8 소재·추적 일관성 — 통과

`test_assets.py`, `test_tracking_races.py`, `e2e-content.sh`: 소재 코드가 소재 목록, 네이밍 표, UTM 표, 내보낸 CSV·HTML에서 같다.

### AC9 답변 형식 — 부분

통과한 것(자동): 답변의 칩이 가리키는 증거 ID가 실재하는지 보는 검사가 돈다(없는 증거를 가리키면 깨진 인용으로 기록한다. `test_answer_format.py`, `e2e-kanban.sh`). 설정에서 끈 규칙은 프롬프트 섹션에서 빠진다(다음 세션부터).
**미검증: 실키 필요.** 실질 답변 20개 표본을 사람이 판정하는 부분(18개 이상이 결론 먼저·요약·사실/추론 구분)과 그 20개의 칩이 모두 실재하는지는 실제 모델의 답이 있어야 한다.

### AC10 품질 고정 — 부분

통과한 것: `evals/run.py`를 가짜 공급자로 돌려 유형마다 5회 모두 `data.json`의 키 집합이 같고 코드 검사를 통과한다. 섹션을 빼라는 요청에도 유지된다(반려 뒤 재작성).
**미검증: 실키 필요.** 실제 모델로 5회는 돌리지 않았다. 명령은 준비돼 있다: `python evals/run.py --base-url … --model … --api-key-env …`.

### AC11 연동·권한 — 부분

통과한 것: 권한 없는 에이전트의 리서치 도구 호출과 차단 도메인 접근이 거부되어 로그에 남고, 권한 회수가 바로 통한다(`test_connectors.py`, `test_research_tool.py`, `test_research_urls.py`, `e2e-research.sh`).
내장 Chromium은 실제로 공개 페이지를 읽었고 내부 주소로 이어지는 페이지는 읽지 않았다(`e2e-chromium.sh`). 연동 센터의 연결·시험·상태 표시는 가짜 끝점으로 봤다(`e2e-ui.sh`).
**미검증: 실제 Aside·ego 브라우저.** 이 기기의 `aside` CLI와 운영자의 브라우저는 쓰지 않았다.

### AC12 칸반과 정체 — 통과

`test_stall.py`(임계치, 1회 재시도 뒤 정체 카드, 재시도·취소·건너뛰기), `e2e-research.sh`(응답 없는 모델 → 한 번 다시 시킴 → 인박스 정체 카드 → 사용자가 재시도하면 새 작업자가 끝냄), `e2e-kanban.sh`(부록 C.1 표의 상태 대응).

### AC13 에이전트 관리 — 통과

`test_agents.py`, `e2e-agents.sh`: 추가·복제·비활성화, 새 에이전트의 연동 권한은 전부 없음, 터미널·코드 실행·일반 파일 쓰기는 켤 수 없다.
지휘자 변경 `GET /agents`의 `guard_pending`(7149f40)을 다시 확인했다: 단위 테스트와 실제 게이트웨이 응답(§4).

### AC14 무인 실행 전제 — 통과

`test_cli.py`, `test_runner_engine.py`, `e2e-kanban.sh`: `hermes haven run <플레이북> --project … --args …`가 `origin=routine`으로 돌고 게이트에서 멈춰 "루틴" 표시가 붙은 카드가 생긴다.

## 4. 이번 노드에서 한 일

**데스크탑 셸** (`desktop/`)
- 준비 화면: 연결 방식 고르기(이 계정에 Hermes가 있을 때만 "기존 Hermes에 연결"), 진행 한 줄과 세부 로그, 실패 원인 한 문장과 다시 시도. 선택은 `~/.haven/app/shell.json`에 기억한다.
- "AI 모델 연결": OpenAI 호환 주소·모델·키를 받아 시험 호출로 확인한 뒤 전용 런타임의 설정 파일에 쓴다(`hermes haven model`). 이것이 없으면 Path A 사용자는 터미널 없이 키를 넣을 길이 없었다.
- 로그인 자동 시작(파일 쓰기·지우기), 제거 스크립트(`haven-uninstall.sh`), DMG 대상(`npm run dmg`).
- 배포 묶음(`scripts/build-plugin.sh`): 플러그인 + 프로필 + 스킬 + 샘플 자료. 앱과 `hermes plugins install`이 같은 것을 쓴다. 앱은 묶음을 `~/.haven/plugin`으로 복사해 잇는다(M0가 남긴 "묶음 안 `__pycache__`", "앱을 옮기면 연결이 끊김" 두 가지를 닫았다).

**스킬 팩과 샘플 프로젝트**
- `skills/`에 PRD §6.5의 11개. 각 스킬은 플레이북으로 가는 안내이고 수치·계약 규칙을 적지 않는다(`test_skill_pack.py`가 목록과 "숫자 없음"을 본다).
- 샘플 프로젝트는 지어낸 브랜드(담소 티)의 고정 입력을 **실제 실행기**에 넣어 만든다: 브리프·추적 표·전략(승인), 리서치·콘텐츠 기획(완료), 미디어 플랜(승인 대기). 더미 CSV `samples/imports/meta.csv`를 쓴다.
- **샘플의 승인은 사람의 승인과 구분된다**(검증 1라운드 뒤, 지휘자 지시). 샘플을 만드는 줄은 전부 `actor=system, origin=sample`이고, 카드의 `decided_by`와 버전의 `approved_by`에 결정한 주체가 남는다. 화면은 `system`을 "샘플(설치가 넣음)"으로 보인다. "결정은 사람만 한다"의 예외는 이것 하나이고 만드는 동안에만 열린다: 다 만든 샘플(`sample.seeded` 줄 뒤)과 다른 모든 프로젝트에서는 그 조합도 거부되고, 화면·CLI·에이전트 도구는 `origin=sample`을 넣지 못한다(`test_sample_project.py`).
  화면에 "사람 확인"으로 세는 것은 증거 등급 L3뿐인데, 그것은 사람만 올리고 샘플에는 없다(승인 수를 세는 지표는 화면에 없다).
- **끊긴 설치는 덜 만든 샘플을 남기지 않는다.** 샘플은 설치 절차만 쓰는 `~/.haven/seed/`에서 만들고 다 만든 한 벌만 이름 바꾸기 한 번으로 `workspaces/sample`에 옮긴다. 도중에 끊기면 다음 설치가 그 자리를 비우고 처음부터 다시 만든다. 사람의 프로젝트(같은 이름 `sample` 포함)와 사람이 손댄 샘플은 건드리지 않는다. 단계 경계마다 끊는 테스트와, 실제 프로세스를 `project.json`을 쓴 직후 강제 종료하는 테스트가 있다.

**앞에서 넘어온 일**

| 일 | 처리 |
|---|---|
| `research.run` 근거 해시(읽은 시점) | 고침(1b5777e). `load` 단계가 브리프를 읽은 때의 해시를 근거로 쓴다. 조사 중 목표가 바뀌면 저장하지 않는다. 플레이북 1.1.0 |
| `evidence/claims.py`의 float 비율 | 고침(97293ca). `Fraction` + 계산기의 반올림 규칙 |
| m1-runner 사소 4 (겹친 제출) | 고침(554931a). 제출의 단계·시도를 쓰기 잠금 안에서 다시 확인한다 |
| m1-runner 사소 10 (카드 생성과 연결 사이) | 고침(554931a). 작업자는 연결을 잠깐 기다리고, Haven이 만든 카드는 연결 전에도 작업자가 닫지 못한다 |
| m1-runner 사소 11 (끊김 판정) | 반만 고침(554931a). 한 프로젝트의 깨진 로그가 다른 프로젝트의 판정을 막지 않는다. **안 고친 것**: 카드 없는 실행이 10분 넘게 움직이지 않으면 끊긴 것으로 보는 규칙은 그대로다. 10분 넘는 코드 단계가 지금 없고, 고치려면 실행기에 생존 신호를 새로 넣어야 한다(부록 C.4에 한계로 적음) |
| m1-runner 사소 12 (없는 경로를 시키는 프롬프트) | 고침(554931a). 빠진 값은 빼고 제출해 검사가 입력 요청으로 멈추게 한다 |
| `runner/agent_tools.py`의 쓰지 않는 import | 지움(554931a) |
| 리서치 사실 글 앞의 페이지 제목 | 화면 표시만 다듬음(9d26fd6). 저장된 글과 인용구 대조 규칙은 그대로다 |
| `GET /agents`의 `guard_pending` (7149f40) | 확인. 테스트 `test_agents.py`, 그리고 실제 게이트웨이의 응답에 에이전트 4개 모두 `disabled=false`, `guard_pending=false`가 따로 실려 온다 |
| `GET /evidence/{id}`의 `calc` (60419ad) | 확인. 테스트 `test_rest_m2.py`·`test_lift_playbooks.py`, 그리고 실제 게이트웨이에서 계산 증거 하나를 읽으니 `calc`(`calculator_id=lift.two_group`, 버전, 파라미터, 입력 증거, 결과)가 함께 왔다 |
| 모델 연결의 오류 글 (검증 1라운드 보통 1) | 고침. 공급자가 되돌려 보낸 키는 자르기 전에 가리고, 읽기 한도에 걸려 잘린 키의 앞부분도 가린다(`test_cli.py`) |
| `scripts/remove-temp.sh`의 `rm` (검증 1라운드 사소 1) | 고침. `rm -rf "${target:?}"` |
| M3·M4 화면을 데스크탑 앱 안에서 | **일부만.** `e2e-desktop.sh`가 묶인 앱 안에서 샘플 프로젝트의 전략·미디어 플랜·콘텐츠 기획·(빈) 소재 허브를 열고 찍는다. `captures/m5/desktop-m3-*.png`, `desktop-m4-*.png`. 앱 안에서 열어 보지 않은 것: 증분 화면, 소재 목록·부분 승인·버전 비교·브랜드 키트. 샘플에 소재가 없고, 소재를 만들려면 모델이 붙은 작업자가 필요해서다. 그래서 **이미지·파일이 앱의 요청 다리(IPC)를 지나는 길은 앱에서 미검증**이다(같은 화면 묶음을 Hermes 대시보드에서는 `e2e-ui.sh`가 전부 본다) |

**부록(계약 문서)을 고친 곳** — 코드와 같은 커밋에서 먼저 고쳤다.
A(모델 연결 명령, 샘플 프로젝트와 만드는 자리 `~/.haven/seed/`, 배포 묶음과 `~/.haven/plugin`, 셸 선택 파일, 자동 시작, 제거와 그 뒤에 Hermes가 남기는 기록), B·C.3·F·J(설치 절차의 줄 `origin=sample`, 결정 예외, `decided_by`·`approved_by`, `sample.seeded`. 화면 용어는 design.md §7), C.1·C.4·F(실행기 고침), C.5·D(리서치 근거), F(작업자에게 `skill_view`는 막혀 있고 스킬은 목록의 설명으로 고른다), L(비율).

## 5. 호환성

- **고정 커밋** v1.0.2(`750c82d8c6ea`): `scripts/compat-hermes.sh pinned` → e2e-install·e2e-setup·e2e-kanban·e2e-agents 4개 전부 통과. 새 격리 HOME에 그 커밋을 깔아 처음부터 돌렸다.
- **최신 Hermes**: `scripts/compat-hermes.sh latest` → 같은 4개 전부 통과. 2026-12-13에 두 번 돌렸다: `main@851cb2d820cf`(v1.0.3 뒤 158커밋. 새 격리 HOME에 깔아서), 그리고 그 뒤 올라온 `main@c2269ee7d069`(태그 `rc.1-v1.0.4` 뒤 10커밋. 같은 HOME에 그 커밋을 덮어 깔아서, 이 보고서의 제품 코드로). `launchctl` 목록은 그대로다.
  이것은 쓰는 경로와 훅만 본 것이다. 화면과 플레이북 전체(`e2e-ui.sh` 등)는 최신 Hermes에서 돌리지 않았다.
- 야간 예약은 등록하지 않았다. 돌리려면 `scripts/compat-hermes.sh latest`를 운영자의 스케줄러에 넣는다. 스크립트는 그 커밋의 설치기가 우리가 주는 옵션(특히 로그인 서비스를 등록하지 않는 옵션)을 아직 받는지 먼저 보고, 없으면 설치하지 않는다.

## 6. 미검증 — 사람이 해야 하는 것

| 무엇 | 왜 못 했나 | 하는 법 |
|---|---|---|
| 서명·공증, Gatekeeper 경고 없는 실행 (AC1) | 인증서 없음 | [m0-findings.md](m0-findings.md) §7의 자리에 인증서 값을 넣고 `npm run dmg` → `spctl -a -vv`, `xcrun stapler validate` |
| 실제 새 macOS 계정에서의 설치 (AC1) | 계정을 만들지 않기로 함 | 아래 §8의 순서를 새 계정에서 |
| 실제 모델의 답변 20개 사람 판정 (AC9) | 실키 없음 | 모델 연결 뒤 실질 질문 20개 → AC9의 세 항목(결론 먼저·요약·사실/추론 구분)으로 판정 |
| 실제 모델로 품질 고정 5회 (AC10) | 실키 없음 | `python evals/run.py --base-url … --model … --api-key-env …` |
| 실제 Aside·ego 브라우저 연결·시험 (AC11) | 운영자의 브라우저에 닿지 않기로 함 | 에이전트·연동 탭에서 연결 → 시험 → 리서치 한 번 |
| 실제 매체 CSV 가져오기 (AC6·8) | 더미 CSV만 있음 | 매체에서 내려받은 파일로 "CSV 가져오기" → 프리셋 열 이름 확인 뒤 `verified` 올리기 |
| 실제 공급자로 "AI 모델 연결"의 시험 호출 | 실키 없음 | §8의 2번. 막히면 그 줄의 우회 명령 |
| 데스크탑 앱 안의 소재·증분 화면, 앱 메뉴 | 모델이 붙은 작업자·사람 손이 필요 | §8의 4번 뒤 소재를 가져와 앱에서 열어 보기, 메뉴 Haven의 세 항목 눌러 보기 |

## 7. 알려진 한계와 남은 위험

- **모델 연결은 OpenAI 호환 끝점 하나**(주소·모델·키)다. Hermes의 다른 로그인 방식(OAuth 등)은 Path A에서 쓸 수 없다. 기준 모델 등급 안내("품질 미보증")는 없다(PRD §0.2-5 결정 대기). 키는 런타임의 `config.yaml` 다섯 곳과 Hermes가 그 파일을 스스로 떠 두는 사본(`backups/config/`)에 평문으로 있고(전부 권한 600), 제거 스크립트를 돌려도 `~/.haven`을 지울 때까지 남는다. **올릴 조건**: 서명된 빌드가 생기면 키를 키체인(Electron `safeStorage`)으로 옮긴다. 키가 그 밖(로그·대화 기록·앱의 결과 파일)에 남지 않는 것은 Path A 검증이 격리 HOME 전체를 찾아서 본다(처음 넣은 검사가 Hermes의 사본을 찾아냈다).
- **샘플 프로젝트의 승인은 사람의 확인이 아니다.** 로그·카드·버전에 설치 절차의 것으로 남고 화면은 "샘플(설치가 넣음)"으로 보인다(§4). 사용자가 샘플의 미디어 플랜을 직접 승인하면 그 승인은 사람의 것으로 남는다.
- **샘플 자료가 검사를 통과하지 못하면** 설치는 끝나고 샘플만 없다(사유를 한 줄로 알린다). 다음 `hermes haven setup`이 다시 만든다. 앱은 플러그인이 바뀔 때만 설정을 다시 돌리므로 그때까지 샘플 없이 열린다.
- **제거 뒤 Hermes에 남는 것**(Path B): Hermes가 스스로 적은 `gateway.multiplex_profiles: true` 한 줄, 프로필 삭제 표식, 잠금 파일(§3 AC1 (c)). Haven은 지우지 않는다.
- **앱의 검증 모드**(`HAVEN_DESKTOP_E2E_OUT`)가 묶인 앱에 남아 있다. 서명 빌드 전에 걷는다(m0-findings §8).
- **앱 갱신**: 자동 업데이트는 없다. 새 앱을 열면 플러그인 해시가 달라 준비 스크립트를 다시 돌리는 길은 단위 테스트로만 봤다(실제 두 버전으로는 안 봄).
- **전역 인박스**: 깨진 로그가 있는 프로젝트 하나가 전역 인박스 조회를 실패시키는 것은 그대로다(프로젝트를 정한 조회와 끊김 판정은 고쳤다).
- **제거 뒤 남는 것**: `~/.haven`(워크스페이스·설정·런타임 3GB대)은 사용자가 지운다. Hermes 설치기가 홈 밖에 쓰는 경로는 PRD §2.2의 한계 그대로다.
- **macOS 전용**: 셸, 자동 시작, 검증 스크립트의 바깥 샌드박스는 macOS에서만 봤다.
- Hermes 대시보드의 Haven 탭과 데스크탑 앱은 같은 UI 번들이다. 화면 전체 검증(`e2e-ui.sh`)은 대시보드에서, 데스크탑 앱에서는 홈과 M3·M4의 네 화면을 연 것까지다.

## 8. 운영자가 직접 해 볼 순서

서명이 없으므로 **이 기기에서 만든 앱**으로 해 본다(내려받은 DMG가 아니면 Gatekeeper 격리 표시가 붙지 않는다).

**새 macOS 사용자 계정에서 해 보기를 권한다.** 지금 쓰는 계정에 이미 Hermes가 있다면, 거기서 "준비하기"를 누르면 Hermes가 하나 더(`~/.haven/runtime`, 약 3GB) 깔리고,
Hermes 설치기가 `~/.zshrc`·`~/.zprofile`에 PATH 줄을 더하며 계정에 하나뿐인 게이트웨이 기록을 두 Hermes가 나눠 쓴다(PRD §2.2의 알려진 한계). 아래 5번의 제거는 그 둘을 되돌리지 않는다.
새 계정에서 하면 그 걱정이 없고 §6의 "실제 새 macOS 계정" 항목도 함께 닫힌다(DMG는 공유 폴더로 옮긴다).

1. **설치**: `cd desktop && npm ci && npm run dmg` → `desktop/dist/Haven-0.1.0-arm64.dmg`를 열어 Haven을 응용 프로그램으로 옮기고 실행한다.
   "준비하기"를 누르면 몇 분 동안 Hermes를 깐다(이미 Hermes를 쓰고 있으면 "기존 Hermes에 연결"이 함께 보인다. 그 길은 먼저 `hermes plugins install`과 `hermes haven setup`이 필요하다).
2. **키 입력**: "AI 모델 연결"에 OpenAI 호환 주소(예: `https://openrouter.ai/api/v1`), 모델 이름, 키를 넣는다. 시험 호출이 통하면 저장하고 다시 시작한다. "나중에"로 넘기면 메뉴 Haven → "AI 모델 연결…"에서 다시 한다.
   시험 호출이 거부되면 화면에 공급자의 답이 함께 나온다. 키가 맞는데도 막히면 확인 없이 쓰는 길이 있다(터미널):
   `HAVEN_ALLOW_REAL_HOME=1 HAVEN_MODEL_NO_CHECK=1 HAVEN_MODEL_BASE_URL=… HAVEN_MODEL_NAME=… HAVEN_MODEL_API_KEY=… bash /Applications/Haven.app/Contents/Resources/haven/scripts/hermes-model.sh` 뒤에, 같은 자리의 `hermes-stop.sh`(앞에 `HAVEN_ALLOW_REAL_HOME=1`)로 게이트웨이를 내리고 앱을 다시 연다.
3. **샘플 프로젝트**: 첫 화면의 `샘플 · 담소 티 봄 정기배송`. 내 차례의 미디어 플랜 카드를 "열기"로 보고(가정치 경고, 수 → 계산기) 승인하거나 수정 요청한다. 완료·안 읽음의 리서치와 콘텐츠 기획을 열어 본다.
4. **한 줄기 돌려 보기**: "새 프로젝트" → "브리프 시작"(목표·기간·예산·제약 한 줄) → 승인 → "추적 표 만들기" → "전략 만들기" → "미디어 플랜 만들기" → "콘텐츠 기획".
   "리서치 시작"은 먼저 에이전트·연동 탭에서 브라우저를 연결하고 리서처에게 권한을 줘야 한다. 실제 모델의 답은 §6의 표대로 본다.
5. **제거**: `HAVEN_ALLOW_REAL_HOME=1 bash /Applications/Haven.app/Contents/Resources/haven/scripts/haven-uninstall.sh` 뒤에 앱과 `~/.haven`을 지운다. 넣은 키는 `~/.haven`을 지워야 없어진다.
