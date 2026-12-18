'use strict'
// 첫 화면까지의 순서(flow.md §1·§2): 어느 Hermes에 붙을지 고른다 → 설치·기동·연결 → (전용 설치면) 샘플 넣기 → AI 계정 연결.
// 화면(ui)과 실제 일(connectWith, samplePending, makeSample, skipSample, modelStatus, saveModel, restart)은 밖에서 받는다.
// 여기는 순서와 실패 뒤의 갈래만 안다.
//
// ui 가 하는 일
//   choose(existingHermes)  → 'managed' | 'attach'     처음 실행 때만 묻는다
//   working(line), progress(line)                       진행 한 줄과 세부 로그
//   failed(message)         → 'retry' | 'back'          원인 한 문장과 다시 시도
//   model(error, accounts)  → { identity }(이미 저장함) | { provider, model }(구독) | { baseUrl 또는 preset, model, key } | null(나중에)
//   sampleFailed(reason)    → 'later' | 'skip'           샘플을 넣지 못했다. 어느 쪽이든 앱은 연다

const shell = require('./shell-config')

// 기기 코드·이메일·토큰이 섞일 수 있는 외부 오류는 원문 대신 안내 문장만 보인다.
function safeReason(line, fallback) {
  if (/^[가-힣 ·.]{1,120}$/.test(line)) return line
  if (/^모델 연결을 확인하지 못했다: HTTP [45]\d\d\. 주소·모델 이름·키를 확인한다$/.test(line)) return line
  return fallback
}

function failureCode(error) {
  return ['gateway_not_running', 'gateway_timeout', 'script_failed'].includes(error?.code) ? error.code : null
}

function explain(error) {
  if (error?.code === 'gateway_not_running') return '기존 Hermes의 게이트웨이가 꺼져 있습니다. Hermes를 켠 뒤 다시 시도하세요.'
  if (error?.code === 'gateway_timeout') return 'Hermes가 제때 시작되지 않았습니다. 다시 시도하세요.'
  if (error?.code === 'script_failed') return '준비 중에 오류가 났습니다. 네트워크 연결을 확인한 뒤 다시 시도하세요.'
  return safeReason(String(error?.message || '').split('\n')[0], 'Haven을 준비하지 못했습니다. 다시 시도하세요.')
}

// 키 시험은 화면이 아는 오류 종류만 넘긴다. 샘플 실패에는 고정 안내 문장을 쓴다.
function refusal(error, general = '모델 연결을 저장하지 못했습니다. 주소·모델 이름·키를 확인하세요.') {
  if (error?.code === 'script_failed') {
    switch (error.kind) {
      case 'auth':
      case 'network':
      case 'http': return error.kind
      case 'validation': return '샘플 자료가 검사를 통과하지 못했습니다.'
      case 'conflict': return '샘플 준비 폴더에 기존 파일이 있어 중단했습니다.'
      default: return general
    }
  }
  const lines = String(error?.message || '').split('\n').filter((line) => line.startsWith('✗'))
  return safeReason(lines.at(-1)?.replace(/^✗\s*/, '') || '', general)
}

// 샘플 프로젝트가 아직 없으면 한 번 넣어 본다(처음이거나 앞의 실행에서 넣지 못했다). 못 넣어도 앱은 연다: 까닭을 알리고,
// 다음에 켤 때 한 번 더 해 본다. 사람이 "샘플 없이 계속"을 고르면 더 해 보지 않게 적는다. 게이트웨이는 건드리지 않는다.
async function putSample({ ui, samplePending, makeSample, skipSample }) {
  if (!samplePending()) return
  ui.working('샘플 프로젝트를 넣는 중', 2)
  try {
    await makeSample()
  } catch (failed) {
    ui.progress(explain(failed))
    if ((await ui.sampleFailed(refusal(failed, '샘플 프로젝트를 만드는 중에 오류가 났습니다.'))) === 'skip') {
      await skipSample().catch((error) => ui.progress(explain(error)))
    }
  }
}

async function connectModel({ ui, accounts, saveModel, restart, modelLater }) {
  let error = ''
  for (;;) {
    const entered = await ui.model(error, accounts)
    if (entered?.identity) return entered.identity // 화면에서 확인하고 재기동한 연결
    if (!entered) {
      modelLater()
      return null
    }
    try {
      if (entered.provider) {
        const result = await accounts.choose(entered.provider, entered.model)
        return result.identity
      }
      await saveModel(entered)
    } catch (failed) {
      error = entered.provider ? '구독 연결을 확인하지 못했습니다. 로그인과 모델을 확인하세요.' : refusal(failed)
      continue
    }
    ui.working('새 모델 연결로 다시 시작하는 중')
    return restart()
  }
}

async function prepare({ home, paths, forcedAttach, ui, connectWith, samplePending, makeSample, skipSample, accounts, modelStatus, saveModel, restart }) {
  let choice = forcedAttach ? { mode: 'attach', hermesHome: forcedAttach } : shell.read(paths)
  let connection
  for (;;) {
    if (!choice) {
      const existing = shell.existingHermes(home)
      const mode = await ui.choose(existing)
      choice = mode === 'attach' && existing ? { mode: 'attach', hermesHome: existing } : { mode: 'managed' }
    }
    const attach = choice.mode === 'attach'
    ui.working(attach ? '기존 Hermes에 연결하는 중' : 'Haven을 준비하는 중', undefined, attach)
    try {
      connection = await connectWith(choice)
      break
    } catch (error) {
      const message = explain(error)
      ui.progress(message)
      const next = await ui.failed(message, Object.assign(new Error(message), { code: failureCode(error) }))
      if (next === 'back' && !forcedAttach) {
        shell.forget(paths)
        choice = null
      }
    }
  }
  if (choice.mode === 'managed' && !shell.read(paths)) choice = { ...choice, teamPending: true }
  if (!forcedAttach) shell.write(paths, choice) // 환경 변수로 준 연결은 그 실행에만 쓴다
  // 사용자의 Hermes(Path B)에는 넣지 않는다: 그쪽은 사용자가 돌리는 `hermes haven setup` 이 넣는다.
  if (choice.mode === 'managed') await putSample({ ui, samplePending, makeSample, skipSample })
  if (choice.mode === 'managed' && !choice.modelLater) {
    if (choice.teamPending) ui.working('AI 계정 연결 상태를 점검하는 중', 3)
    const status = await modelStatus()
    if (status.verified === 'unconfirmed' || status.has_key || ['key', 'subscription'].includes(status.method)) return { connection, choice }
    const restarted = await connectModel({ ui, accounts, saveModel, restart, modelLater: () => shell.write(paths, { ...choice, modelLater: true }) })
    if (restarted) connection = { ...connection, identity: restarted }
  }
  return { connection, choice }
}

module.exports = { connectModel, explain, failureCode, prepare, refusal }
