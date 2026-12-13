'use strict'
// 준비 화면(setup.html) 창 하나와 그 상태. 화면이 누른 것은 act 로 온다. 검증 실행(e2eOut)에서는 사람 대신 환경 변수의 값으로 답한다.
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
    Object.assign(state, { error: '', modelError: '', busy: false }, changes)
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

  async function capture() {
    if (!e2eOut || captured || !window) return
    captured = true
    await new Promise((resolve) => setTimeout(resolve, 300))
    fs.mkdirSync(e2eOut, { recursive: true })
    fs.writeFileSync(path.join(e2eOut, 'setup.png'), (await window.webContents.capturePage()).toPNG())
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
      if (e2eOut) return process.env.HAVEN_DESKTOP_E2E_CHOICE === 'attach' ? 'attach' : 'managed'
      for (;;) {
        const act = await asked()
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
    async model(error) {
      show({ phase: 'model', line: '', modelError: error })
      if (e2eOut) {
        if (error) throw new Error(error)
        const baseUrl = process.env.HAVEN_DESKTOP_E2E_MODEL_URL
        return baseUrl ? { baseUrl, model: process.env.HAVEN_DESKTOP_E2E_MODEL_NAME || '', key: process.env.HAVEN_MODEL_API_KEY || '' } : null
      }
      for (;;) {
        const act = await asked()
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
