'use strict'
// Haven 앱 셸(Electron 메인 프로세스).
//   1. 준비 화면(setup.html)에서 어느 Hermes에 붙을지 고르고, 설치·기동·연결의 진행과 실패를 보인다(setup-flow.js).
//   2. 게이트웨이를 마련한다: 전용 Hermes를 설치·기동하거나, 떠 있는 게이트웨이에 연결한다(runtime.js).
//   3. 게이트웨이가 서빙하는 Haven 페이지(플러그인 UI)를 창에 띄운다.
//   4. 페이지의 API 요청을 받아 1회용 티켓을 붙여 플러그인 API로 넘긴다(gateway-attach.js).
//
// 실행 옵션(환경 변수)
//   HAVEN_ATTACH_HERMES_HOME  사용자의 Hermes 홈(Path B). 주면 묻지 않고 연결만 한다(설치·기동하지 않는다). 기억하지 않는다.
//   HAVEN_DESKTOP_E2E_OUT     검증용. 창을 보이지 않게 띄우고 이 폴더에 result.json 과 page.png(준비 화면은 setup.png)를 쓴 뒤 끝낸다.
//                             사람 대신 준비 화면의 버튼·입력 칸을 누르는 값: HAVEN_DESKTOP_E2E_CHOICE(managed|attach),
//                             HAVEN_DESKTOP_E2E_MODEL_URL·_MODEL_NAME(키는 HAVEN_MODEL_API_KEY), HAVEN_DESKTOP_E2E_AUTOSTART(on|off),
//                             HAVEN_DESKTOP_E2E_SAMPLE(skip: 샘플을 넣지 못했을 때 "샘플 없이 계속". 없으면 "계속").
//                             HAVEN_DESKTOP_E2E_VISITS: 첫 화면 뒤에 더 가 볼 화면들(JSON). [{"name", "steps": [{"select"|"click": 글}], "expect": 글}]
//                             단계마다 그 글이 든 프로젝트 선택지나 버튼을 누르고, expect 가 보이면 <name>.png 를 남긴다.

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { app, BrowserWindow, Menu, ipcMain, dialog, shell: desktop } = require('electron')

const autostart = require('./autostart')
const { recordE2e, updateProbe } = require('./e2e-record')
const { apiRequest } = require('./gateway-attach')
const { connect, havenPaths, restart, runScript, samplePending } = require('./runtime')
const { connectModel, prepare } = require('./setup-flow')
const { setupUi } = require('./setup-window')
const { updateMenu } = require('./update-menu')
const shellConfig = require('./shell-config')
const { chat, apiPath, watchEvents, PAGE: PAGE_PATH } = require('./ui-bridge')

const started = Date.now()
const home = os.homedir()
const paths = havenPaths(home)
const e2eOut = process.env.HAVEN_DESKTOP_E2E_OUT || ''
const forcedAttach = process.env.HAVEN_ATTACH_HERMES_HOME || undefined

// 앱 자체 데이터(웹 캐시·로그·크래시 덤프)를 ~/.haven/app 아래로 모은다.
// Electron 기본 자리(~/Library/Application Support 등)는 HOME 을 따르지 않아 격리 실행에서 실제 계정에 쓴다.
app.setPath('userData', paths.appData)
app.setPath('sessionData', path.join(paths.appData, 'session'))
app.setPath('crashDumps', path.join(paths.appData, 'crashes'))
app.setAppLogsPath(path.join(paths.appData, 'logs'))

// 개발 실행은 저장소의 scripts/, 묶인 앱은 Resources/haven/scripts 를 쓴다.
function scriptsDir() {
  return app.isPackaged
    ? path.join(process.resourcesPath, 'haven', 'scripts')
    : path.join(__dirname, '..', '..', 'scripts')
}

function scriptEnv(extra = {}) {
  const env = { ...process.env, ...extra }
  // 검증용 변수는 스크립트로 넘기지 않는다. 특히 시험용 변수(scripts/hermes-env.sh)는 앱이 깔 Hermes의 자리와 커밋을 바꾼다.
  for (const name of Object.keys(env)) {
    if (name.startsWith('HAVEN_DESKTOP_E2E_') || name.startsWith('HAVEN_TEST_PIN_')) delete env[name]
  }
  delete env.HAVEN_USER_HERMES
  delete env.HAVEN_ATTACH_HERMES_HOME
  if (!('HAVEN_MODEL_API_KEY' in extra)) delete env.HAVEN_MODEL_API_KEY
  // 설치 스크립트는 실제 사용자 HOME을 기본으로 거부한다(개발·테스트 보호). 묶인 앱만 허용한다.
  if (app.isPackaged) env.HAVEN_ALLOW_REAL_HOME = '1'
  return env
}

function log(line) {
  process.stdout.write(`haven-desktop: ${line}\n`)
}

// 로그인 자동 시작은 묶인 앱에서만 켤 수 있다(띄울 .app 의 경로가 있어야 한다).
const canAutostart = app.isPackaged && process.platform === 'darwin'
const appBundle = () => path.resolve(process.execPath, '..', '..', '..')

function setAutostart(on) {
  if (!canAutostart) return
  if (on) autostart.enable(home, appBundle())
  else autostart.disable(home)
}

const openSetup = () => setupUi({ home, e2eOut, canAutostart, setAutostart, log })

// 전용 런타임에 하는 일들: 모두 scripts/ 의 스크립트가 한다.
function managedRuntime(ui) {
  const script = (name) => path.join(scriptsDir(), name)
  const options = (extra) => ({ env: { ...scriptEnv(extra), HOME: home }, onLine: ui.progress })
  return {
    async modelStatus() {
      const lines = await runScript(script('hermes-model.sh'), ['status'], { env: { ...scriptEnv(), HOME: home } })
      return JSON.parse(lines[lines.length - 1])
    },
    saveModel: ({ baseUrl, model, key }) =>
      runScript(script('hermes-model.sh'), [], options({ HAVEN_MODEL_BASE_URL: baseUrl, HAVEN_MODEL_NAME: model, HAVEN_MODEL_API_KEY: key })),
    restart: () => restart({ home, scriptsDir: scriptsDir(), env: scriptEnv(), onProgress: ui.progress }),
    samplePending: () => samplePending(paths),
    makeSample: () => runScript(script('hermes-sample.sh'), [], options()),
    skipSample: () => runScript(script('hermes-sample.sh'), ['skip'], options()),
  }
}

// ---- Haven 화면 ----

function createWindow(connection, choice) {
  const origin = connection.identity.api_origin
  const window = new BrowserWindow({
    width: 1200,
    height: 800,
    show: !e2eOut,
    title: 'Haven',
    webPreferences: {
      additionalArguments: [choice.mode === 'attach' ? '--haven-attached' : '--haven-managed'],
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      offscreen: Boolean(e2eOut) // 검증 실행은 화면에 창을 띄우지 않고 그린다
    }
  })
  // 창은 게이트웨이의 Haven 페이지에만 머문다.
  window.webContents.setWindowOpenHandler(({ url }) => {
    const target = new URL(url)
    if (window.webContents.getURL() === origin + PAGE_PATH && ['https:', 'http:'].includes(target.protocol)
        && !target.username && !target.password) {
      void desktop.openExternal(target.href).catch(() => {})
    }
    return { action: 'deny' }
  })
  const stayOnGateway = (event, url) => {
    if (new URL(url).origin !== origin) event.preventDefault()
  }
  window.webContents.on('will-navigate', stayOnGateway)
  window.webContents.on('will-redirect', stayOnGateway)

  function requirePage(event) {
    if (event.senderFrame !== window.webContents.mainFrame || event.senderFrame.url !== origin + PAGE_PATH) {
      throw new Error('Haven 페이지에서만 요청할 수 있습니다.')
    }
  }
  ipcMain.handle('haven:team-pending', (event) => {
    requirePage(event)
    return choice.mode === 'managed' && shellConfig.read(paths)?.teamPending === true
  })
  ipcMain.handle('haven:chat', (event, turn) => {
    requirePage(event)
    return chat(connection.hermesHome, turn)
  })
  ipcMain.handle('haven:request', async (event, requestPath, method = 'GET', body, file) => {
    requirePage(event)
    const response = await apiRequest(connection.hermesHome, { path: apiPath(requestPath, method), method, body, file })
    if (response.status < 200 || response.status >= 300) {
      // IPC에서 예외의 추가 필드는 사라져 상태와 검증 내용을 데이터로 전달한다.
      const { error, violations, problems, project_layer } = response.json || {}
      return { havenFailure: { status: response.status, error, violations, problems, project_layer } }
    }
    if (choice.mode === 'managed' && requestPath === '/settings' && method === 'PUT' && body?.team_mode) {
      const saved = shellConfig.read(paths)
      if (saved?.teamPending) {
        delete saved.teamPending
        shellConfig.write(paths, saved)
      }
    }
    return file ? response.body : response.json
  })
  let lastState = 'offline'
  function sendState(state) {
    if (!window.isDestroyed() && window.webContents.getURL() === origin + PAGE_PATH) {
      window.webContents.send('haven:events', state)
    }
  }
  const stop = watchEvents(connection.hermesHome, (state) => {
    if (state !== 'change') lastState = state
    sendState(state)
  })
  const replay = (event) => {
    if (event.senderFrame === window.webContents.mainFrame) sendState(lastState)
  }
  ipcMain.on('haven:subscribe', replay)
  window.on('closed', () => {
    stop()
    ipcMain.removeListener('haven:subscribe', replay)
    ipcMain.removeHandler('haven:team-pending')
    ipcMain.removeHandler('haven:chat')
    ipcMain.removeHandler('haven:request')
  })

  return window.loadURL(origin + PAGE_PATH).then(() => window)
}

function installMenu(choice, updates) {
  const again = () => {
    app.relaunch()
    app.exit(0)
  }
  const items = [
    ...updates.items(),
    { type: 'separator' },
    choice.mode === 'managed' && {
      label: 'AI 모델 연결…',
      click: () => {
        shellConfig.write(paths, { mode: 'managed' }) // "나중에"를 지운다: 다음 실행이 연결을 다시 묻는다
        void (async () => {
          const ui = openSetup()
          await ui.open()
          const runtime = managedRuntime(ui)
          const restarted = await connectModel({ ui, saveModel: runtime.saveModel, restart: runtime.restart,
            modelLater: () => shellConfig.write(paths, { mode: 'managed', modelLater: true }) })
          ui.close()
          if (restarted) again() // 게이트웨이의 주소가 바뀌었다
        })()
      },
    },
    canAutostart && {
      label: '로그인할 때 Haven 시작',
      type: 'checkbox',
      checked: autostart.enabled(home),
      click: (item) => setAutostart(item.checked),
    },
    !forcedAttach && {
      label: '연결 방식 다시 고르기',
      click: () => {
        shellConfig.forget(paths)
        again()
      },
    },
  ].filter(Boolean)
  const template = [
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
    { role: 'editMenu' },
    { role: 'viewMenu' },
    { role: 'windowMenu' },
    { label: 'Haven', submenu: items },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

async function main() {
  if (e2eOut && app.dock) app.dock.hide()
  await app.whenReady()
  const ui = openSetup()
  await ui.open()
  const runtime = managedRuntime(ui)
  const { connection, choice } = await prepare({
    home,
    paths,
    forcedAttach,
    ui,
    connectWith: (picked) =>
      connect({
        home,
        scriptsDir: scriptsDir(),
        attachTo: picked.mode === 'attach' ? picked.hermesHome : undefined,
        bundledPlugin: app.isPackaged ? path.join(process.resourcesPath, 'haven', 'plugin') : undefined,
        env: scriptEnv(),
        onProgress: ui.progress,
      }),
    ...runtime,
  })
  log(`게이트웨이 ${connection.mode}: ${connection.identity.api_origin}`)
  const window = await createWindow(connection, choice)
  ui.close()
  const probe = e2eOut && updateProbe(e2eOut)
  const updates = updateMenu({
    paths, version: app.getVersion(), log,
    refresh: () => installMenu(choice, updates),
    ...(probe || {
      show: options => dialog.showMessageBox(window, options),
      open: url => desktop.openExternal(url),
    }),
  })
  installMenu(choice, updates)
  if (!e2eOut) void updates.start()
  if (e2eOut) {
    if (probe) await probe.record(updates)
    const ok = await recordE2e({ window, connection, choice, ui, e2eOut, home, started })
    app.exit(ok ? 0 : 1)
  }
}

// 창을 닫아도 게이트웨이는 끄지 않는다. 진행 중인 작업이 계속 돌아야 한다.
app.on('window-all-closed', () => app.quit())

main().catch((error) => {
  log(`실패: ${error.message}`)
  if (e2eOut) {
    fs.mkdirSync(e2eOut, { recursive: true })
    fs.writeFileSync(path.join(e2eOut, 'result.json'), JSON.stringify({ error: error.message, code: error.code || null }))
  }
  app.exit(1)
})
