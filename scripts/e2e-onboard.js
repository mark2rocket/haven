'use strict'
// 격리한 검증 묶음에서만 main.js 앞에 실행한다. 설치·게이트웨이·공급자 경계에 고정 응답을 둔다.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { setTimeout: delay } = require('node:timers/promises')
const { app, BrowserWindow, Menu, nativeTheme } = require('electron')
const runtime = require('./runtime')
const signin = require('./signin')
const accountsBridge = require('./setup-account')
const createSession = accountsBridge.accountSession
// 메인에서 승인을 확인한 직후, 화면에 그 응답이 도착하기 전에 취소를 누른다.
let holdApproval = false, releaseApproval
accountsBridge.accountSession = (...args) => {
  const session = createSession(...args)
  const request = session.request
  session.request = async (action, data) => {
    const reply = await request(action, data)
    if (action === 'wait' && reply.value === 'approved' && holdApproval) {
      holdApproval = false
      await new Promise(resolve => { releaseApproval = resolve })
    }
    if (action === 'cancel' && releaseApproval) {
      releaseApproval()
      releaseApproval = null
    }
    return reply
  }
  return session
}
const setup = require('./setup-window')
const records = require('./e2e-record')
const out = process.env.HAVEN_DESKTOP_E2E_OUT
const scenario = process.env.HAVEN_DESKTOP_E2E_CASE
const unconfirmed = scenario === 'unconfirmed' || scenario === 'reopen'
const home = process.env.HOME
assert(app.isPackaged && /\/hv-\w{6}$/.test(home) && out === home + '/out')
fs.mkdirSync(out)
// 홈이 먼저 그려지고 계정 알림이 늦게 오는 순서를 재현한다.
let deliverAccount, updateText
if (scenario === 'reopen') {
  require('./shell-config').write(runtime.havenPaths(home), { mode: 'managed' })
  app.on('web-contents-created', (_, web) => {
    const send = web.send.bind(web)
    web.send = (channel, ...args) => {
      if (channel === 'haven:events' && args[0] === 'account-unconfirmed' && !menu) {
        deliverAccount = () => send(channel, ...args)
      } else send(channel, ...args)
    }
  })
}
nativeTheme.themeSource = process.env.HAVEN_DESKTOP_E2E_THEME
const errors = ['expired', 'denied', 'offline', 'error']
let finish, current = { method: 'none' }, mode = 'team', attempts = 0, menu = 0
setTimeout(() => { console.error('시간 초과', scenario); app.exit(1) }, 30000)
const identity = {}
const server = http.createServer((req, res) => {
  const file = path.basename(req.url)
  const type = { html: 'text/html', js: 'text/javascript', css: 'text/css' }[file.split('.').pop()]
  if (!type || !/^haven(-app)?\.(html|js|css)$/.test(file)) return res.writeHead(404).end()
  res.setHeader('Content-Type', type)
  res.end(fs.readFileSync(path.join(process.resourcesPath, 'haven/plugin/dashboard/dist', file)))
})
server.listen(0, '127.0.0.1', () => { identity.api_origin = 'http://127.0.0.1:' + server.address().port })
runtime.connect = async ({ onProgress, attachTo }) => {
  if (scenario === 'fail' && attempts++ < 2) throw Object.assign(Error(), { code: 'script_failed' })
  if (scenario === 'reopen') {
    onProgress('Haven을 새 버전에 맞추는 중')
    onProgress('haven: 설치 단계 profiles')
    const web = BrowserWindow.getAllWindows()[0].webContents
    for (let n = 0; n < 100; n++) {
      updateText = await web.executeJavaScript('document.body.innerText')
      if (updateText.includes('새 버전')) break
      await delay(40)
    }
  } else if (!attachTo) {
    onProgress('haven: 설치 단계 repository')
    onProgress('haven: 설치 단계 profiles')
    await delay(550)
  }
  return { mode: attachTo ? 'attached' : 'installed', identity, hermesHome: attachTo || runtime.havenPaths(home).hermesHome }
}
runtime.runScript = async (script, args) => {
  assert.equal(path.basename(script), 'hermes-sample.sh')
  if (scenario === 'fail' && !args.length) throw Error()
  const { sampleProject } = runtime.havenPaths(home)
  if (args.length) return fs.writeFileSync(path.join(home, 'skipped'), '')
  fs.mkdirSync(sampleProject, { recursive: true })
  fs.writeFileSync(path.join(sampleProject, 'project.json'), '{"sample":true}')
}
require('./ui-bridge').watchEvents = () => () => {}
require('./gateway-attach').apiRequest = async (_, { path: route, body }) => {
  if (body?.team_mode) mode = body.team_mode
  const db = {
    settings: { team_mode: mode },
    enums: { enums: { non_gate_artifact_type: [] }, labels: {} },
    health: { ok: true, version: '0.1.0', hermes: { version: '1.0.2' } },
    projects: { projects: [] },
  }
  return { status: 200, json: db[path.basename(route)] }
}
const checkFolders = scenario === 'attach' && require('./e2e-onboard-folders')(home)
const create = signin.signInService
signin.signInService = opts => {
  if (unconfirmed) return create({
    ...opts,
    run: async () => [JSON.stringify({ method: 'subscription', provider: 'nous', model: 'local' })],
    request: async () => {
      if (menu === 2) return { status: 200, json: { providers: [
        { id: 'nous', flow: 'device_code', status: { logged_in: true } },
      ] } }
      if (scenario === 'reopen') return { status: 200, json: { providers: [] } }
      if (nativeTheme.shouldUseDarkColors) await delay(31000)
      return { status: 503 }
    },
  })
  const { keyPresets, accounts } = create({ ...opts, request: async () => ({ status: 200,
    json: { providers: ['openai-codex', 'nous', 'xai-oauth', 'minimax-oauth'].map(id => ({ id, flow: 'device_code' })) },
  }) })
  return {
    keyPresets, accounts,
    status: async () => current,
    signIn: async () => ({ code: 'DEMO-ONLY', done: new Promise(resolve => { finish = resolve }),
      cancel: async () => { finish('cancelled'); return 'cancelled' } }),
    openVerification: async () => {},
    recommended: async () => 'gpt-5',
    models: async () => ['gpt-5', 'mini'],
    // 메뉴에서 다시 열 때 팀원별 배정이 있는 경우다. 처음 연결에서는 묻지 않는다.
    overrides: async () => true,
    choose: async (id, model) => {
      const { name } = (await accounts()).find(item => item.id === id)
      current = { method: 'subscription', model, provider: id, name, account: 'm•••@example.invalid', verified: 'status' }
      return { identity, verified: id === 'minimax-oauth' ? 'status' : 'call' }
    },
    disconnect: async () => { current = { method: 'none' }; return identity },
    keyModels: async () => ['demo-model'],
    saveModel: async ({ preset, model, key }) => {
      assert(preset === 'anthropic' && model === 'demo-model' && key === 'demo')
      if (scenario === 'key-errors' && attempts < 2) {
        const error = new runtime.RuntimeError('script_failed', '시험 실패')
        error.kind = attempts++ === 0 ? 'auth' : 'network'
        throw error
      }
      current = { method: 'key', model, name: keyPresets[0].name }
    },
    restart: async () => identity,
  }
}

async function drive(phase, web) {
  if (!web.debugger.isAttached()) {
    web.debugger.attach()
    await web.debugger.sendCommand('Emulation.setFocusEmulationEnabled', { enabled: true })
  }
  const read = script => web.executeJavaScript(script)
  async function until(script) {
    for (let n = 0; n < 100; n++) {
      if (await read(script)) return
      await delay(40)
    }
    throw Error('화면 대기 실패 ' + script)
  }
  const visible = id => until(`(() => {const e = document.getElementById('${id}'); return e?.getClientRects().length && !e.disabled})()`)
  async function key(keyCode) {
    web.sendInputEvent({ type: 'keyDown', keyCode })
    web.sendInputEvent({ type: 'keyUp', keyCode })
    await delay(40)
  }
  async function tabTo(condition) {
    for (let n = 0; n < 25; n++) {
      if (await read(condition)) return
      await key('Tab')
    }
    console.error('키보드로 도달하지 못했습니다', condition)
    throw Error()
  }
  async function checkPrimaryContrast() {
    const point = await read(`(() => {
      const el = document.activeElement
      if (!el.matches('.primary, .hv-primary')) return null
      const box = el.getBoundingClientRect()
      return { x: Math.round(box.x + box.width / 2), y: Math.round(box.y + box.height / 2) }
    })()`)
    if (!point) return
    function luminance(rgb) {
      const [r, g, b] = rgb.match(/\d+/g).map(value => {
        const n = Number(value) / 255
        return n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4
      })
      return r * 0.2126 + g * 0.7152 + b * 0.0722
    }
    web.sendInputEvent({ type: 'mouseMove', ...point })
    await until("document.activeElement.matches(':hover')")
    await delay(220)
    const [label, fg, bg] = await read(`(() => {
      const el = document.activeElement
      const style = getComputedStyle(el)
      return [el.textContent, style.color, style.backgroundColor]
    })()`)
    web.sendInputEvent({ type: 'mouseMove', x: 1, y: 1 })
    const [lo, hi] = [fg, bg].map(luminance).sort((a, b) => a - b)
    const ratio = (hi + 0.05) / (lo + 0.05)
    console.log('마우스 올림 대비', label, ratio.toFixed(3))
    assert(ratio >= 4.5)
  }
  async function press(id) {
    await visible(id)
    await tabTo(`document.activeElement.id === '${id}'`)
    await checkPrimaryContrast()
    await key('Space')
  }
  if (phase === 'team') {
    await tabTo("document.activeElement.textContent === '계속'")
    await checkPrimaryContrast()
    return key('Space')
  }
  if (phase === 'complete') {
    const text = await read('document.body.innerText')
    const expected = { unconfirmed: 'Nous Portal · 로그인 확인 불가', login: 'ChatGPT · 연결됨', key: 'Anthropic (Claude) API 키 · 연결됨',
      fail: '연결 안 됨 · 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 연결' }
    assert(text.includes(expected[scenario === 'key-errors' ? 'key' : scenario]))
    assert(text.includes(scenario === 'fail' ? '준비되지 않음' : '준비됨'))
    await tabTo("document.activeElement.type === 'checkbox'")
    await key('Space')
    await tabTo("document.activeElement.textContent === 'Haven 시작'")
    await checkPrimaryContrast()
    return key('Space')
  }
  async function snap(name) {
    await delay(200)
    const text = await read('document.body.innerText')
    assert(!/openai-codex|device_code|managed|haven-cmo|\/Users\/|\/hv-|[0-9a-f]{40}/i.test(text))
    assert(await read('document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight <= innerHeight'))
    fs.writeFileSync(path.join(out, name + '.png'), (await web.capturePage()).toPNG())
  }
  if (phase === 'choose') {
    await visible('start-managed')
    await snap('1-start')
    return press(scenario === 'attach' ? 'start-attach' : 'start-managed')
  }
  if (phase === 'failed') {
    await visible('retry')
    await snap('E-prepare')
    return press(attempts === 1 ? 'back' : 'retry')
  }
  if (unconfirmed && menu) {
    await visible('recheck')
    assert(!/연결됨|로그인이 확인됐습니다|연결을 끊을 수/.test(await read('document.body.innerText')))
    await snap('unconfirmed')
    menu = 2
    await press('recheck')
    await visible('disconnect')
    assert((await read('document.body.innerText')).includes('로그인이 확인됐습니다'))
    await press('continue')
    menu = 3
    return
  }
  if (menu) {
    await visible('disconnect')
    if (menu === 2) {
      await press('disconnect')
      await press('keep')
      await press('disconnect')
      return press('remove')
    }
    // 메뉴에서 기본 모델이나 계정을 바꾸면 팀원별로 고른 모델을 덮어쓴다는 것을 먼저 알린다.
    const notice = "document.getElementById('notice').textContent"
    await press('change')
    await visible('choices')
    await until(notice + ".endsWith('에이전트별로 고른 모델이 모두 이 모델로 바뀝니다.')")
    await snap('5b-overwrite')
    await press('return')
    await press('switch')
    await until(notice + ".endsWith('에이전트별로 고른 모델이 모두 새 계정의 기본 모델로 바뀝니다.')")
    await press('nous')
    await visible('copy')
    finish('approved')
    return press('continue')
  }
  if (scenario === 'key-errors' && attempts) {
    const hint = attempts === 1 ? 'API 키' : '네트워크'
    await until(`document.getElementById('status').textContent.includes('${hint}')`)
    assert(await read("document.getElementById('model-key').value === ''"))
    await snap(attempts === 1 ? 'key-refused' : 'key-network')
  } else {
    await visible('openai-codex')
    await snap('3-account')
    if (scenario === 'fail') return press('model-later')
    if (scenario === 'key' || scenario === 'key-errors') {
      await press('use-key')
      await snap('3b-api-key')
    }
  }
  if (scenario === 'key' || scenario === 'key-errors') {
    await tabTo("document.activeElement.id === 'model-key'")
    await web.insertText('demo')
    await press('model-save')
    await visible('key-models')
    return press('model-save')
  }
  await press('openai-codex')
  await visible('copy')
  await press('cancel')
  await press('openai-codex')
  for (const error of errors) {
    await visible('copy')
    finish(error)
    await visible('again')
    await snap('E-' + error)
    await press('again')
  }
  await visible('copy')
  await snap('4-login')
  finish('approved')
  await visible('continue')
  await snap('5-connected')
  await press('switch')
  await press('openai-codex')
  await visible('copy')
  holdApproval = true
  finish('approved')
  for (let n = 0; n < 100 && !releaseApproval; n++) await delay(20)
  assert(releaseApproval)
  await press('cancel')
  await visible('continue')
  await press('change')
  await press('return')
  assert(await read("document.getElementById('continue').textContent === '계속' && document.getElementById('disconnect').hidden"))
  await press('change')
  await visible('choices')
  // 처음 연결에서는 팀원별 배정을 묻지 않으므로 덮어쓰기 안내가 없다.
  assert(!(await read('document.body.innerText')).includes('에이전트별로 고른'))
  await tabTo("document.activeElement.id === 'choices'")
  await web.debugger.sendCommand('Input.dispatchKeyEvent', { type: 'char', text: 'm' })
  await press('apply')
  await visible('continue')
  assert.equal(current.model, 'mini')
  await press('continue')
}
const setupUi = setup.setupUi
setup.setupUi = opts => setupUi({ ...opts, drive })
const record = records.recordE2e
records.recordE2e = async opts => {
  if (scenario === 'reopen') {
    const status = () => opts.window.webContents.executeJavaScript("document.querySelector('.hv-status')?.textContent")
    for (let n = 0; n < 100 && (!deliverAccount || !await status()); n++) await delay(40)
    assert.match(updateText, /새 버전/)
    assert.doesNotMatch(updateText, /1 \/ 4|작업 엔진 설치|준비 시작/)
    assert.match(await status(), /확인 중/)
    deliverAccount()
  }
  const ok = await record({ ...opts, drive })
  const header = await opts.window.webContents.executeJavaScript("document.querySelector('.hv-bar').innerText")
  assert.doesNotMatch(header, /Managed|Attached/)
  assert.equal(header.includes('기존 Hermes에 연결'), scenario === 'attach')
  if (unconfirmed) {
    const status = () => opts.window.webContents.executeJavaScript("document.querySelector('.hv-status').textContent")
    assert.match(await status(), /로그인 확인 불가/)
    const state = () => opts.window.webContents.executeJavaScript("document.querySelector('.hv-status').dataset.state")
    assert.equal(await state(), 'error')
    assert(await opts.window.webContents.executeJavaScript(`(() => {
      const el = document.querySelector('.hv-status[role=status]')
      return el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) &&
        el.offsetWidth > 0 && el.offsetHeight > 0 && el.getBoundingClientRect().bottom <= innerHeight
    })()`))
    assert.doesNotMatch(await status(), /연결됨/)
    menu = 1
    const windows = BrowserWindow.getAllWindows().length
    Menu.getApplicationMenu().getMenuItemById('account').click()
    for (let n = 0; n < 250 && BrowserWindow.getAllWindows().length > windows; n++) await delay(40)
    assert.equal(menu, 3)
    assert.equal(BrowserWindow.getAllWindows().length, windows)
    assert.equal(await state(), 'ok')
    assert.equal(await status(), '')
    assert(await opts.window.webContents.executeJavaScript(
      "document.querySelector('.hv-status[role=status]').checkVisibility({ visibilityProperty: true })"))
    fs.writeFileSync(path.join(out, 'passed'), '')
    return true
  }
  assert(ok)
  if (checkFolders) await checkFolders(opts.window.webContents)
  if (scenario === 'attach') assert(!Menu.getApplicationMenu().getMenuItemById('account'))
  if (scenario === 'login') {
    assert.equal(current.provider, 'openai-codex')
    const item = Menu.getApplicationMenu().getMenuItemById('account')
    assert.equal(item.label, 'AI 계정')
    for (menu = 1; menu <= 2; menu++) {
      const windows = BrowserWindow.getAllWindows().length
      item.click()
      for (let n = 0; n < 150 && BrowserWindow.getAllWindows().length > windows; n++) await delay(50)
      assert.equal(BrowserWindow.getAllWindows().length, windows)
      assert.equal(current.method, menu === 1 ? 'subscription' : 'none')
      if (menu === 1) assert.equal(current.provider, 'nous')
    }
  }
  if (scenario === 'key') assert.equal(current.method, 'key')
  if (scenario === 'key-errors') assert.equal(attempts, 2)
  if (scenario === 'fail') assert.equal(fs.existsSync(path.join(home, 'skipped')), process.env.HAVEN_DESKTOP_E2E_SAMPLE === 'skip')
  fs.writeFileSync(path.join(out, 'passed'), '')
  return ok
}
require('./main')
