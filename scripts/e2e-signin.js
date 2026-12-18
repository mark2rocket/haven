'use strict'
// e2e-signin.sh 전용. 외부 모델 요청 없이 실제 Hermes의 루트 로그인과 프로필 상속을 본다.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { randomUUID } = require('node:crypto')
const { once } = require('node:events')
const { apiRequest, identify } = require('../desktop/src/gateway-attach')
const { havenPaths, connect, runScript } = require('../desktop/src/runtime')
const { signInService } = require('../desktop/src/signin')

const home = process.env.HOME
const { hermesHome } = havenPaths(home)
const scriptsDir = __dirname
const id = 'minimax-oauth'
const profiles = ['haven-cmo', 'haven-content', 'haven-performance', 'haven-researcher']
const token = randomUUID()
const key = randomUUID()
const code = randomUUID().slice(0, 8)
const email = randomUUID() + '@example.invalid'
const shared = path.join(hermesHome, 'shared/nous_auth.json')
let mode, probes = 0

const server = http.createServer(async (request, response) => {
  const data = []
  for await (const chunk of request) data.push(chunk)
  const form = new URLSearchParams(Buffer.concat(data).toString())
  const send = value => {
    response.setHeader('Content-Type', 'application/json')
    response.end(JSON.stringify(value))
  }
  if (request.url === '/api/oauth/device/code') return send({ device_code: randomUUID(), user_code: code,
    verification_uri: 'https://portal.nousresearch.com/activate',
    verification_uri_complete: 'https://portal.nousresearch.com/activate', expires_in: 30, interval: 1 })
  if (request.url === '/api/oauth/token') {
    const scope = 'inference:invoke'
    const payload = Buffer.from(JSON.stringify({ scope, exp: Math.floor(Date.now() / 1000) + 7200, sub: 'local' }))
    return send({ access_token: 'test.' + payload.toString('base64url') + '.' + token,
      refresh_token: token, expires_in: 7200, scope })
  }
  if (request.url === '/oauth/code') return send({ state: form.get('state'), user_code: code,
    verification_uri: 'https://api.minimax.io/oauth/verify', expired_in: mode === 'expired' ? 1 : 30, interval: 2000 })
  if (request.url === '/oauth/token' && form.get('user_code') === code) {
    if (mode === 'approved') return send({ status: 'success', access_token: token, refresh_token: token, expired_in: 7200 })
    if (mode === 'error') {
      response.statusCode = 400
      return send({ base_resp: { status_msg: [code, email, token].join(' ') } })
    }
    return send({ status: 'pending' })
  }
  if (request.headers.authorization === 'Bearer ' + key) {
    if (request.url === '/v1/models') return send({ data: [{ id: 'local' }] })
    if (request.url === '/v1/chat/completions') {
      probes++
      return send({ choices: [{ message: { content: 'ok' } }] })
    }
  }
  response.writeHead(400).end()
})

function checkFiles(stage, { signedIn = false, keyed = false } = {}) {
  let auth = 0, configs = 0
  function scan(folder) {
    for (const item of fs.readdirSync(folder, { withFileTypes: true })) {
      const file = path.join(folder, item.name)
      if (item.isDirectory() && !['hermes-agent', 'tools'].includes(item.name)) scan(file)
      if (!item.isFile()) continue
      const contents = fs.readFileSync(file)
      assert.ok(!contents.includes(email), '인증 오류 원문이 남았다')
      if (contents.includes(token)) {
        assert.ok(file === path.join(hermesHome, 'auth.json'))
        auth++
      }
      if (contents.includes(key)) {
        if (!keyed || !/\/config\.yaml(\.|$)/.test(file)) {
          let relative = path.relative(home, file)
          for (const secret of [key, token, code, email]) relative = relative.replaceAll(secret, '***')
          console.error('허용되지 않은 키 보관 위치', stage, relative)
          assert.fail('키 보관 위치 확인 실패')
        }
        if (item.name === 'config.yaml') configs++
      }
      assert.ok(!contents.includes(code), '사용자 코드가 기록에 남았다')
    }
  }
  scan(path.join(home, '.haven'))
  assert.equal(auth, signedIn ? 1 : 0)
  assert.equal(configs, keyed ? 5 : 0)
}

async function main() {
  assert.match(home, /^\/(private\/)?tmp\/hv-\w{6}$/)
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const base = 'http://127.0.0.1:' + server.address().port
  const env = { ...process.env, MINIMAX_PORTAL_BASE_URL: base, NOUS_PORTAL_BASE_URL: base }
  const options = { home, scriptsDir, env }
  await connect(options)
  const service = signInService(options)
  const login = async (result, provider = id) => {
    mode = result
    const session = await service.signIn(provider)
    assert.ok(session.code === code)
    if (mode === 'cancelled') await session.cancel()
    assert.equal(await session.done, result)
    if (result === 'error') checkFiles('로그인 오류')
    console.log('기기 코드', provider, result)
  }
  for (const result of ['cancelled', 'expired', 'error', 'approved']) await login(result)
  const before = await identify(hermesHome)
  const chosen = await service.choose(id, 'local-test')
  assert.equal(chosen.verified, 'status')
  assert.notEqual(chosen.identity.instance_id, before.instance_id)
  assert.equal((await service.status()).method, 'subscription')
  for (const name of ['', ...profiles]) {
    const query = name ? '?profile=' + name : ''
    const info = await apiRequest(hermesHome, { path: '/api/model/info' + query })
    assert.equal(info.json?.provider, id)
    assert.equal(info.json?.model, 'local-test')
    const list = await apiRequest(hermesHome, { path: '/api/providers/oauth' + query })
    const status = list.json?.providers.find(p => p.id === id)?.status
    assert.ok(status?.logged_in && !!status.inherited === !!name)
  }
  checkFiles('첫 구독', { signedIn: true })
  console.log('재기동 뒤 루트와 프로필 4개 설정·로그인 상속 확인')
  await service.disconnect()
  checkFiles('구독 끊기')
  await login('approved', 'nous')
  assert.ok(fs.existsSync(shared))
  await service.disconnect()
  assert.ok(!fs.existsSync(shared))
  checkFiles('Nous 끊기')
  const form = { baseUrl: base + '/v1', key, model: 'local' }
  assert.deepEqual(await service.keyModels(form), ['local'])
  await service.saveModel(form)
  assert.equal(probes, 1)
  checkFiles('키 연결', { keyed: true })
  await login('approved')
  await service.choose(id, 'local-test')
  checkFiles('키에서 구독 전환', { signedIn: true })
  await service.saveModel(form)
  checkFiles('구독에서 키 전환', { keyed: true })
  // Hermes가 저장했지만 앱은 아직 첫 폴링 전인 순간에 취소한다.
  const slow = signInService({ ...options, request: async (root, request) => {
    const reply = await apiRequest(root, request)
    if (request.path.endsWith('/start')) reply.json.poll_interval = 25
    return reply
  } })
  const attempt = await slow.signIn('nous')
  const connected = async () => (await slow.accounts()).find(card => card.id === 'nous').connected
  for (let i = 0; i < 40 && !await connected(); i++) await new Promise(resolve => setTimeout(resolve, 250))
  assert.ok(await connected() && fs.existsSync(shared))
  assert.equal(await attempt.cancel(), 'cancelled')
  assert.ok(!await connected() && !fs.existsSync(shared))
  checkFiles('승인 취소', { keyed: true })
  await login('approved', 'nous') // 승인 직후 모델 선택 전 제거도 키와 구독을 모두 정리한다.
  assert.ok(fs.existsSync(shared))
  await runScript(path.join(scriptsDir, 'haven-uninstall.sh'), [], { env })
  checkFiles('앱 제거')
  assert.ok(!fs.existsSync(shared))
  console.log('끊기·키 전환·앱 제거 뒤 자격 증명 없음')
}

main().catch(error => {
  console.error('연결 검증 실패', error.code || error.name, error.stack?.split('\n').find(s => s.includes('e2e-signin.js:')))
  process.exitCode = 1
}).finally(() => server.close())
