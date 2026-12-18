'use strict'
// 첫 화면까지의 순서: 고르기 → 설치·연결(실패하면 다시 시도) → 샘플 넣기(못 넣어도 연다) → 모델 연결. 그리고 그 선택을 기억하는 파일.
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
    sampleFailed: (reason) => next('sampleFailed', reason),
    working: (line) => seen.push(['working', line]),
    progress: () => {},
  }
}

// sample: 'put'(이미 넣었거나 넣지 않기로 함) | 'pending'(만들 수 있음) | 'broken'(만들지 못함)
function host(t, { ui, connectWith, hasKey = false, forcedAttach, sample = 'put' } = {}) {
  const home = tempHome(t)
  const calls = { connect: [], saved: [], restarts: 0, sampleTries: 0, sampleSkips: 0 }
  let pending = sample !== 'put'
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
    samplePending: () => pending,
    makeSample: async () => {
      calls.sampleTries += 1
      if (sample === 'broken') throw new Error('hermes-sample.sh 종료 코드 1\n✗ 샘플 자료가 검사를 통과하지 못했다')
      pending = false
    },
    skipSample: async () => {
      calls.sampleSkips += 1
      pending = false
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
  assert.deepEqual(choice, { mode: 'managed', teamPending: true })
  assert.deepEqual(shell.read(options.paths), { mode: 'managed', modelLater: false, teamPending: true })
})

test('확인하지 못한 모델 연결은 까닭을 보이고 다시 묻는다. "나중에"는 기억해서 다음 실행에 묻지 않는다', async (t) => {
  const ui = fakeUi({ choose: ['managed'], model: [{ baseUrl: 'u', model: 'm', key: 'bad' }, null] })
  const { calls, options } = host(t, { ui })
  await prepare(options)

  const asked = ui.seen.filter(([kind]) => kind === 'model').map(([, error]) => error)
  assert.deepEqual(asked, ['', '모델 연결을 확인하지 못했다: HTTP 401. 주소·모델 이름·키를 확인한다'])
  assert.equal(calls.restarts, 0)
  assert.deepEqual(shell.read(options.paths), { mode: 'managed', modelLater: true, teamPending: true })

  const again = fakeUi() // 아무것도 묻지 않아야 한다
  await prepare({ ...options, ui: again })
  assert.equal(shell.read(options.paths).teamPending, true, '준비를 닫아도 운용 방식을 다시 묻는다')
  assert.deepEqual(again.seen, [['working', 'Haven을 준비하는 중']])
})

test('샘플이 아직 없으면 한 번 넣는다. 이미 넣었으면(지운 뒤에도) 다시 넣지 않는다', async (t) => {
  const first = host(t, { ui: fakeUi({ choose: ['managed'] }), hasKey: true, sample: 'pending' })
  await prepare(first.options)
  assert.equal(first.calls.sampleTries, 1)
  await prepare(first.options)
  assert.equal(first.calls.sampleTries, 1, '넣은 뒤의 실행은 다시 하지 않는다')

  const put = host(t, { ui: fakeUi({ choose: ['managed'] }), hasKey: true, sample: 'put' })
  await prepare(put.options)
  assert.equal(put.calls.sampleTries, 0)
})

test('샘플을 넣지 못하면 까닭을 알리고 앱은 연다. 다음 실행에 한 번 더 해 보고, "샘플 없이 계속"은 더 하지 않게 적는다', async (t) => {
  const ui = fakeUi({ choose: ['managed'], sampleFailed: ['later', 'skip'] })
  const { calls, options } = host(t, { ui, hasKey: true, sample: 'broken' })

  const opened = await prepare(options)
  assert.equal(opened.connection.identity.api_origin, IDENTITY.api_origin, '샘플 없이도 연결을 돌려준다')
  assert.deepEqual(ui.seen.filter(([kind]) => kind === 'sampleFailed'), [['sampleFailed', '샘플 자료가 검사를 통과하지 못했다']])
  assert.deepEqual([calls.sampleTries, calls.sampleSkips, calls.connect.length], [1, 0, 1], '한 실행에 한 번만 해 보고 준비 전체를 다시 돌리지 않는다')

  await prepare(options)
  assert.deepEqual([calls.sampleTries, calls.sampleSkips], [2, 1], '다음 실행에 한 번 더, 이번에는 건너뜀을 골랐다')

  await prepare(options)
  assert.deepEqual([calls.sampleTries, calls.sampleSkips], [2, 1], '건너뛴 뒤로는 해 보지 않는다')
})

test('사용자의 Hermes 에 붙을 때는 샘플을 넣지 않는다(그쪽은 hermes haven setup 이 한다)', async (t) => {
  const { home, calls, options } = host(t, { ui: fakeUi({ choose: ['attach'] }), sample: 'pending' })
  fs.mkdirSync(path.join(home, '.hermes'), { recursive: true })
  fs.writeFileSync(path.join(home, '.hermes', 'config.yaml'), '')
  await prepare(options)
  assert.equal(calls.sampleTries, 0)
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
  assert.deepEqual(shell.read(options.paths), { mode: 'managed', modelLater: false, teamPending: true })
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
  assert.equal(refusal(new Error('x 종료 코드 1'), '다른 일의 일반 문장'), '다른 일의 일반 문장')
})

test('이미 연결된 구독은 키가 없어도 다시 묻지 않는다', async t => {
  const ui = fakeUi({ choose: ['managed'] })
  const { options, calls } = host(t, { ui })
  await prepare({ ...options, modelStatus: async () => ({ method: 'subscription', has_key: false }) })
  assert.equal(calls.saved.length, 0)
  assert.equal(calls.restarts, 0)
})

test('구독 선택은 키 없이 연결하고 서비스가 다시 띄운 게이트웨이를 쓴다', async t => {
  const ui = fakeUi({ choose: ['managed'] })
  const { options, calls } = host(t, { ui })
  const accounts = {
    choose: async (provider, model) => {
      assert.deepEqual([provider, model], ['nous', 'picked'])
      return { identity: { instance_id: 'new' }, verified: 'call' }
    },
  }
  ui.model = async (error, service) => {
    assert.equal(error, '')
    assert.equal(service, accounts)
    return { provider: 'nous', model: 'picked' }
  }
  const { connection } = await prepare({ ...options, accounts })
  assert.equal(connection.identity.instance_id, 'new')
  assert.equal(calls.restarts, 0)
  assert.equal(calls.saved.length, 0)
})

test('인증 서버가 돌려준 입력은 준비 오류·거부·로그·검증 결과에 보내지 않는다', async t => {
  const leak = 'FAKE-TEST login@example.invalid long-token'
  const error = Object.assign(new Error(leak + '\n✗ ' + leak), { code: leak })
  assert.ok(!explain(error).includes(leak) && !refusal(error).includes(leak))
  const ui = fakeUi({ choose: ['managed'] })
  const lines = []
  ui.progress = line => lines.push(line)
  ui.failed = (message, detail) => { lines.push(message, detail.message, detail.code); throw detail }
  const { options } = host(t, { ui })
  await assert.rejects(prepare({ ...options, connectWith: async () => { throw error } }))
  assert.equal(lines.length, 4)
  assert.ok(!JSON.stringify(lines).includes(leak))
})

for (const verdict of ['approved', 'denied', 'expired', 'cancelled']) {
  test('코드 로그인 ' + verdict + ' 뒤 확인한 연결만 한 번 적용한다', async t => {
    const { accountSession } = require('../src/setup-account')
    const ui = fakeUi({ choose: ['managed'] })
    const { options, calls } = host(t, { ui, sample: 'pending' })
    const order = []
    const accounts = {
      signIn: async () => {
        order.push('start')
        return { code: 'DEMO', done: Promise.resolve(verdict), cancel: async () => { order.push('cancel') } }
      },
      openVerification: async () => { order.push('open') },
      status: async () => ({ provider: 'nous', account: null }),
      choose: async () => {
        order.push('choose')
        return { identity: IDENTITY, verified: 'status' }
      },
    }
    ui.model = async (_, service) => {
      assert.equal(calls.sampleTries, 1)
      const session = accountSession(service, null, () => false)
      const { request } = session
      assert.deepEqual(await request('start', 'nous'), { value: { code: 'DEMO', opened: true } })
      if (verdict === 'cancelled') await request('cancel')
      const result = await request('wait')
      assert.equal(result.value, verdict)
      if (result.value === 'approved') {
        assert.deepEqual(await request('choose', { id: 'nous', model: 'sample' }), {
          value: { account: null, verified: 'status' },
        })
      }
      return session.result()
    }
    await prepare({ ...options, accounts })
    assert.deepEqual(order, ['start', 'open', ...({ approved: ['choose'], cancelled: ['cancel'] }[verdict] || [])])
    assert.equal(shell.read(options.paths).modelLater, verdict !== 'approved')
    assert.equal(calls.restarts, 0)
    assert.equal(calls.saved.length, 0)
  })
}

test('키 발급은 고정된 HTTPS 주소만 열고 외부 오류는 노출하지 않는다', async () => {
  const { accountSession } = require('../src/setup-account')
  const opened = []
  const service = { keyPresets: [{ id: 'good', issueUrl: 'https://example.invalid/' },
    { id: 'bad', issueUrl: 'http://example.invalid/' }], signIn: async () => { throw Error('secret') } }
  const { request } = accountSession(service, url => opened.push(url), () => true)
  for (const input of ['good', 'custom', 'bad', 'https://example.invalid/other']) await request('issue', input)
  assert.deepEqual(opened, ['https://example.invalid/'])
  assert.deepEqual(await request('start', 'good'), { failure: 'offline' })
})

test('시작 중 창을 닫으면 인증 페이지를 열지 않고 로그인 정리를 기다린다', async () => {
  const { accountSession } = require('../src/setup-account')
  let resolve, finish
  const events = []
  const session = accountSession({
    signIn: () => new Promise(done => { resolve = done }),
    openVerification: async () => { events.push('open') },
  }, null, () => false)
  const started = session.request('start', 'nous')
  const closing = session.close().then(() => events.push('closed'))
  resolve({ cancel: () => new Promise(done => { events.push('cancel'); finish = done }) })
  await started
  assert.deepEqual(events, ['cancel'])
  finish()
  await closing
  assert.deepEqual(events, ['cancel', 'closed'])
})

test('대기 응답을 보낸 직후 취소해도 그 로그인 결과를 돌려준다', async () => {
  const { accountSession } = require('../src/setup-account')
  const { request } = accountSession({
    signIn: async () => ({ code: 'DEMO', done: Promise.resolve('approved'), cancel: async () => 'cancelled' }),
    openVerification: async () => {},
  }, null, () => false)
  await request('start', 'nous')
  assert.deepEqual(await request('wait'), { value: 'approved' })
  assert.deepEqual(await request('cancel'), { value: 'approved' })
  await request('start', 'nous')
  assert.deepEqual(await request('cancel'), { value: 'cancelled' })
})

for (const first of [true, false]) {
  for (const fault of ['상태 명령 실패', '잘못된 상태 응답', '알 수 없는 공급자', '요청 실패', '빈 목록', '30초 초과']) {
    test(`구독 ${first ? '첫 실행' : '재실행'} · ${fault}에도 창을 열고 다시 확인한다`, async t => {
      const { signInService } = require('../src/signin')
      const { home, options } = host(t, { ui: fakeUi({ choose: first ? ['managed'] : [] }) })
      if (!first) shell.write(options.paths, { mode: 'managed' })
      t.mock.timers.enable({ apis: ['setTimeout'] })
      let recovered = false
      const accounts = signInService({
        home, scriptsDir: home,
        run: async () => {
          if (!recovered && fault === '상태 명령 실패') throw Error('script failed')
          if (!recovered && fault === '잘못된 상태 응답') return ['{}']
          const provider = !recovered && fault === '알 수 없는 공급자' ? 'obsolete' : 'nous'
          return [JSON.stringify({ method: 'subscription', provider, model: 'local' })]
        },
        request: async (_, { path }) => {
          assert.equal(path, '/api/providers/oauth')
          if (!recovered) {
            if (fault === '요청 실패') return { status: 503 }
            if (fault === '빈 목록') return { status: 200, json: { providers: [] } }
            await new Promise(resolve => setTimeout(resolve, 31000))
            throw Error('timeout')
          }
          return { status: 200, json: { providers: [{ id: 'nous', flow: 'device_code', status: { logged_in: true } }] } }
        },
      })
      let status
      const ready = prepare({ ...options, modelStatus: async () => (status = await accounts.status()) })
      const result = assert.doesNotReject(ready)
      await new Promise(resolve => setImmediate(resolve))
      t.mock.timers.tick(3000)
      await new Promise(resolve => setImmediate(resolve))
      const onTime = Boolean(status)
      t.mock.timers.tick(28000)
      await result
      assert.ok(onTime, '상태 조회가 3초 안에 끝나야 한다')
      assert.equal((await ready).connection.identity, IDENTITY)
      assert.equal(Boolean(shell.read(options.paths).teamPending), first)
      assert.equal(status.verified, 'unconfirmed')
      assert.equal(status.account, null)
      recovered = true
      assert.equal((await accounts.status()).verified, 'status')
    })
  }
}
