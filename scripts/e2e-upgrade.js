'use strict'
// 이전 태그의 설치가 끝난 뒤 같은 격리 HOME에서 실행한다. 파일 내용은 출력하지 않는다.
const assert = require('node:assert/strict')
const { execFile } = require('node:child_process')
const { randomUUID, createHash } = require('node:crypto')
const { once } = require('node:events')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { isDeepStrictEqual, promisify } = require('node:util')
const run = promisify(execFile)
const { identify, apiRequest } = require('../desktop/src/gateway-attach')
const { signInService } = require('../desktop/src/signin')

const [tag, app] = process.argv.slice(2)
const home = process.env.HOME
assert.match(home, /^\/(private\/)?tmp\/hv-\w{6}$/)
assert.equal(fs.realpathSync(home), home)
const old = path.join(home, 'old')
const keyed = tag === 'v0.1.0'
const paths = require(old + '/desktop/src/runtime').havenPaths(home)
const { havenHome, hermesHome } = paths
const scriptsDir = old + '/scripts'
const homes = [hermesHome, ...['cmo', 'content', 'performance', 'researcher'].map(id => hermesHome + '/profiles/haven-' + id)]
const id = 'minimax-oauth'
const token = randomUUID(), code = randomUUID().slice(0, 8), key = randomUUID()
let probed = false
const server = http.createServer(async (req, res) => {
  const chunks = []
  for await (const chunk of req) chunks.push(chunk)
  const form = new URLSearchParams(Buffer.concat(chunks).toString())
  const send = data => {
    res.setHeader('Content-Type', 'application/json')
    res.end(JSON.stringify(data))
  }
  if (req.url === '/v1/chat/completions' && req.headers.authorization === 'Bearer ' + key) {
    probed = true
    return send({ choices: [{ message: { content: 'ok' } }] })
  }
  if (req.url === '/oauth/code') return send({ state: form.get('state'), user_code: code,
    verification_uri: 'https://api.minimax.io/oauth/verify', expired_in: 60, interval: 2000 })
  if (req.url === '/oauth/token' && form.get('user_code') === code) {
    return send({ status: 'success', access_token: token, refresh_token: token, expired_in: 7200 })
  }
  res.writeHead(400).end()
})

const read = file => fs.readFileSync(file, 'utf8')
const hash = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex')
const mark = plugin => read(plugin + '/.haven-plugin-build')
function snapshot(plugin, hasKey) {
  const files = {}
  function collect(file) {
    const stat = fs.lstatSync(file)
    if (stat.isDirectory()) {
      for (const name of fs.readdirSync(file)) collect(path.join(file, name))
    } else {
      assert(stat.isFile())
      files[path.relative(havenHome, file)] = hash(file)
    }
  }
  for (const file of ['workspaces', 'sample.json', 'config/settings.json', 'app/shell.json']) collect(havenHome + '/' + file)
  for (const slug of ['upgrade', 'sample']) assert(files['workspaces/' + slug + '/project.json'])
  for (const dir of homes) {
    const config = dir + '/config.yaml'
    assert.equal(fs.statSync(config).mode & 0o777, 0o600)
    assert.equal(read(config).includes(key), hasKey)
    assert.equal(read(dir + '/.managed'), 'haven\n')
    assert.equal(fs.realpathSync(dir + '/plugins/haven-marketing'), havenHome + '/plugin')
    collect(config)
  }
  const installed = havenHome + '/plugin'
  assert(mark(installed) === mark(plugin))
  for (const name of fs.readdirSync(plugin, { recursive: true })) {
    if (fs.statSync(path.join(plugin, name)).isFile()) {
      assert(hash(path.join(plugin, name)) === hash(path.join(installed, name)), '묶음과 다른 파일 ' + name)
    }
  }
  if (!hasKey) assert(read(hermesHome + '/auth.json').includes(token))
  return files
}

async function checkSubscription() {
  const service = signInService({ home, scriptsDir: path.resolve(__dirname), env: process.env })
  const current = await service.status()
  assert(current.provider === id && current.verified === 'status' && current.model)
  for (const dir of homes) {
    const query = dir === hermesHome ? '' : '?profile=' + path.basename(dir)
    const get = async route => (await apiRequest(hermesHome, { path: route + query })).json
    const info = await get('/api/model/info')
    assert(info.provider === id && info.model === current.model)
    const status = (await get('/api/providers/oauth')).providers.find(p => p.id === id)?.status
    assert(status?.logged_in && !!status.inherited === !!query)
    const backups = path.join(dir, 'backups/config')
    if (fs.existsSync(backups)) {
      for (const name of fs.readdirSync(backups).filter(name => name.startsWith('config.yaml.'))) {
        assert(!read(path.join(backups, name)).includes(key))
      }
    }
  }
}

async function main() {
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const base = 'http://127.0.0.1:' + server.address().port
  const env = { ...process.env, MINIMAX_PORTAL_BASE_URL: base, HTTP_PROXY: 'http://127.0.0.1:1',
    HTTPS_PROXY: 'http://127.0.0.1:1', NO_PROXY: 'localhost,127.0.0.1' }
  const script = (name, extra) => run(scriptsDir + '/hermes-' + name + '.sh', [], { env: { ...env, ...extra } })
  await script('sample')
  if (keyed) {
    await script('model', { HAVEN_MODEL_BASE_URL: base + '/v1', HAVEN_MODEL_NAME: 'local', HAVEN_MODEL_API_KEY: key })
    assert(probed)
  }
  await script('start')
  if (!keyed) {
    const service = require(old + '/desktop/src/signin').signInService({ home, scriptsDir, env })
    const session = await service.signIn(id)
    assert.equal(await session.done, 'approved')
    await service.choose(id, 'local-test')
    await checkSubscription()
  }
  const api = async (method, route, body) => {
    const response = await require(old + '/desktop/src/gateway-attach').apiRequest(hermesHome,
      { path: '/api/plugins/haven-marketing' + route, method, body })
    assert(response.status >= 200 && response.status < 300)
    return response.json
  }
  await api('POST', '/projects', { slug: 'upgrade', name: '업그레이드 검증' })
  const roster = havenHome + '/config/roster.yaml'
  const names = async () => (await api('GET', '/agents')).agents.map(agent => agent.name)
  let rosterHash
  if (tag === 'v0.2.0') {
    await api('POST', '/agents/researcher/clone', { id: 'analyst', name: '시장 분석가' })
    assert.deepEqual(await names(), ['CMO', '리서처', '퍼포먼스', '콘텐츠', '시장 분석가'])
    rosterHash = hash(roster)
  }
  await api('PUT', '/settings', { team_mode: 'solo' })
  const shell = require(old + '/desktop/src/shell-config')
  shell.write(paths, { mode: 'managed', modelLater: false })
  shell.writeUpdates(paths, { enabled: false })
  const bundled = app + '/Contents/Resources/haven/plugin'
  assert(mark(old + '/plugin') !== mark(bundled))
  const before = snapshot(old + '/plugin', keyed)
  // 에이전트 소개 글: 하나는 사용자가 고쳤고 나머지는 Hermes 기본 글 그대로다.
  const soul = id => hermesHome + '/profiles/haven-' + id + '/SOUL.md'
  const hermesText = read(path.resolve(__dirname, '../plugin/tests/fixtures/hermes-default-soul.md'))
  for (const agent of ['cmo', 'content', 'performance', 'researcher']) assert.equal(read(soul(agent)), hermesText)
  const edited = '내가 고친 소개 글\r\n끝줄에 줄바꿈 없음'
  fs.writeFileSync(soul('performance'), edited)
  const state = () => JSON.parse(read(havenHome + '/state.json'))
  const record = state()
  const original = await identify(hermesHome)
  console.log(tag, '이전 설치·계정·프로젝트·샘플 준비 완료')
  async function launch(name, mode) {
    const out = home + '/' + name
    await run(app + '/Contents/MacOS/Haven', ['--no-sandbox'], {
      env: { ...env, HAVEN_DESKTOP_E2E_OUT: out }, timeout: 180000,
    })
    const result = JSON.parse(read(out + '/result.json'))
    assert(result.packaged && result.mode === mode && result.choice === 'managed')
    assert(result.page.ready && result.page.state === 'ok')
    assert.deepEqual(result.setup_phases, ['working'])
    console.log(name, mode, result.page.status)
  }
  await launch('upgrade', 'updated')
  const updated = await identify(hermesHome)
  assert(updated.instance_id !== original.instance_id)
  assert.deepEqual(snapshot(bundled, keyed), before)
  if (rosterHash) {
    assert.deepEqual(await names(), ['CMO 에이전트', '리서치 에이전트', '퍼포먼스 에이전트', '콘텐츠 에이전트', '시장 분석가'])
    assert.equal(hash(roster), rosterHash)
    console.log('기존 로스터 원본과 복제한 이름 보존, 기본 표시 이름 4개 확인')
  }
  // 모델 연결로 설치 이후 설정이 바뀌면 제거 시 원본 전체 복원을 막는 표시만 바뀐다.
  assert.match(record.root_config.after_sha256, /^[a-f0-9]{64}$/)
  record.root_config.after_sha256 = null
  assert(isDeepStrictEqual(state(), record), '설치 기록에 예상 밖 변경')
  assert.equal((await api('GET', '/settings')).team_mode, 'solo')
  console.log('설정 5개·잠금·설치 기록·플러그인·작업 자료·게이트웨이 확인')
  for (const [agent, name] of [['cmo', 'CMO'], ['content', '콘텐츠'], ['researcher', '리서치']]) {
    assert(read(soul(agent)).startsWith('너는 Haven의 ' + name + ' 에이전트다.'))
  }
  assert.equal(read(soul('performance')), edited)
  assert.equal(read(hermesHome + '/SOUL.md'), hermesText)
  assert(!fs.existsSync(havenHome + '/config/agent-instructions') && !fs.existsSync(havenHome + '/agent-deliveries'))
  console.log('기본 글이던 에이전트는 Haven 소개 글, 고친 글과 루트 SOUL.md는 그대로')
  // 저장한 지침은 다음 업데이트 뒤에도 그대로다. 설치된 묶음 표시를 옛 것으로 되돌려 앱이 다시 업데이트하게 한다.
  const kept = () => ['cmo', 'performance'].flatMap(agent => [read(soul(agent)), read(havenHome + '/agent-deliveries/' + agent + '.json'),
    read(havenHome + '/config/agent-instructions/' + agent + '.json')])
  for (const agent of ['cmo', 'performance']) {
    const saved = await api('PUT', '/agents/' + agent + '/instructions', { personality: '존댓말', rules: '국내 3곳', base_revision: 0 })
    assert.equal(saved.delivery.status, 'delivered')
  }
  assert(read(soul('performance')).startsWith(edited))
  const instructions = kept()
  fs.writeFileSync(havenHome + '/plugin/.haven-plugin-build', mark(old + '/plugin'))
  await launch('again', 'updated')
  const latest = await identify(hermesHome)
  assert.deepEqual(kept(), instructions)
  assert.equal((await api('GET', '/agents/performance/instructions')).delivery.status, 'delivered')
  assert.deepEqual(snapshot(bundled, keyed), before)
  console.log('저장한 지침·판 기록·전달한 구획이 다음 업데이트 뒤에도 그대로')
  if (keyed) {
    const service = signInService({ home, scriptsDir: path.resolve(__dirname), env })
    assert.equal((await service.status()).method, 'key')
    await launch('switch', 'attached')
    assert((await identify(hermesHome)).instance_id !== latest.instance_id)
    const switched = snapshot(bundled, false)
    for (const [file, digest] of Object.entries(before)) {
      if (!file.endsWith('/config.yaml')) assert.equal(switched[file], digest, file)
    }
  }
  await checkSubscription()
  console.log('구독과 프로필 4개 상속 확인')
}

main().catch(error => {
  console.error('업그레이드 검증 실패', error.code || error.name,
    error.stack?.split('\n').find(line => line.includes('e2e-upgrade.js:')))
  process.exitCode = 1
}).finally(() => server.close())
