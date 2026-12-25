# M0 PoC 결과

> [implementation-plan.md](implementation-plan.md) §7 "PoC로 확인할 것" 19항목의 결과, 기술 선택 3건, 이전 빌드 재사용 판정을 적는다.
> 실행 근거는 모두 격리 HOME(`/private/tmp/hv-xxxxxx`)의 Hermes v1.0.2에서 2026-12-11에 얻었다. 모델은 고정 응답을 주는 가짜 공급자(`scripts/fake-llm.py`)다.
> 결과 표기: **확인됨**(실행으로 봄) · **코드 확인**(Hermes 소스만 읽음) · **안 됨** · **미검증**(사유를 적음).

## 1. 결론

- **Haven은 Hermes를 고치지 않고 플러그인으로 올라간다.** 설치·기동·연결·플러그인 API·프로필 구성·되돌리기·칸반 실행 결합이 실제 Hermes에서 돌았다.
- **고정 버전은 v1.0.2(`750c82d8`)다.** 플랜의 후보 `dd6cb127`은 릴리스되지 않은 main 커밋이다.
- **실행 결합은 기본안(칸반 작업자가 `haven_next`·`haven_submit`으로 실행기를 싣고 감)으로 확정한다.** 대안(Haven이 구조화 LLM 호출을 직접 실행)은 쓰지 않았고 검증하지도 않았다. 조건 세 가지가 붙는다(§3).
- **기술 선택**: 셸은 Electron, UI 스타일은 순수 CSS 변수 + `hv-` 접두, 통계는 표준 라이브러리만(§4).
- **실키가 필요한 것은 하나다**: 실제 모델이 `haven_next` → `haven_submit` 순서를 따르는지. 가짜 모델은 배관만 증명한다.

## 2. 다시 돌리는 방법

| 명령 | 보는 것 | 시간 |
|---|---|---|
| `bash scripts/check.sh` | 단위 테스트(pytest 105, node 17), 스크립트 문법. Hermes 설치 없음 | 수 초 |
| `HOME=$(scripts/new-home.sh) scripts/e2e-install.sh` | 설치 → 플러그인 → setup → 잠금 → 기동 → 플러그인 API (완료선 c1) | 첫 실행 약 8분, 3.2GB |
| `HOME=<같은 HOME> scripts/e2e-setup.sh` | setup·uninstall과 설정 파일 바이트 비교, 다른 Hermes 홈에서의 uninstall 거부 (완료선 c3) | 약 2분 |
| `HOME=<같은 HOME> scripts/e2e-kanban.sh` | 실행 결합: 게이트 2개 플레이북을 끝까지 | 약 2분 |
| `HOME=<같은 HOME> scripts/e2e-desktop.sh` | Electron 셸: 설치·기동·연결·페이지, 서명 없는 묶음. 앱은 바깥 샌드박스 안에서 뜬다(§5.2) | 약 3분 |

리뷰 1차 수정(커밋 `01b79a3`까지)을 넣은 코드로 `check.sh`와 네 스크립트가 모두 통과했다(설치된 HOME을 다시 씀). 새 HOME에서 설치부터 돈 것은 `e2e-install`(스크립트가 설치, 커밋 `f8544b2`)과 `e2e-desktop`(앱이 설치, 커밋 `1ec7cf5`)이고, 그 뒤로 새 HOME 설치는 다시 돌리지 않았다. 그 뒤 설치 경로에서 바뀐 것은 두 가지다.
- **끊긴 설치의 재실행**: `hermes-install.sh`는 설치기가 마지막 단계에서 남기는 완료 표시(`hermes-agent/.hermes-bootstrap-complete`의 `pinnedCommit`)가 있어야 "이미 설치됨"으로 넘긴다. 끝난 설치에서 그 표시를 지우고 다시 돌려 9단계가 끝까지 가는 것을 봤다(232초). 설치가 실제로 중간에 끊긴 상태에서의 재실행은 돌려 보지 않았다.
- **끊긴 준비의 재실행**: 앱은 설치 기록과 루트 `.managed`가 둘 다 있어야 준비가 끝난 것으로 본다. 표식은 `haven-bootstrap.sh`의 마지막 단계(점검 뒤)가 쓴다. 설치 기록만 있고 표식이 없는 HOME에서 앱이 준비 스크립트를 다시 돌려 `installed`로 뜨는 것을 봤다.

```text
== 플러그인 API 호출 (제어 소켓 → 1회용 티켓 → GET /api/plugins/haven-marketing/health)
{"status":200,"body":{"ok":true,"plugin":"haven-marketing","version":"0.1.0","hermes":{"version":"1.0.2",
 "commit":"750c82d8c6ea29fe0d431cd71d4baef86692eb64","minimum":"1.0.2"},"haven_home":"/private/tmp/hv-h3mI90/.haven","problems":[]}}
== 티켓 없는 요청은 거부된다
HTTP 401
```

## 3. 실행 결합 확정 (PRD §3.2)

`scripts/e2e-kanban.sh`의 기록(플레이북 `poc.two_gates`: judge → gate → judge → gate):

```text
끝. 마지막 도구 결과: {"run_id": "run_50bb932400c4", "status": "queued", "kanban_task_id": "t_01362aae", "assignee": "haven-producer"}
[run 14] blocked {'reason': "Haven 실행 …: 'confirm' 단계가 사람의 확인을 기다린다", 'kind': 'needs_input', 'recurrences': 1}
{"run_id": "run_50bb932400c4", "status": "running", "released": true, …}          ← hermes haven poc-approve
[run 15] block_loop_detected {'reason': "… 'confirm_again' …", 'kind': 'needs_input', 'recurrences': 2, 'limit': 2}   ← 카드가 triage 로
카드 done · 실행 succeeded
작업자 실행 3번, 세션 3개(매번 새 세션), 프로토콜 위반 없음
CMO 도구: haven_start 만 · 작업자 도구: haven_next, haven_submit · 터미널·파일·코드 실행 도구 없음 · 재촉 없음
```

확인된 동작과 그에 따른 조건:

1. **작업자는 게이트웨이와 다른 프로세스에서 돈다.** 도구 핸들러의 pid가 게이트웨이와 다르고, 환경 변수 `HERMES_HOME`이 프로필 홈이며 `HERMES_KANBAN_TASK`에 카드 ID가 들어온다. Haven 데이터 경로(`~/.haven`)는 `HOME`에서 구한다.
2. **카드가 풀릴 때마다 새 세션이다.** 이전 대화는 이어지지 않는다. 그래서 `haven_next`는 Haven이 쥔 실행 상태에서 현재 단계를 매번 다시 준다(`runner/poc.py`).
3. **Hermes가 플러그인 도구를 모델의 도구 목록에서 뺀다(지연 로딩).** 기본값(`tools.tool_search.enabled: auto`)에서는 작업자가 `haven_next`를 보지 못해 3번 실패한 뒤 카드가 사유 없는 `blocked`가 됐다. Haven 프로필에 `"off"`를 써서 해결했다(`cli/provision.py`). 값에 따옴표가 없으면 YAML 1.1에서 불리언이 된다.
4. **같은 카드가 같은 사유로 두 번째 막히면 `triage`로 간다**(`hermes_cli/kanban_db.py:116` `BLOCK_RECURRENCE_LIMIT = 2`, 완료해야 초기화). 게이트가 둘 이상인 플레이북은 반드시 겪는다. 승인 때 Haven이 `triage → todo → ready`로 올린다(`hermes_host.KanbanBoard.release_card`). 디스패처는 `triage` 카드를 건드리지 않는다(코드 확인: `kanban_db_dispatch.py`에 triage 처리 없음).
5. **Haven이 카드를 대신 막으면 Hermes가 작업자를 재촉한다.** Hermes는 "모델이 종료 도구를 직접 불렀는가"를 대화 기록에서 본다(`agent/kanban_stop.py:22-37`). 재촉 2번이 모델 호출 2번을 낭비해서, 그 작업자 프로세스에 한해 `HERMES_KANBAN_STOP_NUDGE=0`으로 끈다. 끄는 것은 Hermes가 카드 변경을 받아들인 뒤뿐이다. 거부하면 Haven 도구가 오류를 돌려주고 재촉은 켜 둔다(단위 테스트 `test_kanban_board.py`, `test_runner_poc.py`. 실제 Hermes가 거부하는 경우는 실행으로 만들지 못했다).

**남는 위험 (m1-runner가 닫을 것)** — M1에서 닫은 것: 아래 첫 항목의 도구들은 차단 훅이 막는다(부록 F "도구 정책". M2부터는 이름 목록이 아니라 기본 거부다: 허용 목록 밖의 도구는 전부 막힌다). 지금의 `scripts/e2e-kanban.sh`는 실제 플레이북(`brief.create`, `tracking.build`)으로 이 절을 다시 돌린다. 아래 기록은 M0 때의 것이다.
- 작업자에게 보인 도구 전체: `browser_vault, clarify, cronjob_manage, delegate_task, haven_next, haven_submit, kanban_attach, kanban_attach_url, kanban_attachments, kanban_block, kanban_comment, kanban_complete, kanban_create, kanban_heartbeat, kanban_link, kanban_request_changes, kanban_request_review, kanban_schedule, kanban_show, manage_connections, memory, session_search, skill_manage, skill_view, skills_list, text_to_speech, todo_list, vision_analyze, web_extract, web_search`. 모델이 `kanban_complete`를 직접 부르면 Haven 실행을 건너뛰고 카드가 끝난다. `delegate_task`, `cronjob_manage`, `skill_manage`, `memory`도 Haven 쓰기 경로 밖이다. 금지 도구셋 3개만으로는 "쓰기 경로 = Haven 도구만"이 닫히지 않는다.
- Hermes 내부에 기대는 곳(고정 버전에 묶임, 올릴 때마다 재확인): `hermes_cli.kanban_db`의 `create_task · get_task · unblock_task · specify_triage_task · promote_task`, `hermes_cli.kanban_db_connect.connect_closing`, `hermes_cli.web_server_chat._ws_auth_ok · _ws_request_is_allowed`(플러그인 WS 인증의 공개 함수가 없음), `hermes_cli.profiles.get_active_profile_name`, `hermes_cli.version_info.get_version_info`, `hermes_constants.get_default_hermes_root`, `hermes_cli.default_soul.DEFAULT_SOUL_MD`(새 프로필의 기본 `SOUL.md`), `hermes_cli.main`(프로필 만들기·지우기를 명령으로 부름), `tools.toolsets.resolve_toolset`, `tools.registry.no_cache_check_fn`, 칸반 도구의 결과 모양(`{"ok": true}` / `{"error": …}`), 환경 변수 `HERMES_HOME · HERMES_KANBAN_TASK · HERMES_KANBAN_STOP_NUDGE`, 설치기의 완료 표시 파일(`scripts/hermes-install.sh`가 읽는다). 전부 `plugin/haven_marketing/hermes_host.py` 한 파일에 모았다.
- 실제 모델의 순응은 미검증이다(실키 필요).

## 4. 기술 선택 3건

| 선택 | 확정 | 근거 |
|---|---|---|
| 데스크탑 셸 | **Electron** (45.7.0) | 연결 절차가 Node 표준 모듈만으로 끝난다(`desktop/src/gateway-attach.js`, 유닉스 소켓 + `node:http`). 게이트웨이는 `Origin` 헤더가 붙은 요청을 거부해서 웹뷰의 `fetch`로는 못 부르고 메인 프로세스가 불러야 하는데, Electron은 그 자리가 Node라 Hermes 데스크톱(`apps/desktop/electron/local-gateway.ts`)과 같은 코드를 쓴다. Tauri 2는 같은 것을 Rust로 다시 써야 한다. 서명·공증은 electron-builder에 자리가 있다(§7). 용량은 묶음 259MB로 Tauri보다 크지만 Hermes 설치가 3.2GB라 결정 요인이 아니다 |
| UI 스타일 | **순수 CSS 변수 + `hv-` 접두** | Haven 페이지는 Hermes 화면 안에도 들어간다. 클래스와 변수에 전부 `hv-`를 붙여 범위를 한정했다(`plugin/dashboard/dist/haven.css`). 빌드 도구가 필요 없다 |
| 통계 구현 | **표준 라이브러리만** | numpy는 Hermes 잠금 파일에는 있지만 기본 설치 환경에는 없다(`import numpy` 실패. scipy·pandas·PyYAML도 없음. ruamel.yaml·jsonschema·pillow·pydantic·httpx·websockets는 있음). numpy를 쓰면 플러그인 설치 때 의존성 동의(`--yes-deps`)가 필요해진다 |

## 5. 체크리스트 결과

| # | 항목 | 결과 |
|---|---|---|
| 1 | 고정 커밋, `.managed`가 update를 막는가 | 확인됨. 문장 변경 있음 |
| 2 | `HERMES_HOME` 이동 후 공유 경로와 충돌 | 확인됨(격리 계정 안에서). 실제 사용자 Hermes와의 충돌은 미검증 |
| 3 | Attach로 플러그인 API 호출 | 확인됨. 대시보드 세션 토큰 경로는 미검증 |
| 4 | `haven` 명령 등록, `hermes plugins install` | 확인됨 |
| 5 | 데스크톱 슬롯·대시보드 페이지에 UI 올리기 | 일부 확인. Hermes 화면 안의 렌더링은 미검증 |
| 6 | 실행 결합, 세션 저장과 `project_id`·`profile_name`, 게이트 | 확인됨(가짜 모델). `project_id`는 안 붙음. 실제 모델은 미검증 |
| 7 | 담당자 없는 카드, 사용자 정의 컬럼 | 확인됨 |
| 8 | 호출 에이전트 식별 | 확인됨(CLI 채팅, 칸반 작업자). 게이트웨이가 처리하는 채팅 턴은 미검증 |
| 9 | 도구 제한과 차단 훅이 작업자에 적용되는가 | 확인됨 |
| 10 | 칸반 매핑(부록 C.1) 충돌, API·이벤트 경로 | 충돌 2건 발견, 부록 수정 |
| 11 | `plugins.isolation: host` | 확인됨: 명령과 WS가 안 된다 |
| 12 | `skills.external_dirs` 목록 노출 | 확인됨 |
| 13 | 답변 형식 변경 반영 시점 | 확인됨: 새 세션부터 |
| 14 | 예약 실행이 실행기를 인자만으로 부르는가 | 확인됨: 스크립트 작업. 실제 주기 발화는 미검증 |
| 15 | Aside·ego 브라우저 | 미검증 |
| 16 | 내장 Chromium이 Path A 설치에 포함되는가 | 확인됨: 기본 포함, Haven 설치는 건너뜀 |
| 17 | 앱 종료 후 게이트웨이 유지 | 확인됨. 재부팅 뒤는 미검증 |
| 18 | 이전 빌드 재사용 판정 | §6 |
| 19 | 서명·공증·Gatekeeper, 자동 업데이트 | 미검증(인증서 없음). 서명 없는 묶음은 만들어 실행함. §7 |

**저장소에 재현이 있는 것과 없는 것.** `scripts/e2e-*.sh`가 다시 돌리는 것은 1, 3, 4(등록·setup·doctor·uninstall), 6, 8(CLI 채팅의 CMO와 칸반 작업자), 9의 도구 제한, 17이다. 다음은 격리 HOME에서 손으로 한 번 돌려 본 결과이고 저장소에 다시 돌릴 스크립트가 없다: 2의 홈 두 개 동시 기동, 4의 `hermes plugins install`, 5의 데스크톱 쪽 파일 배치, 7, 9의 차단 훅(설정에서 `terminal`을 다시 켠 경우. M1부터 `scripts/e2e-kanban.sh`가 가짜 모델에 금지 도구를 부르게 해(`HAVEN_CALL`) 훅의 거부를 확인한다. 설정을 다시 켠 경우는 여전히 단위 테스트뿐이다), 11 ~ 14, 16. 훅의 판정 자체는 단위 테스트(`test_tool_guard.py`)가 있다. M1의 계약 테스트가 이 항목들을 스크립트로 옮긴다.

### 5.1 고정 커밋과 `.managed`

- **선정**: GitHub 최신 릴리스는 v1.0.2(`750c82d8c6ea29fe0d431cd71d4baef86692eb64`, 2026-12-11 게시)이고 공식 설치기의 기본 채널(stable)이 이것을 깐다. `dd6cb127`은 main의 커밋으로 v1.0.2보다 245커밋 앞서 있고 릴리스가 아니다. Haven이 쓰는 표면(플러그인 CLI·도구·훅 등록, 대시보드 API, 제어 소켓, 칸반)이 v1.0.2에 모두 있어 릴리스를 골랐다. 값은 `scripts/hermes-pin.env` 한 곳에 있다.
- **확인됨**: `hermes --version` → `Hermes Agent v1.0.2 (2026.9.24) · stable · local 750c82d8c6ea`. 표식(`$HERMES_HOME/.managed`, 내용 `haven`)이 있으면 `hermes update` → `Cannot update Hermes Agent: this Hermes installation is managed by haven.` (종료 코드는 0이다. 메시지로 판정해야 한다.)
- **표식은 프로세스의 `HERMES_HOME`에서 찾는다.** 루트에만 두면 `hermes -p haven-cmo update --check`가 `✓ Up to date with the latest release`로 통과한다. 프로필 폴더에도 두면 막힌다. 그래서 `scripts/hermes-lock.sh`와 `hermes haven setup`이 루트와 프로필마다 쓴다.
- **표식은 Hermes의 설정 쓰기를 전부 막는다.** `hermes config set` → `Cannot set configuration values…`, `PUT /api/env` → 400 `Cannot set OPENROUTER_API_KEY: this Hermes installation is managed by haven.`, `PUT /api/config` → 409, `hermes plugins enable`도 막힌다. `hermes gateway install`도 막는다(코드 확인: `hermes_cli/gateway.py:5040`). 막지 않는 것: `hermes profile create`, `hermes pm install chromium`, Haven이 설정 파일에 직접 쓰는 것, Attach.
- **잠긴 상태에서도 `hermes haven uninstall`은 끝까지 된다**(확인됨, `scripts/e2e-setup.sh`): 프로필 4개를 지우고 설정 파일을 설치 전 바이트로 되돌린다. 루트의 `.managed`는 남는다. 그 표식은 `hermes haven setup`이 아니라 준비 스크립트(`hermes-lock.sh`)가 쓴 것이고, 다음 준비 실행이 먼저 지운다.
- **구독 경로 실측**. 새로 잠근 설치에서 제어 소켓의 `native-http` 티켓만으로 `GET /api/providers/oauth`와 실제 ChatGPT 기기 코드 시작이 모두 200이었다. 대기 중 취소는 200, 이후 같은 세션 조회는 404였다. 루트 티켓으로 다른 프로필을 조회하면 403이며 해당 프로필 티켓으로 조회하면 200이다. 별도 세션 토큰은 필요 없었다. 고정판 소스에서 `save_config`는 잠금 시 저장 전에 반환한다.
- **실제 ChatGPT 승인 확인**. 새 격리 설치에서 첫 코드는 900초 후 만료됐다. 새 코드로 승인한 뒤 루트 `auth.json`(권한 600), 네 프로필의 로그인 상속, 선택한 모델의 시험 응답과 재시작한 게이트웨이의 채팅 답변을 확인했다. 연결을 끊고 로그인 해제를 확인한 뒤 시험 홈을 지웠다.
- **자동 검증**. `scripts/e2e-signin.sh`는 `MINIMAX_PORTAL_BASE_URL`과 `NOUS_PORTAL_BASE_URL`에 로컬 인증 서버를 연결한다. 고정판 Hermes에서 기기 코드 취소·만료·오류·승인, 재기동 뒤 모델과 로그인 상속, 승인 저장 직후 취소, 끊기·키 전환·제거를 검사한다. 거부는 Node 대역에서 확인했다. Anthropic 호환 주소의 도구 호출은 미검증(실키 필요). 저장과 제거 계약은 [부록 A](haven-mvp-prd-contracts.md)에 있다.
- **인증 오류 기록**. 수정 전에는 가짜 공급자가 오류에 되돌린 코드·이메일·토큰이 런타임의 `logs/agent.log`, `logs/errors.log`, `logs/haven-gateway.out`에 기록됐다. 제거는 런타임의 기존 로그를 보존하므로 과거 기록도 남았다. 잠긴 전용 설치에서는 플러그인이 Hermes의 OAuth 로그와 예외를 기록 전에 고정 문구로 바꾸고, 기동 스크립트가 게이트웨이 출력을 별도로 저장하지 않는다.
- **설정 사본 정리 순서**. 고정판 Hermes는 잠긴 설치에서도 설정을 읽을 때 `backups/config/config.yaml.good.*` 사본을 만들 수 있다. 사본을 먼저 정리하면 원본 교체 직전에 만든 사본에 이전 값이 남는다. Haven은 루트와 프로필의 원본을 모두 교체한 뒤 사본을 정리한다. `plugin/tests/test_model.py`는 교체 직전에 사본을 만들어 전환·교체·끊기·제거 뒤 남은 값을 확인한다.
- **Nous 공유 인증**. 고정판의 대시보드 DELETE는 200을 반환하고 로그인 상태가 꺼진 뒤에도 공유 파일을 남겼다. Hermes CLI의 로그아웃 정리 함수까지 호출하면 파일이 사라졌다.

### 5.2 `HERMES_HOME` 밖에 쓰이는 경로

새 HOME에 설치한 뒤 `HERMES_HOME`(`~/.haven/runtime`, 3.2GB) 밖에 생긴 것:

| 경로 | 무엇 | 기존 Hermes와 겹치는가 |
|---|---|---|
| `~/.zshrc`, `~/.zprofile` | `~/.local/bin`을 PATH에 넣는 줄 | 같은 줄이라 해가 없다. 설치기가 묻지 않고 쓴다 |
| `~/.local/share/uv`(73MB), `~/.cache/uv` | uv가 받은 Python | 공유해도 된다 |
| `~/.local/state/hermes/gateway-locks/host-gateway.json`, `.lock` | 계정에 하나뿐인 "호스트 게이트웨이" 기록. 먼저 뜬 홈이 적힌다 | **겹친다.** 두 홈의 게이트웨이를 같이 띄워도 둘 다 `ready`였지만(포트 50354 / 50639) 기록은 먼저 뜬 쪽만 가리킨다 |
| `~/.local/bin/hermes` | 런처 | 안 생긴다. 설치기의 `config` 단계 뒤에 `cli.expose_on_path: false`를 써 두면 된다(`scripts/hermes-install.sh`). 프로필은 `--no-alias`로 만든다 |
| launchd `com.nousresearch.hermes.runtime.<해시>` | 게이트웨이가 꺼진 상태에서 에이전트 명령(`hermes chat`)을 돌리면 Hermes가 게이트웨이를 launchd 임시 작업으로 띄운다(`hermes_cli/gateway_launchd_runtime.py`) | 실제 계정의 launchd 영역에 생긴다. `HOME`을 바꿔도 격리되지 않는다 |
| `~/Library/Preferences/<번들 ID>.plist` | Hermes가 아니라 **Haven 앱(Electron)** 이 쓴다. macOS가 앱마다 두는 환경설정 파일 | 실제 계정에 생긴다. `HOME`·`CFFIXED_USER_HOME`을 바꿔도 격리되지 않는다 |

- 설치된 Hermes를 다른 홈(`HERMES_HOME`)으로 처음 부르면 Hermes가 그 홈에 쓸 Python 의존성을 다시 준비한다(`preparing dependencies for this data root`). `e2e-setup.sh`의 "다른 홈" 단계가 이것을 거친다.
- **미검증**: 운영자의 실제 Hermes와의 충돌. 실제 `~/.hermes`를 읽지 않는 규칙이라 같은 격리 계정 안에 홈 두 개를 두고만 봤다.
- **이후 노드가 지킬 것**: 테스트에서 에이전트 명령은 `scripts/hermes-start.sh`로 게이트웨이를 띄운 뒤에만 돌린다(`scripts/e2e-lib.sh`의 `require_gateway`). 이 PoC 중 임시 실험 한 번이 이 규칙을 어겨 launchd 작업 하나가 생겼고, 격리 HOME만 가리키는 것을 확인한 뒤 지웠다.
- **사고: 이 PoC가 운영자의 실제 계정에 파일 2개를 남겼다.** `~/Library/Preferences/com.haven.desktop.plist`(묶인 앱, 149바이트)와 `~/Library/Preferences/com.github.Electron.plist`(개발 실행, 199바이트). 앞의 것은 2026-12-11에 `scripts/e2e-desktop.sh`가 묶인 앱을 띄울 때 생겼다(리뷰가 발견). 뒤의 것은 같은 날 개발 실행이 여러 번 다시 썼다. 다시 쓸 때마다 파일이 새로 만들어져서 그 전부터 있던 파일인지는 알 수 없다. 내용은 읽지 않았고 이 노드가 지우지도 않았다(실제 계정에 쓰는 일이라 지휘자에게 물었다). 두 파일은 같은 날 운영자 승인으로 지휘자가 지웠다(§8). `com.github.Electron`은 서명 없는 Electron 개발 실행이 모두 같이 쓰는 이름이다.
- **원인(확인됨, Darwin 25.5)**: 환경설정은 보통 `cfprefsd` 데몬이 대신 쓴다. 데몬 조회를 막으면 앱이 같은 실제 경로에 직접 쓴다(커널 기록: `Sandbox: Electron deny(1) file-write-unlink ~/Library/Preferences/com.github.Electron.plist`). 격리 HOME 쪽에는 `Library/Preferences`가 생기지 않았다. 문서에 없는 `__CFPREFERENCES_AVOID_DAEMON=1`도 실제 경로에 썼다.
- **막은 방법**: `scripts/e2e-desktop.sh`가 앱을 바깥 샌드박스(`sandbox-exec`) 안에서 띄운다. 규칙은 데몬 조회 거부와 실제 계정의 `~/Library`·`~/.hermes`·`~/.haven` 쓰기 거부다. 띄우기 전에 규칙이 걸리는지 시험하고, 앱을 띄울 때마다 실제 계정의 11개 경로(두 번들 ID의 `Preferences`·`Saved Application State`·`Caches`·`HTTPStorages`, `Application Support/Haven`·`haven-desktop`, `Logs/Haven`)의 존재·수정 시각·크기가 그대로인지 검사해서 바뀌면 실패한다. 검사 범위는 이 11개다. 그 밖의 실제 계정 경로는 쓰기 거부 규칙만 지킨다.
- **이 방법의 값**: 바깥 샌드박스 안에서는 Chromium이 자기 샌드박스를 걸지 못해 `--no-sandbox`로 띄운다. 검증 실행이 출시 설정과 그 점에서 다르다. `sandbox-exec`는 폐기 예정 도구다.
- **출시 앱에서는 정상 동작이다.** 사용자 계정의 `~/Library/Preferences/com.haven.desktop.plist`는 모든 macOS 앱이 만드는 파일이다. 부록 A의 "Haven이 쓰는 자리"와 제거 절차에 넣을지는 정하지 않았다(§8의 7).
- **바뀌는 문장**: PRD §2.2 Path A "알려진 한계"(반영함).

### 5.3 Attach

- **확인됨**: 제어 소켓 `$HERMES_HOME/gateway.sock`에 JSON 한 줄. `identify` → `instance_id`, `api_origin`(매번 다른 루프백 포트), `state`. `session-ticket`(`purpose: native-http`) → 30초짜리 1회용 티켓. `X-Hermes-Gateway-Ticket` 헤더로 요청하면 200, 헤더 없이 401, 같은 티켓 재사용 401. 플러그인 WS(`/api/plugins/haven-marketing/events`)도 같은 헤더로 열리고 없으면 403이다. `.managed`가 있어도 된다.
- `HERMES_HOME` 경로에 심볼릭 링크가 끼면 티켓이 안 나온다. macOS에서 `/tmp/…`가 아니라 `/private/tmp/…`를 써야 한다.
- 게이트웨이 하나가 모든 프로필을 맡는다(`gateway.multiplex_profiles` 기본 켜짐, `identify`의 `served_profiles`에 기본 프로필과 Haven 프로필 4개).
- **미검증**: 대시보드 세션 토큰 경로(Hermes 화면 안에서 페이지가 API를 부르는 경우). 채팅 소켓(`/api/ws`)은 다른 티켓(`purpose: interactive`, WS 서브프로토콜)을 쓴다. 세션 만들기까지 됐고 메시지 전송은 못 했다.
- **바뀌는 문장**: 부록 F 기준 경로의 인증 문장, "칸반과 채팅 스트림" 문장(반영함).

### 5.4 `haven` 명령과 `hermes plugins install`

- **확인됨**: `ctx.register_cli_command(name="haven", …)`로 등록한다. 플러그인이 켜진 뒤에만 명령이 생긴다. `hermes plugins install file://<저장소> --enable --yes-deps` → `✓ Installed … Location: $HERMES_HOME/plugins/haven-marketing`, 이어서 `hermes haven setup` → `doctor` 전부 ✓ → `uninstall` → `hermes plugins remove`까지 돌았다.
- **플러그인 폴더는 혼자 설 수 있어야 한다.** Hermes는 플러그인 폴더만 가져간다(`hermes plugins doctor`는 복사본으로 검사한다: `hermes_cli/plugin_dev.py:33`). 저장소 루트의 `profiles/roster.yaml`은 따라가지 않아 `roster.yaml 을 찾지 못했다`로 로드가 실패했다. 로더는 `plugin/profiles/`를 먼저 본다(`haven_marketing/roster.py`).
- 플러그인은 프로필별이다. 프로필마다 `plugins/haven-marketing` 연결과 `plugins.enabled`가 있어야 그 프로필에 도구와 훅이 생긴다.
- **바뀌는 문장**: 플랜 §2에 "배포 묶음에서는 `profiles/`·`skills/`를 플러그인 폴더 안에 넣는다"(반영함).

### 5.5 UI 올리기

- **확인됨**: `dashboard/manifest.json` + `dist/index.js`가 `/api/dashboard/plugins`에 `haven-marketing`(탭 `/haven`)으로 나온다. 정적 파일은 `/dashboard-plugins/haven-marketing/dist/<파일>`로 인증 없이 서빙된다(`.html·.js·.css` 200, `plugin_api.py` 404). Haven 앱이 이 주소의 `haven.html`을 띄워 `연결됨 · Haven 0.1.0 · Hermes 1.0.2`를 그렸다.
- **일부 확인**: 데스크톱 쪽 파일(`plugin/desktop/plugin.js`)은 Hermes의 배치 함수(`hermes_cli.desktop_plugin_halves.reconcile_desktop_halves_report`)를 직접 불렀을 때 `{"touched": […/desktop-plugins/haven-marketing], "refused": []}`로 받아들여졌다. 게이트웨이 리스너는 `/api/desktop-plugins/*`를 서빙하지 않는다(404).
- **미검증**: Hermes 대시보드와 Hermes 데스크톱 화면 안에서 Haven 페이지가 실제로 그려지는지. 운영자 화면에 앱을 띄우지 않았다. m1-ui가 첫 화면을 만들 때 확인한다.

### 5.6 세션 저장과 축

- **확인됨**: 작업자 세션은 프로필의 `state.db`에 `source=kanban`, `profile_name=haven-producer`로 저장된다. 제목은 카드 제목에 `#2`, `#3`이 붙는다. `hermes sessions list`에는 안 나온다.
- **안 됨**: `project_id`는 작업자·CLI 채팅·게이트웨이 세션 모두 비어 있었다. Hermes의 project는 프로필별 "폴더 묶음"(코드 작업 공간)이다(`hermes project create <이름> [폴더…]`). Haven 프로젝트마다 Hermes project를 프로필 4개에 만들면 붙을 수 있으나 해 보지 않았다.
- **바뀌는 문장**: 부록 B "채팅 3축". 프로젝트 축은 `ThreadLink.project_id`로 잇는다(반영함).

### 5.7 담당자 없는 카드, 사용자 정의 컬럼

- **확인됨**: 담당자 없는 `ready` 카드는 그대로 남고 `hermes kanban dispatch --dry-run --json`이 `"skipped_unassigned": ["t_4da2d9ca"]`를 준다.
- **확인됨**: `PATCH /api/plugins/kanban/tasks/<id> {"status":"haven_review"}` → 400 `unknown status: haven_review`. 보드 컬럼은 8개로 고정이다.

### 5.8 호출 에이전트 식별

- **확인됨**: `hermes_cli.profiles.get_active_profile_name()`이 CLI 채팅과 칸반 작업자 양쪽에서 맞는 프로필을 준다. 작업자 여부는 `HERMES_KANBAN_TASK`로 안다. 도구 노출도 이것으로 가른다: CMO에게는 `haven_start`만, 작업자에게는 `haven_next`·`haven_submit`만 보였다. 카드와 실행의 담당 프로필이 다르면 거부한다(`runner/agent_tools.py`, 단위 테스트).
- **미검증**: 게이트웨이가 처리하는 채팅 턴(Hermes 데스크톱의 경로)에서 같은 값이 나오는지. 그 경로로 `haven-cmo` 세션을 만드는 데까지 됐다(`profile_name=haven-cmo`). m1에서 CMO 채팅 화면을 붙일 때 가장 먼저 볼 위험이다.

### 5.9 도구 제한과 차단 훅

- **확인됨**: `agent.disabled_toolsets: [terminal, code_execution, file]`이 작업자에게 적용된다. 모델이 `terminal`을 부르면 `Tool 'terminal' does not exist in this session.`
- **확인됨**: 누가 설정에서 `terminal`을 다시 켜도 `pre_tool_call` 훅이 막는다. CLI 채팅과 칸반 작업자 양쪽에서 `{"error": "Haven 에이전트는 'terminal' 도구를 쓸 수 없다. …"}`. 훅은 Haven 프로필에서만 막고 사용자의 다른 프로필은 건드리지 않는다. `hermes haven doctor`가 꺼져 있어야 할 도구셋과 지연 로딩 설정을 점검한다.

### 5.10 칸반 매핑(부록 C.1)

- **충돌 1**: 게이트가 둘 이상이면 두 번째부터 카드가 `blocked`가 아니라 `triage`다(§3의 4). C.1은 `triage`를 "대기"로만 본다.
- **충돌 2**: 작업자가 종료 도구 없이 끝나기를 3번 하면 카드가 사유 없는 `blocked`(이벤트 `gave_up`)가 된다. C.1에 사유 없는 `blocked` 줄이 없다.
- **정리**: "내 차례" 판정의 원본을 Haven 실행 상태로 둔다. Hermes 카드 상태는 보조다(반영함).
- **API·이벤트 경로(확인됨)**: 읽기는 `GET /api/plugins/kanban/board`, `hermes kanban show <id> --json`(이벤트 목록 포함). 쓰기는 Hermes 내부 모듈 `hermes_cli.kanban_db`(카드 만들기·풀기에 공개 API가 없다). 작업자 안에서는 `ctx.dispatch_tool("kanban_block" | "kanban_complete")`.

### 5.11 ~ 5.17

- **5.11 `plugins.isolation: host`** (확인됨): `GET /health`는 200으로 전달되지만 WS는 403이고 `hermes: 'haven' is not a `hermes` command.`가 된다. Haven은 기본값(`in_process`)이 필요하다. doctor 점검에 넣을 것(m1).
- **5.12 `skills.external_dirs`** (확인됨): 등록한 폴더의 스킬이 `hermes skills list`와 `hermes -p haven-cmo skills list`에 `external · local · enabled`로 나온다. 프로필별 설정이라 setup이 프로필마다 쓴다.
- **5.13 답변 형식 반영 시점** (확인됨): 시스템 프롬프트 섹션(`ctx.register_system_prompt_section`)에 파일 값을 넣는 임시 플러그인으로 봤다. 세션 중에 값을 A → B로 바꾸면 이어 하는 세션(`--resume`)은 A 그대로, 새 세션은 B였다. 칸반 작업자는 실행마다 새 세션이라 다음 단계부터 반영된다.
- **5.14 예약 실행** (확인됨): `hermes cron create "every 1h" --script haven-poc-cron.sh --no-agent`가 LLM 없이 스크립트를 돌린다(`Mode: no-agent`, `Ran now: succeeded`, 스크립트가 쓴 줄 확인). 스크립트는 `$HERMES_HOME/scripts/` 아래에 있어야 하고 인자는 스크립트 안에 적는다. 그러니 실행기를 부르는 CLI 진입점이 필요하다(m1-runner). 게이트웨이가 꺼져 있으면 `Scheduler is not ready`다. **미검증**: 시간이 지나 저절로 발화하는 것(수동 `cron run` + `cron tick`으로만 봤다).
- **5.15 Aside·ego 브라우저** (미검증): 운영자의 앱을 읽지 않는 규칙이라 설치 감지·연결·세션 공유를 보지 않았다. M2에서 전용 시험 계정으로 확인한다.
- **5.16 내장 Chromium** (확인됨): 공식 설치기는 기본으로 깐다(`--skip-browser`일 때만 뺀다). Haven 설치는 시간을 줄이려 뺐고, 나중에 `hermes pm install chromium`으로 받는다: 191.1MiB를 받아 `$HERMES_HOME/tools/chromium-1254/`에 놓였고 `.managed`가 있어도 됐다. **미검증**: 그 Chromium으로 페이지를 읽는 것(M2).
- **5.17 앱 종료 후 게이트웨이** (확인됨): 앱이 띄운 게이트웨이는 앱을 닫아도 남고, 다시 열면 `attached`로 연결만 한다(`scripts/e2e-desktop.sh`). **코드 확인**: macOS에서 앱의 자식으로 뜬 게이트웨이는 앱이 닫힌 뒤 같은 네트워크(LAN)의 모델 서버에 닿지 못할 수 있어, Hermes는 launchd 임시 작업으로 띄운다(`hermes_cli/gateway_launchd_runtime.py:1-13`). 인터넷의 모델 API에는 영향이 없다. **미검증**: 로그아웃·재부팅 뒤. 자동 시작 등록(`hermes gateway install`)은 실제 계정의 launchd를 건드리고 `.managed`가 막는다. 그러면 **앱이 꺼져 있고 재부팅된 상태에서는 예약 실행이 돌지 않는다.** 오너 결정이 필요하다(§8).

## 6. 이전 빌드 재사용 판정 (플랜 §3)

`mkt-agent`(`feat/mvp`)의 `haven_marketing/`을 Hermes v1.0.2 소스와 대조했다. 원본에 없는 심볼은 `MARKETING_GATE_DIR` 하나다(`gate/session.py:12`). 다만 `gate/__init__.py`가 그것을 끌어와 `gate` 아래 무엇을 가져와도 실패하고, `runner`·`playbooks`·`browser`가 `gate`를 가져온다.

| 모듈 | 줄 | 판정 | 근거 |
|---|---|---|---|
| `tracking` | 429 | 그대로 옮김 | 외부 의존 없음. 테스트 11개. 테스트가 쓰는 `playbooks/plan/naming.py`(72줄)를 같이 옮긴다 |
| `schemas` | 203 + JSON 21개 | 옮김(작은 수정) | `yaml`(PyYAML)을 가져오는데 Hermes 환경에 없다. ruamel.yaml로 바꾼다. 테스트 15개 |
| `workspace` | 804 | 옮김(작은 수정) | Hermes의 `utils.files` 쓰기 함수 3개를 Haven 것(`state/atomic.py`)으로 바꾼다. 버전 폴더·`state_log` 재구성은 설계 변경이다. 테스트 36개 |
| `gate` | 1,800 | 일부만 복사 | 근거 해시(`evidence.py`, `model.canonical`)만 꺼낸다. 패키지째로는 못 가져온다 |
| `browser` | 826 | 수정 후 옮김 | `gate`·비밀 모듈 의존(`core.py:11-12`)을 권한표로 바꾼다. 나머지 Hermes 심볼은 원본에 있다 |
| `runner` | 1,506 | 수정 후 옮김 | `engine.py:22-24`가 `gate`를 가져온다. 칸반 연결(`kanban.py`)은 이 PoC의 방식(§3)으로 다시 쓴다. 테스트 75개 |
| `playbooks` | 3,489 | 플레이북별로 골라 옮김 | `__init__.py:13`이 전부(meta·gate 포함)를 한꺼번에 가져와 그대로는 못 쓴다 |
| `roster` | 94 | 다시 씀(이번에 씀) | 원본 API만 쓰지만 Haven은 설치 기록·되돌리기가 필요해 `cli/provision.py`로 새로 썼다 |
| `app`, `cli.py` | 810, 328 | 참고만 | CLI는 포크의 코어 파서(`hermes_cli/_parser.py`)가 등록한다 |
| `meta`, `google`, `slack`, `analysis` | 4,567 | 보류 | `facebook_business`는 Hermes 잠금 파일에 없다. `slack`은 포크의 어댑터가 띄운다 |

플랜 §3의 "대부분 플러그인 모양"은 사실과 다르다. CLI 등록, Slack 알림, 패키징이 포크의 코어 파일에 있다(반영함).

## 7. 서명·공증 자리와 절차 (인증서 없음 → 미검증)

만든 것: `desktop/electron-builder.yml`로 서명 없는 `Haven.app`(259MB). `codesign -dv` → `Signature=adhoc`, `TeamIdentifier=not set`. 이 묶음이 묶음 안의 스크립트와 플러그인으로 Haven 설정을 하고 페이지를 띄웠다.

| 자리 | 지금 | 서명할 때 넣을 것 |
|---|---|---|
| `appId` | `com.haven.desktop`(임시) | 인증서의 팀에 맞는 번들 ID |
| `mac.identity` | `null`(서명 안 함) | 줄을 지우고 `CSC_LINK`·`CSC_KEY_PASSWORD`(Developer ID Application 인증서)를 환경으로 준다 |
| `mac.hardenedRuntime`, `entitlements` | 주석 | 켠다. 권한 파일은 JIT 허용 정도만 |
| `mac.notarize` | 주석 | 켜고 `APPLE_API_KEY`·`APPLE_API_KEY_ID`·`APPLE_API_ISSUER`를 준다 |
| `mac.target` | `dir`(`npm run pack`), DMG는 `npm run dmg`(M5에서 넣음, 서명 없음) | 그대로 |

절차: 인증서 발급 → 위 값을 CI 비밀로 등록 → `npm run dmg` → `spctl -a -vv Haven.app`과 `xcrun stapler validate`로 확인 → Hermes가 없는 macOS 계정에서 Gatekeeper 경고 없이 열리는지 본다.

서명 전에 고칠 것 두 가지(확인됨. **둘 다 M5에서 고쳤다**: 준비 스크립트가 앱 안의 플러그인을 `~/.haven/plugin`으로 복사해 그 복사본을 잇고, 앱은 열 때 앱에 든 플러그인이 복사본과 다르면 준비 스크립트를 다시 돌린다. `scripts/e2e-path-a.sh`가 묶음 안에 `__pycache__`가 생기지 않는 것을 본다):
- **플러그인이 앱 묶음 안을 가리킨다.** Python이 묶음 안에 `__pycache__` 폴더 8개를 썼다. 서명된 묶음의 내용이 바뀌면 서명 검증이 깨진다. 첫 실행 때 플러그인을 묶음 밖(`~/.haven` 아래)으로 복사해 거기를 연결한다.
- **앱을 옮기면 연결이 끊긴다.** `hermes haven setup`(= `update`)을 다시 돌리면 루트와 프로필의 연결을 새 자리로 잇지만, 지금 앱은 열 때 그것을 돌리지 않는다(설치 기록과 잠금 표식이 있으면 기동만 한다).

자동 업데이트는 미검증이다. electron-updater는 서명된 앱이 전제다. Hermes 고정 버전은 앱 릴리스에 묶여 있으니 앱 업데이트 뒤 첫 실행에서 `scripts/haven-bootstrap.sh`를 다시 돌리는 흐름이 된다.

## 8. 문서 변경과 남은 결정

**이 브랜치에서 고친 문장**
- PRD §2.2 Path A: 표식 순서, 키 저장 주체, 알려진 한계. Path B: 설치 명령.
- PRD §3.2 실행 결합: 확정 표기, 세션이 게이트마다 새로 생김, `triage` 경유, 지연 로딩 끄기.
- PRD §4.4(내장 Chromium 행): 받는 방법.
- 부록 A: `~/.haven/app/`(앱 자체 데이터) 추가. 부록 B 채팅 3축. 부록 C.1 표와 대응 문장. 부록 F 인증·스트림 문장. 부록 K 브라우저 문장의 확인 표기.
- 플랜 §2(배포 묶음, 기술 선택 확정), §3(재사용 판정), §7(고정 버전, 패키지 사실, 체크리스트 결과).

**오너·지휘자 결정이 필요한 것**
1. Path A에서 `.managed`를 쓰면 사용자가 Hermes 화면으로 키·모델을 못 바꾼다. Haven이 직접 쓰는 것으로 문서를 고쳤다. 표식 없이 업데이트만 막는 방법은 찾지 못했다.
2. Path A의 게이트웨이를 재부팅 뒤에도 띄울 것인가. 띄우려면 로그인 항목(앱 자동 실행)이 가장 단순하다.
3. "쓰기 경로 = Haven 도구만"을 어디까지 강제할 것인가(§3의 남은 도구 목록).

4. (닫힘) 실제 계정에 남았던 환경설정 파일 2개(§5.2)는 운영자 승인으로 지휘자가 지웠다(편지 `letter-2461`). 그 뒤 파일이 없는 상태에서 `e2e-desktop.sh`를 다시 돌렸다. 앱 실행 5번이 두 파일을 만들려던 시도 10번을 커널이 거부했고(`deny(1) file-write-create`), 파일은 생기지 않았다.
5. 설치 기록(`~/.haven/state.json`)은 계정에 하나다. 그래서 Path A와 Path B를 한 계정에 함께 설치할 수 없다. 기록이 다른 Hermes 홈의 것이면 `setup`·`uninstall`은 아무것도 바꾸지 않고 거부하고(종료 코드 4), `doctor`는 실패로 보고한다. 기록된 홈이 통째로 지워진 경우만 `uninstall`이 기록을 치운다. 함께 설치를 지원하려면 기록을 홈별로 나눠야 한다(부록 A 변경).
6. 플랜 §4 M0의 남은 종료 조건과 문서 트랙을 어느 노드가 맡는가(아래).
7. 출시 앱이 사용자 계정에 만드는 `~/Library/Preferences/com.haven.desktop.plist`를 부록 A의 Haven이 쓰는 자리와 제거 절차에 넣을 것인가(§5.2).

**M0 범위에서 하지 않은 것**: 부록 E의 계약 JSON 스키마, 부록 잠금, `docs/references.md`(플랜 M0 문서 트랙, 이 노드의 7개 항목 밖), 서명·공증, Gatekeeper 확인, "Hermes가 있는 계정"에서의 실제 설치(운영자 환경을 건드리지 않음). **M0에서는 부록이 잠기지 않았다.** 플랜 §4 M0에 같은 내용을 적었다.

**M1에서 닫힌 것 (`m1-core`)**: 문서 트랙 세 가지(부록 E 스키마, 부록 잠금, `docs/references.md`). 위 결정 1·5·7은 지휘자가 정했고 부록 A에 적었다: ① Path A의 키·모델은 Haven이 런타임 폴더의 설정 파일에 직접 쓴다. ⑤ 한 계정에 Path A와 B를 함께 설치하는 것은 MVP에서 지원하지 않는다(설치 기록은 계정에 하나). ⑦ `~/Library/Preferences/com.haven.desktop.plist`를 Haven이 쓰는 자리와 제거 절차에 넣는다(제거는 M5에서 `scripts/haven-uninstall.sh`로 구현).

**이 PoC에 남긴 임시 장치 (출시 전에 걷을 것)**
- 앱의 검증 모드(`HAVEN_DESKTOP_E2E_OUT`): 창을 띄우지 않고 결과 파일과 화면 그림을 남긴다. 묶인 앱에서도 켜진다(`e2e-desktop.sh`가 묶인 앱을 그렇게 검증한다). 서명 빌드에서는 빼거나 개발 빌드로 한정한다(M5에서는 남겼다: 서명 없는 묶음의 인수 검증 `scripts/e2e-path-a.sh`가 이 모드로 돈다. 서명 작업 때 걷는다).
- `hermes haven poc-approve`, 플레이북 `poc.*`, 도구 결과의 관찰 기록(`probe`): m1-runner가 실제 실행기로 바꿨다(M1에서 걷음).

