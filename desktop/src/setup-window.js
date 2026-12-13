'use strict'
// 준비 화면(setup.html) 창 하나와 그 상태. 화면이 누른 것은 act 로 온다. 검증 실행(e2eOut)에서는 사람 대신 환경 변수의 값대로
// 화면의 버튼과 입력 칸을 실제로 누른다: 눌린 것은 사람이 누른 것과 같은 길(화면 → 다리 → onAct)로 온다.
// setup-flow.js 가 부르는 ui 를 만든다.

const fs = require('node:fs')
const path = require('node:path')
const { BrowserWindow, ipcMain } = require('electron')

const autostart = require('./autostart')

const LOG_LINES = 400

function setupUi({ home, e2eOut, canAutostart, setAutostart, log }) {
  const state = { phase: 'working', line: '', log: [], canAutostart, autostart: autostart.enabled(home) }
  const phases = []
  let window = null
  let answer = null
  let captured = false

  const push = () => {
    if (window && !window.isDestroyed()) window.webContents.send('haven-setup:state', state)
  }
  const show = (changes) => {
    Object.assign(state, { error: '', modelError: '', sampleError: '', busy: false }, changes)
    if (phases[phases.length - 1] !== state.phase) phases.push(state.phase)
    push()
  }
  const asked = () => new Promise((resolve) => (answer = resolve))
  const onAct = (event, act) => {
    if (!window || event.sender !== window.webContents) return
    if (act.kind === 'autostart') {
      setAutostart(act.on)
      state.autostart = autostart.enabled(home)
      return push()
    }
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

  // 검증 실행: 화면의 컨트롤을 차례로 다룬다. [id] 는 누르기, [id, 값] 은 입력, [id, true|false] 는 체크 상자를 그 상태로.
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
        else if (typeof value === 'boolean') { if (el.checked !== value) el.click() }
        else { el.value = value; el.dispatchEvent(new Event('input', { bubbles: true })) }
      }
    })()`)

  async function snap(name) {
    await new Promise((resolve) => setTimeout(resolve, 300))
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
        width: 720,
        height: 560,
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
      await window.loadFile(path.join(__dirname, 'setup.html'))
      const wanted = e2eOut && canAutostart && process.env.HAVEN_DESKTOP_E2E_AUTOSTART
      if (wanted) {
        await operate([['autostart', wanted === 'on']])
        for (let waited = 0; autostart.enabled(home) !== (wanted === 'on'); waited += 50) {
          if (waited > 3000) throw new Error('로그인 자동 시작이 화면에서 바뀌지 않았다')
          await new Promise((resolve) => setTimeout(resolve, 50))
        }
      }
    },
    close() {
      ipcMain.removeListener('haven-setup:act', onAct)
      ipcMain.removeListener('haven-setup:ready', onReady)
      if (window && !window.isDestroyed()) window.destroy()
      window = null
    },
    working(line) {
      show({ phase: 'working', line })
      void capture()
    },
    progress(line) {
      log(line)
      state.log = [...state.log, line].slice(-LOG_LINES)
      if (state.phase === 'working') state.line = line.split('\n')[0].slice(0, 200)
      push()
    },
    async choose(existingHermes) {
      show({ phase: 'choose', line: '', existingHermes })
      for (;;) {
        const waiting = asked()
        if (e2eOut) await operate([[process.env.HAVEN_DESKTOP_E2E_CHOICE === 'attach' ? 'start-attach' : 'start-managed']])
        const act = await waiting
        if (act.kind === 'choose') return act.mode === 'attach' ? 'attach' : 'managed'
      }
    },
    async failed(message, error) {
      show({ phase: 'failed', line: '', error: message })
      if (e2eOut) throw error // 검증 실행은 다시 시도하지 않고 원인을 결과에 남긴다
      for (;;) {
        const act = await asked()
        if (act.kind === 'retry' || act.kind === 'back') return act.kind
      }
    },
    async sampleFailed(reason) {
      show({ phase: 'sample', line: '', sampleError: reason })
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
    async model(error) {
      show({ phase: 'model', line: '', modelError: error })
      if (e2eOut && error) throw new Error(error) // 검증 실행은 다시 넣지 않고 원인을 결과에 남긴다
      for (;;) {
        const waiting = asked()
        if (e2eOut) {
          const baseUrl = process.env.HAVEN_DESKTOP_E2E_MODEL_URL
          const form = [['model-url', baseUrl], ['model-name', process.env.HAVEN_DESKTOP_E2E_MODEL_NAME || ''],
            ['model-key', process.env.HAVEN_MODEL_API_KEY || ''], ['model-save']]
          await operate(baseUrl ? form : [['model-later']])
        }
        const act = await waiting
        if (act.kind === 'model-later') return null
        if (act.kind === 'model') {
          state.busy = true
          push()
          return { baseUrl: String(act.baseUrl || ''), model: String(act.model || ''), key: String(act.key || '') }
        }
      }
    },
  }
}

module.exports = { setupUi }
