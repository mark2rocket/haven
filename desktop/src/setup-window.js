'use strict'
// 준비 화면(setup.html) 창 하나와 그 상태. 화면이 누른 것은 act 로 온다. 검증 실행(e2eOut)에서는 사람 대신 환경 변수의 값대로
// 화면의 버튼과 입력 칸을 실제로 누른다: 눌린 것은 사람이 누른 것과 같은 길(화면 → 다리 → onAct)로 온다.
// setup-flow.js 가 부르는 ui 를 만든다.

const fs = require('node:fs')
const path = require('node:path')
const { BrowserWindow, ipcMain, shell, net } = require('electron')
const { accountSession } = require('./setup-account')

const LOG_LINES = 400

function setupUi({ home, e2eOut, log, drive, menu = false }) {
  const state = { phase: 'working', line: '', log: [], roles: Object.values(require('./agent-names.json')) }
  const phases = []
  let window = null
  let answer = null
  let captured = false
  let session
  let closed = false
  const valid = event => !closed && window && !window.isDestroyed() && event.senderFrame === window.webContents.mainFrame
  ipcMain.handle('haven-setup:account', (event, action, data) => {
    if (!valid(event) || state.phase !== 'model' || !answer || !session) return { failure: 'error' }
    return session.request(action, data)
  })

  const push = () => {
    if (window && !window.isDestroyed()) window.webContents.send('haven-setup:state', state)
  }
  const show = (changes) => {
    Object.assign(state, { error: '', modelError: '', sampleError: '' }, changes)
    if (phases[phases.length - 1] !== state.phase) phases.push(state.phase)
    push()
  }
  const asked = () => new Promise(resolve => { answer = resolve })
  const onAct = (event, act) => {
    if (!valid(event)) return
    if (answer) {
      const resolve = answer
      answer = null
      resolve(act)
    }
  }
  const onReady = (event) => {
    if (window && event.sender === window.webContents) push()
  }
  ipcMain.on('haven-setup:act', onAct)
  ipcMain.on('haven-setup:ready', onReady)

  // 검증 실행: 화면의 컨트롤을 차례로 다룬다. [id] 는 누르기, [id, 값] 은 입력.
  const operate = (steps) =>
    window.webContents.executeJavaScript(`(async () => {
      for (const [id, value] of ${JSON.stringify(steps)}) {
        const until = Date.now() + 5000
        let el
        while (!(el = document.getElementById(id)) || !el.getClientRects().length || el.disabled) {
          if (Date.now() > until) throw new Error('준비 화면에 보이지 않는다: ' + id)
          await new Promise((resolve) => setTimeout(resolve, 50))
        }
        if (value === null || value === undefined) el.click()
        else { el.value = value; el.dispatchEvent(new Event('input', { bubbles: true })) }
      }
    })()`)

  async function snap(name) {
    await new Promise((resolve) => setTimeout(resolve, 300))
    if (!window || window.isDestroyed()) return
    fs.mkdirSync(e2eOut, { recursive: true })
    fs.writeFileSync(path.join(e2eOut, name), (await window.webContents.capturePage()).toPNG())
  }
  async function capture() {
    if (!e2eOut || captured || !window) return
    captured = true
    await snap('setup.png')
  }

  return {
    phases,
    async open() {
      window = new BrowserWindow({
        width: 620,
        height: 680,
        show: !e2eOut,
        title: 'Haven',
        webPreferences: {
          preload: path.join(__dirname, 'setup-preload.js'),
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
          offscreen: Boolean(e2eOut),
        },
      })
      window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
      window.webContents.on('will-navigate', (event) => event.preventDefault())
      // 코드 승인과 닫기가 겹쳐도 정리가 끝날 때까지 마지막 창을 유지한다.
      window.on('close', async event => {
        if (!session) return
        event.preventDefault()
        if (closed) return
        closed = true
        await session.close()
        answer?.({ kind: 'finish' })
        window?.destroy()
      })
      await window.loadFile(path.join(__dirname, 'setup.html'))
    },
    close() {
      ipcMain.removeHandler('haven-setup:account')
      ipcMain.removeListener('haven-setup:act', onAct)
      ipcMain.removeListener('haven-setup:ready', onReady)
      if (window && !window.isDestroyed()) window.destroy()
      window = null
    },
    working(line, stage, attach = false) {
      show({ phase: 'working', line, stage, attach, updating: false })
      void capture()
    },
    progress(line) {
      line = line.replaceAll(home, '~')
      log(line)
      state.log = [...state.log, line].slice(-LOG_LINES)
      if (line === 'Haven을 새 버전에 맞추는 중') {
        state.updating = true
        state.line = '전용 작업 엔진을 다시 시작합니다.'
      } else if (state.updating) {
        if (line === 'Haven 플러그인을 바꾸는 중' || line === 'Hermes를 시작하는 중') state.line = line
      } else if (line === 'Hermes를 설치하는 중' || line.startsWith('haven: 설치 단계 ')) {
        state.stage = line.endsWith(' profiles') ? 1 : 0
      }
      push()
    },
    async choose(existingHermes) {
      show({ phase: 'choose', line: '', attach: false, existingHermes: Boolean(existingHermes) })
      for (;;) {
        const waiting = asked()
        if (drive) await drive('choose', window.webContents)
        else if (e2eOut) await operate([[process.env.HAVEN_DESKTOP_E2E_CHOICE === 'attach' ? 'start-attach' : 'start-managed']])
        const act = await waiting
        if (act.kind === 'choose') return act.mode === 'attach' ? 'attach' : 'managed'
      }
    },
    async failed(message, error) {
      show({ phase: 'failed', line: '', error: message })
      if (drive) {
        const waiting = asked()
        await drive('failed', window.webContents)
        return (await waiting).kind
      }
      if (e2eOut) throw error // 검증 실행은 다시 시도하지 않고 원인을 결과에 남긴다
      for (;;) {
        const act = await asked()
        if (act.kind === 'retry' || act.kind === 'back') return act.kind
      }
    },
    async sampleFailed(reason) {
      show({ phase: 'sample', noSample: true, line: '', sampleError: reason })
      for (;;) {
        const waiting = asked()
        if (e2eOut) {
          await snap('sample-failed.png')
          await operate([[process.env.HAVEN_DESKTOP_E2E_SAMPLE === 'skip' ? 'sample-skip' : 'sample-later']])
        }
        const act = await waiting
        if (act.kind === 'sample-later') return 'later'
        if (act.kind === 'sample-skip') return 'skip'
      }
    },
    async model(error, accounts) {
      session ??= accountSession(accounts, url => shell.openExternal(url), () => !net.isOnline())
      const current = await accounts.status().catch(() => null)
      if (closed) return session.result()
      const presets = accounts.keyPresets.map(({ id, name }) => ({ id, name }))
      show({ phase: 'model', menu, modelError: error, presets, current })
      if (e2eOut && error && !drive) throw new Error(error)
      const waiting = asked()
      if (drive) await drive('model', window.webContents)
      else if (e2eOut) {
        const baseUrl = process.env.HAVEN_DESKTOP_E2E_MODEL_URL
        const form = [['use-key'], ['custom'], ['model-url', baseUrl], ['model-name', process.env.HAVEN_DESKTOP_E2E_MODEL_NAME || ''],
          ['model-key', process.env.HAVEN_MODEL_API_KEY || ''], ['model-save']]
        await operate(baseUrl ? form : [['model-later']])
      }
      const act = await waiting
      if (act.kind === 'model') {
        const { preset, baseUrl, model, key } = act
        return { preset, baseUrl, model, key }
      }
      return session.result()
    },
  }
}

module.exports = { setupUi }
