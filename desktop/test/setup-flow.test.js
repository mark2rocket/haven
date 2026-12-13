'use strict'
// 첫 화면까지의 순서: 고르기 → 설치·연결(실패하면 다시 시도) → 모델 연결. 그리고 그 선택을 기억하는 파일.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')

const { AttachError } = require('../src/gateway-attach')
const { havenPaths } = require('../src/runtime')
const { explain, prepare, refusal } = require('../src/setup-flow')
const shell = require('../src/shell-config')

const IDENTITY = { state: 'ready', api_origin: 'http://127.0.0.1:5000' }

function tempHome(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'hv-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

// 사람 대신 정해 둔 답을 차례로 내는 화면. 무엇을 보였는지 seen 에 남긴다.
function fakeUi(answers = {}) {
  const seen = []
  const next = (kind, shown) => {
    seen.push([kind, shown])
    const queue = answers[kind] || []
    if (!queue.length) throw new Error(`묻지 않을 것을 물었다: ${kind}`)
    return Promise.resolve(queue.shift())
  }
  return {
    seen,
    choose: (existing) => next('choose', existing),
    failed: (message) => next('failed', message),
    model: (error) => next('model', error),
    working: (line) => seen.push(['working', line]),
    progress: () => {},
  }
}

function host(t, { ui, connectWith, hasKey = false, forcedAttach } = {}) {
  const home = tempHome(t)
  const calls = { connect: [], saved: [], restarts: 0 }
  const options = {
    home,
    paths: havenPaths(home),
    forcedAttach,
    ui,
    connectWith: async (choice) => {
      calls.connect.push(choice)
      return connectWith ? connectWith(choice, calls) : { mode: 'installed', hermesHome: havenPaths(home).hermesHome, identity: IDENTITY }
    },
    modelStatus: async () => ({ has_key: hasKey }),
    saveModel: async (entered) => {
      calls.saved.push(entered)
      if (entered.key === 'bad') throw new Error('hermes-model.sh 종료 코드 1\n✗ 모델 연결을 확인하지 못했다: HTTP 401. 주소·모델 이름·키를 확인한다')
    },
    restart: async () => {
      calls.restarts += 1
      return { ...IDENTITY, api_origin: 'http://127.0.0.1:5001' }
    },
  }
  return { home, calls, options }
}

test('처음 실행: Hermes 가 없으면 전용 설치를 하고, 모델 연결을 받아 쓴 뒤 다시 띄운다', async (t) => {
  const entered = { baseUrl: 'http://127.0.0.1:9/v1', model: 'm', key: 'good' }
  const ui = fakeUi({ choose: ['managed'], model: [entered] })
  const { calls, options } = host(t, { ui })
  const { connection, choice } = await prepare(options)

  assert.deepEqual(ui.seen[0], ['choose', null], 'Hermes 가 없으면 연결 선택지를 보이지 않는다')
  assert.deepEqual(calls.connect, [{ mode: 'managed' }])
  assert.deepEqual(calls.saved, [entered])
  assert.equal(calls.restarts, 1)
  assert.equal(connection.identity.api_origin, 'http://127.0.0.1:5001', '다시 띄운 게이트웨이의 주소를 쓴다')
  assert.deepEqual(choice, { mode: 'managed' })
  assert.deepEqual(shell.read(options.paths), { mode: 'managed', modelLater: false })
})

test('확인하지 못한 모델 연결은 까닭을 보이고 다시 묻는다. "나중에"는 기억해서 다음 실행에 묻지 않는다', async (t) => {
  const ui = fakeUi({ choose: ['managed'], model: [{ baseUrl: 'u', model: 'm', key: 'bad' }, null] })
  const { calls, options } = host(t, { ui })
  await prepare(options)

  const asked = ui.seen.filter(([kind]) => kind === 'model').map(([, error]) => error)
  assert.deepEqual(asked, ['', '모델 연결을 확인하지 못했다: HTTP 401. 주소·모델 이름·키를 확인한다'])
  assert.equal(calls.restarts, 0)
  assert.deepEqual(shell.read(options.paths), { mode: 'managed', modelLater: true })

  const again = fakeUi() // 아무것도 묻지 않아야 한다
  await prepare({ ...options, ui: again })
  assert.deepEqual(again.seen, [['working', 'Haven을 준비하는 중']])
})

test('모델이 이미 연결돼 있으면 묻지 않는다', async (t) => {
  const ui = fakeUi({ choose: ['managed'] })
  const { options } = host(t, { ui, hasKey: true })
  await prepare(options)
  assert.equal(ui.seen.some(([kind]) => kind === 'model'), false)
})

test('이 계정에 Hermes 가 있으면 연결을 고를 수 있고, 그 선택을 기억한다. 사용자의 Hermes 에는 모델을 묻지 않는다', async (t) => {
  const ui = fakeUi({ choose: ['attach'] })
  const { home, calls, options } = host(t, { ui })
  const hermesHome = path.join(home, '.hermes')
  fs.mkdirSync(hermesHome)
  fs.writeFileSync(path.join(hermesHome, 'config.yaml'), 'model: {}\n')
  const { choice } = await prepare(options)

  assert.deepEqual(ui.seen[0], ['choose', hermesHome])
  assert.deepEqual(calls.connect, [{ mode: 'attach', hermesHome }])
  assert.deepEqual(choice, { mode: 'attach', hermesHome })
  assert.deepEqual(shell.read(options.paths), { mode: 'attach', hermesHome })
  assert.equal(fs.existsSync(path.join(home, '.haven', 'runtime')), false)
})

test('실패하면 원인 한 문장을 보이고, 다시 시도하면 같은 방식으로 한 번 더 한다', async (t) => {
  const ui = fakeUi({ choose: ['managed'], failed: ['retry'] })
  const { calls, options } = host(t, {
    ui,
    hasKey: true,
    connectWith: (choice, made) => {
      if (made.connect.length === 1) throw Object.assign(new Error('haven-bootstrap.sh 종료 코드 1\ncurl: (6) …'), { code: 'script_failed' })
      return { mode: 'installed', hermesHome: '/h', identity: IDENTITY }
    },
  })
  const { connection } = await prepare(options)

  assert.deepEqual(ui.seen.find(([kind]) => kind === 'failed'), ['failed', '준비 중에 오류가 났습니다. 네트워크 연결을 확인한 뒤 다시 시도하세요.'])
  assert.deepEqual(calls.connect, [{ mode: 'managed' }, { mode: 'managed' }])
  assert.equal(connection.mode, 'installed')
})

test('기억한 연결이 실패했을 때 "다시 고르기"는 선택을 지우고 처음부터 묻는다', async (t) => {
  const ui = fakeUi({ failed: ['back'], choose: ['managed'] })
  const { calls, options } = host(t, {
    ui,
    hasKey: true,
    connectWith: (choice) => {
      if (choice.mode === 'attach') throw new AttachError('gateway_not_running', '제어 소켓이 없다')
      return { mode: 'installed', hermesHome: '/h', identity: IDENTITY }
    },
  })
  shell.write(options.paths, { mode: 'attach', hermesHome: '/users/hermes' })
  await prepare(options)

  assert.deepEqual(ui.seen.find(([kind]) => kind === 'failed'), ['failed', '기존 Hermes의 게이트웨이가 꺼져 있습니다. Hermes를 켠 뒤 다시 시도하세요.'])
  assert.deepEqual(calls.connect.map((choice) => choice.mode), ['attach', 'managed'])
  assert.deepEqual(shell.read(options.paths), { mode: 'managed', modelLater: false })
})

test('환경 변수로 준 연결은 묻지 않고 쓰고, 기억하지 않는다', async (t) => {
  const ui = fakeUi()
  const { calls, options } = host(t, { ui, forcedAttach: '/users/hermes' })
  const { choice } = await prepare(options)
  assert.deepEqual(calls.connect, [{ mode: 'attach', hermesHome: '/users/hermes' }])
  assert.deepEqual(choice, { mode: 'attach', hermesHome: '/users/hermes' })
  assert.equal(shell.read(options.paths), null)
})

test('읽을 수 없거나 모양이 다른 선택 파일은 처음 실행으로 본다', (t) => {
  const paths = havenPaths(tempHome(t))
  assert.equal(shell.read(paths), null)
  fs.mkdirSync(paths.appData, { recursive: true })
  for (const broken of ['{', '{"mode":"attach"}', '{"mode":"attach","hermesHome":"relative"}', '{"mode":"other"}']) {
    fs.writeFileSync(path.join(paths.appData, 'shell.json'), broken)
    assert.equal(shell.read(paths), null, broken)
  }
})

test('원인 문장: 모르는 오류는 첫 줄만, 스크립트의 거부는 ✗ 줄의 사유를 쓴다', () => {
  assert.equal(explain(new Error('첫 줄\n둘째 줄')), '첫 줄')
  assert.equal(refusal(new Error('x 종료 코드 1\n✗ 앞의 사유\n✗ 마지막 사유')), '마지막 사유')
  assert.equal(refusal(new Error('x 종료 코드 1')), '모델 연결을 저장하지 못했습니다. 주소·모델 이름·키를 확인하세요.')
})
