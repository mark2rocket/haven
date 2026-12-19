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
const homes = [hermesHome, ...profiles.map(name => path.join(hermesHome, 'profiles', name))]
const configFiles = new Set(homes.map(dir => path.join(dir, 'config.yaml')))
const backupDirs = new Set(homes.map(dir => path.join(dir, 'backups/config')))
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

function checkFiles(stage, { signedIn = false, keyed = false, nous = false } = {}) {
  const expected = new Set()
  if (signedIn || nous) expected.add(path.join(hermesHome, 'auth.json'))
  if (nous) expected.add(shared)
  const missing = new Set(keyed ? configFiles : [])
  function fail(reason, file) {
    let relative = path.relative(home, file)
    for (const secret of [key, token, code, email]) relative = relative.replaceAll(secret, '***')
    console.error('파일 검사 실패', stage, reason, relative)
    assert.fail('자격 증명 보관 위치 확인 실패')
  }
  function scan(folder) {
    for (const item of fs.readdirSync(folder, { withFileTypes: true })) {
      const file = path.join(folder, item.name)
      if (item.isDirectory() && !(folder === hermesHome && ['hermes-agent', 'tools'].includes(item.name))) scan(file)
      if (!item.isFile()) continue
      const contents = fs.readFileSync(file)
      if (contents.includes(email)) fail('인증 오류 원문', file)
      if (contents.includes(token) && !expected.delete(file)) fail('토큰 잔류', file)
      if (contents.includes(key)) {
        const backup = backupDirs.has(folder) && item.name.startsWith('config.yaml.')
        if (!keyed || !(missing.delete(file) || backup)) fail('키 잔류', file)
        if ((fs.statSync(file).mode & 0o777) !== 0o600) fail('키 파일 권한', file)
      }
      if (contents.includes(code)) fail('사용자 코드 잔류', file)
    }
  }
  scan(path.join(home, '.haven'))
  for (const file of expected) fail('토큰 누락', file)
  for (const file of missing) fail('키 누락', file)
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
    if (result !== 'approved') checkFiles(result)
    console.log('기기 코드', provider, result)
  }
  for (const result of ['cancelled', 'expired', 'error', 'approved']) await login(result)
  const optionsBeforeChoice = await service.models(id)
  assert.ok(optionsBeforeChoice.length > 0)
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
  const team = await apiRequest(hermesHome, { path: '/api/plugins/haven-marketing/team-models' })
  assert.equal(team.status, 200)
  assert.deepEqual(team.json.models, await service.models(id))
  assert.ok(team.json.models.length > 0)
  assert.ok(Object.values(team.json.bundles).every(bundle => bundle.reason && !bundle.assignments))
  checkFiles('첫 구독', { signedIn: true })
  console.log('재기동 뒤 루트와 프로필 4개 설정·로그인 상속 확인')
  await service.disconnect()
  checkFiles('구독 끊기')
  await login('approved', 'nous')
  assert.ok(fs.existsSync(shared))
  checkFiles('Nous 승인', { nous: true })
  await service.disconnect()
  assert.ok(!fs.existsSync(shared))
  checkFiles('Nous 끊기')
  const form = { baseUrl: base + '/v1', key, model: 'local' }
  assert.deepEqual(await service.keyModels(form), ['local'])
  await service.saveModel(form)
  assert.equal(probes, 1)
  checkFiles('키 연결', { keyed: true })
  await login('approved')
  checkFiles('MiniMax 재승인 직후', { keyed: true, signedIn: true })
  await service.choose(id, 'local-test')
  checkFiles('키에서 구독 전환', { signedIn: true })
  await service.saveModel(form)
  checkFiles('구독에서 키 전환', { keyed: true })
  await service.restart()
  checkFiles('키 재기동', { keyed: true })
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
  checkFiles('제거 직전', { keyed: true, nous: true })
  await runScript(path.join(scriptsDir, 'haven-uninstall.sh'), [], { env })
  checkFiles('앱 제거')
  assert.ok(!fs.existsSync(shared))
  console.log('끊기·키 전환·앱 제거 뒤 자격 증명 없음')
}

main().catch(error => {
  console.error('연결 검증 실패', error.code || error.name, error.stack?.split('\n').find(s => s.includes('e2e-signin.js:')))
  process.exitCode = 1
}).finally(() => server.close())
