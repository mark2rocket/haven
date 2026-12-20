'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const { signInService } = require('../src/signin')

const id = 'openai-codex'
const url = 'https://auth.openai.com/codex/device'
const secret = 'private@example.org'
const catalog = ['other', 'anthropic', 'claude-code', 'minimax-oauth', 'nous', id, 'xai-oauth']
  .map(id => ({ id, name: secret, flow: id === 'xai-oauth' ? 'external' : 'device_code',
    status: { logged_in: true, token_preview: secret } }))

function fixture({ results = [], link = url, ttl = 10, request, run, ...rest } = {}) {
  const calls = [], opened = []
  const service = signInService({
    home: '/test', scriptsDir: 'scripts', openExternal: async value => opened.push(value),
    request: async (_, { path, method }) => {
      calls.push([method, path])
      const reply = json => ({ status: 200, json })
      if (request) return request(path, method)
      if (method === 'DELETE') return reply({ ok: true })
      if (path.endsWith('/oauth')) return reply({ providers: catalog })
      if (path.endsWith('/start')) return reply({ session_id: 'session', user_code: 'FAKE-TEST',
        verification_url: link, expires_in: ttl, poll_interval: 1 })
      if (path.includes('/poll/')) {
        if (!results.length) throw new Error(secret)
        return reply({ status: results.shift(), account_email: secret, error_message: secret })
      }
      if (path === '/api/plugins/haven-marketing/model-options?provider=' + id)
        return reply({ models: ['a/b', secret, '<script>'] })
      return reply({ provider: id, model: 'a/b' })
    },
    run: run || (async (_, args, { env, onLine }) => {
      assert.equal(onLine, undefined)
      calls.push([args[0], env.HAVEN_MODEL_PROVIDER])
      return [JSON.stringify({ method: 'subscription', provider: id, model: 'a/b', verified: 'call', token: secret })]
    }),
    restartGateway: async () => { calls.push(['restart']); return 'ready' },
    ...rest,
  })
  return { service, calls, opened }
}

test('로그인은 지원하는 기기 코드만 고정 순서로, 모델은 해당 공급자의 이름만 보인다', async () => {
  const { service } = fixture()
  const list = await service.accounts()
  assert.deepEqual(list.map(p => p.name), ['ChatGPT 구독', 'Nous Portal', 'MiniMax'])
  assert.equal(list[0].recommended, true)
  assert.equal(list[2].collapsed, true)
  assert.ok(!JSON.stringify(list).includes(secret))
  for (const bad of ['anthropic', 'claude-code', 'other', 'xai-oauth']) await assert.rejects(service.signIn(bad))
  assert.deepEqual(await service.models(id), ['a/b'])
  assert.equal(await service.recommended(id), 'a/b')
  await assert.rejects(service.choose('anthropic', 'a/b'))
})

for (const verdict of ['approved', 'denied', 'expired', 'error', 'unknown', null]) {
  test('대기 뒤 ' + verdict, async t => {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    const { service, opened } = fixture({ results: verdict ? ['pending', verdict] : ['pending'] })
    const first = service.signIn(id)
    await assert.rejects(service.signIn(id))
    const session = await first
    await service.openVerification()
    assert.deepEqual(opened, [url])
    for (let i = 0; i < 2; i++) {
      t.mock.timers.tick(1000)
      await new Promise(resolve => setImmediate(resolve))
    }
    assert.equal(await session.done, verdict && verdict !== 'unknown' ? verdict : 'error')
    await assert.rejects(service.openVerification())
    if (verdict === 'approved') {
      const info = await service.status()
      assert.equal(info.account, 'p•••@example.org')
      assert.ok(!JSON.stringify(info).includes(secret))
    }
  })
}

test('취소는 멱등이고 타이머 만료도 남은 세션을 지운다', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { service, calls } = fixture({ ttl: 1 })
  const first = await service.signIn(id)
  await Promise.all([first.cancel(), first.cancel()])
  assert.equal(await first.done, 'cancelled')
  const next = await service.signIn(id)
  t.mock.timers.tick(1000)
  assert.equal(await next.done, 'expired')
  assert.equal(calls.filter(([verb]) => verb === 'DELETE').length, 2)
})

test('신뢰하지 않는 인증 주소를 열지 않고 취소한다', async () => {
  for (const link of ['http://auth.openai.com', 'https://auth.openai.com.bad', 'https://evil@auth.openai.com',
    'https://auth.openai.com:8080', 'https://auth.x.ai', 'file:///tmp', secret]) {
    const { service, opened, calls } = fixture({ link })
    await assert.rejects(service.signIn(id), /시작하지 못했습니다/)
    await assert.rejects(service.openVerification())
    assert.deepEqual(opened, [])
    assert.deepEqual(calls.slice(-2), [['DELETE', '/api/providers/oauth/sessions/session'], ['GET', '/api/providers/oauth']])
  }
})

test('선택과 끊기는 전용 설정 변경 뒤 재시작한다. 실패한 시험은 성공으로 보이지 않는다', async () => {
  const { service, calls } = fixture()
  assert.deepEqual(await service.choose(id, 'a/b'), { identity: 'ready', verified: 'call' })
  assert.deepEqual(calls.slice(-2), [['subscribe', id], ['restart']])
  await service.disconnect()
  assert.deepEqual(calls.slice(-3), [['DELETE', '/api/providers/oauth/' + id], ['disconnect', undefined], ['restart']])
  const bad = fixture({ run: async () => { throw new Error(secret) } })
  await assert.rejects(bad.service.choose(id, 'a/b'), error => !error.message.includes(secret))
  assert.ok(!bad.calls.some(([action]) => action === 'restart'))
})

test('키 카드는 고정 주소만 쓰고 목록 실패 시 직접 입력한다. 키는 스크립트 환경에만 준다', async () => {
  const seen = []
  const { service } = fixture({
    run: async (_, args, options) => {
      if (args[0] === 'key-models') {
        assert.equal(options.env.HAVEN_MODEL_API_KEY, secret)
        const target = options.env.HAVEN_MODEL_BASE_URL + '/models'
        seen.push(target)
        if (target.includes('localhost')) throw new Error(secret)
        return [JSON.stringify(['model', secret])]
      }
      assert.deepEqual(args, [])
      assert.equal(options.onLine, undefined)
      assert.equal(options.env.HAVEN_MODEL_API_KEY, secret)
      assert.equal(options.env.HAVEN_MODEL_NO_CHECK, '')
      assert.equal(options.env.HAVEN_MODEL_BASE_URL + '/models', seen.at(-1))
    },
  })
  assert.deepEqual(service.keyPresets.map(p => p.id), ['anthropic', 'openai', 'openrouter', 'gemini', 'xai', 'custom'])
  for (const card of service.keyPresets) {
    const form = { preset: card.id, baseUrl: 'http://localhost:1234/v1/', key: secret, model: 'model' }
    assert.deepEqual(await service.keyModels(form), card.id === 'custom' ? [] : ['model'])
    assert.equal(seen.at(-1), (card.baseUrl || 'http://localhost:1234/v1') + '/models')
    await service.saveModel(form)
  }
  await assert.rejects(service.saveModel({ preset: 'unknown' }))
  assert.deepEqual(await service.keyModels({ key: secret, baseUrl: 'https://user@localhost/' }), [])
  assert.equal(seen.length, 6)
})

for (const outcome of ['cancelled', 'expired', 'error', 'denied']) {
  test('승인 저장 직후 ' + outcome + '이면 새 로그인만 지우고 실제 상태를 확인한다', async t => {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    let connected = false
    const { service, calls } = fixture({ request: (path, method) => {
      if (path.endsWith('/start')) {
        connected = true
        return { status: 200, json: { session_id: 'race', user_code: 'FAKE-TEST', verification_url: url,
          expires_in: outcome === 'expired' ? 1 : 30, poll_interval: 2 } }
      }
      if (method === 'DELETE') {
        if (path.endsWith('/' + id)) connected = false
        return { status: 200, json: { ok: true } }
      }
      if (path.includes('/poll/')) return { status: 200, json: { status: outcome, error_message: secret } }
      return { status: 200, json: { providers: [{ id, flow: 'device_code', status: { logged_in: connected } }] } }
    } })
    const session = await service.signIn(id)
    if (outcome === 'cancelled') await session.cancel()
    else t.mock.timers.tick(2000)
    assert.equal(await session.done, outcome)
    assert.equal(connected, false)
    assert.ok(calls.some(([verb, path]) => verb === 'DELETE' && path.endsWith('/sessions/race')))
    assert.deepEqual(calls.at(-1), ['GET', '/api/providers/oauth'])
    assert.ok(!calls.some(([action]) => action === 'disconnect'), '기존 키와 모델은 건드리지 않는다')
  })
}

test('진행 중인 폴링이 늦게 승인되어도 취소 뒤 기존 로그인은 유지한다', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let finishPoll
  const { service, calls } = fixture({ request: (path, method) => {
    if (path.endsWith('/start')) return { status: 200, json: { session_id: 'old', user_code: 'FAKE-TEST',
      verification_url: url, expires_in: 30, poll_interval: 1 } }
    if (path.includes('/poll/')) return new Promise(resolve => { finishPoll = resolve })
    return { status: 200, json: method === 'DELETE' ? { ok: true } : { providers: catalog } }
  } })
  const session = await service.signIn(id)
  t.mock.timers.tick(1000)
  await session.cancel()
  finishPoll({ status: 200, json: { status: 'approved', account_email: secret } })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(await session.done, 'cancelled')
  assert.equal((await service.status()).account, null)
  assert.ok(!calls.some(([verb, path]) => verb === 'DELETE' && path.endsWith('/' + id)))
})

test('취소 정리 중에는 다시 시작할 수 없고 해제가 실패하면 남은 로그인을 알린다', async () => {
  let connected = false, release
  const barrier = new Promise(resolve => { release = resolve })
  const { service } = fixture({
    request: (path, method) => {
      if (path.endsWith('/start')) {
        connected = true
        return { status: 200, json: { session_id: 'race', user_code: 'FAKE-TEST', verification_url: url,
          expires_in: 30, poll_interval: 2 } }
      }
      if (method === 'DELETE') return { status: 200, json: { ok: path.includes('/sessions/') } }
      return { status: 200, json: { providers: [{ id, flow: 'device_code', status: { logged_in: connected } }] } }
    },
    run: async (_, args) => {
      if (args[0] === 'cancel') { await barrier; throw new Error(secret) }
    },
  })
  const session = await service.signIn(id)
  const closing = session.cancel()
  await assert.rejects(service.signIn(id), /이미 연결 중/)
  release()
  assert.equal(await closing, 'approved')
  assert.equal((await service.accounts())[0].connected, true)
})

test('로그인 정보 누락과 확인된 로그아웃을 구분하며 변경 작업의 조회 실패는 무시하지 않는다', async () => {
  let status
  const { service } = fixture({
    request: () => ({ status: 200, json: { providers: [{ id, flow: 'device_code', status }] } }),
  })
  assert.equal((await service.status()).verified, 'unconfirmed')
  status = { logged_in: false }
  assert.equal((await service.status()).method, 'none')
  const failed = fixture({ request: () => ({ status: 503 }) })
  await assert.rejects(failed.service.disconnect())
  await assert.rejects(failed.service.choose(id, 'local'))
  assert.ok(!failed.calls.some(([action]) => ['disconnect', 'subscribe'].includes(action)))
})

test('에이전트별 모델 덮어쓰기 여부는 플러그인의 읽기 값만 쓰고, 읽지 못하면 실패로 돌려준다', async () => {
  const { accountSession } = require('../src/setup-account')
  for (const [reply, expected] of [[{ has_overrides: true }, { value: true }], [{ has_overrides: false }, { value: false }],
    [{ has_overrides: 'yes' }, { failure: 'error' }], [null, { failure: 'error' }]]) {
    const { service, calls } = fixture({ request: async path => ({ status: reply ? 200 : 500, json: reply }) })
    assert.deepEqual(await accountSession(service, null, () => false).request('overrides'), expected)
    assert.deepEqual(calls, [['GET', '/api/plugins/haven-marketing/team-models']])
  }
})
