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
const { folderActions } = require('./folders')
const { apiRequest } = require('./gateway-attach')
const { signInService } = require('./signin')
const { connect, havenPaths, runScript, samplePending } = require('./runtime')
const { connectModel, explain, failureCode, prepare } = require('./setup-flow')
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
  for (const name of ['HAVEN_MODEL_API_KEY', 'HAVEN_MODEL_BASE_URL', 'HAVEN_MODEL_NAME']) delete env[name]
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

const openSetup = (options) => setupUi({ home, e2eOut, log, ...options })

// 창을 여러 번 열어도 진행 중인 인증은 메인 프로세스에 하나만 둔다.
const service = signInService({ home, scriptsDir: scriptsDir(), env: scriptEnv(), openExternal: url => desktop.openExternal(url) })

let unconfirmed = false
let notifyAccount
const accounts = {
  ...service,
  async status() {
    const status = await service.status()
    unconfirmed = status.verified === 'unconfirmed'
    notifyAccount?.()
    return status
  },
}

function managedRuntime(ui) {
  const script = (name) => path.join(scriptsDir(), name)
  const options = (extra) => ({ env: { ...scriptEnv(extra), HOME: home }, onLine: ui.progress })
  return {
    accounts,
    modelStatus: accounts.status,
    saveModel: accounts.saveModel,
    restart: accounts.restart,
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
  let completing = false
  ipcMain.handle('haven:summary', async event => {
    requirePage(event)
    if (!completing) throw Error()
    const status = await accounts.status()
    let sample = false
    try {
      sample = JSON.parse(fs.readFileSync(path.join(paths.sampleProject, 'project.json'), 'utf8')).sample === true
    } catch { /* 샘플을 건너뛰었거나 읽을 수 없다. */ }
    return {
      account: status.method === 'none' ? null : status.name.replace(/ 구독$/, '') + (status.method === 'key' ? ' API 키' : ''),
      unconfirmed, sample, autostart: canAutostart ? autostart.enabled(home) : null,
    }
  })
  ipcMain.handle('haven:begin', (event, on) => {
    requirePage(event)
    if (!completing || typeof on !== 'boolean') throw Error()
    if (canAutostart && on !== autostart.enabled(home)) {
      setAutostart(on)
      Menu.getApplicationMenu().getMenuItemById('autostart').checked = on
    }
    completing = false
  })
  ipcMain.handle('haven:team-pending', (event) => {
    requirePage(event)
    return choice.mode === 'managed' && shellConfig.read(paths)?.teamPending === true
  })
  ipcMain.handle('haven:chat', (event, turn) => {
    requirePage(event)
    return chat(connection.hermesHome, turn)
  })
  const folders = folderActions(
    (path, method, body) => apiRequest(connection.hermesHome, { path: apiPath(path, method), method, body }),
    async () => {
      const result = await dialog.showOpenDialog(window, {
        title: '프로젝트 폴더 위치 바꾸기',
        properties: ['openDirectory', 'createDirectory']
      })
      if (result.canceled || !result.filePaths[0]) return null
      window.webContents.send('haven:folder-picked')
      return result.filePaths[0]
    },
    path => desktop.openPath(path),
    path => desktop.showItemInFolder(path)
  )
  ipcMain.handle('haven:change-folder', event => {
    requirePage(event)
    return folders.changeFolder()
  })
  ipcMain.handle('haven:open-folder', (event, project) => {
    requirePage(event)
    return folders.openFolder(project)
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
        completing = true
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
  notifyAccount = () => sendState(unconfirmed ? 'account-unconfirmed' : 'account-checked')
  const replay = (event) => {
    if (event.senderFrame !== window.webContents.mainFrame) return
    sendState(lastState)
    notifyAccount()
  }
  ipcMain.on('haven:subscribe', replay)
  window.on('closed', () => {
    notifyAccount = null
    stop()
    ipcMain.removeListener('haven:subscribe', replay)
    ipcMain.removeHandler('haven:summary')
    ipcMain.removeHandler('haven:begin')
    ipcMain.removeHandler('haven:team-pending')
    ipcMain.removeHandler('haven:chat')
    ipcMain.removeHandler('haven:request')
    ipcMain.removeHandler('haven:open-folder')
    ipcMain.removeHandler('haven:change-folder')
  })

  return window.loadURL(origin + PAGE_PATH).then(() => window)
}

let accountWindow
function installMenu(choice, updates) {
  const again = () => {
    if (e2eOut) return
    app.relaunch()
    app.exit(0)
  }
  const items = [
    ...updates.items(),
    { type: 'separator' },
    choice.mode === 'managed' && {
      id: 'account',
      label: 'AI 계정',
      click: async () => {
        if (accountWindow) return
        const ui = accountWindow = openSetup({ menu: true })
        try {
          await ui.open()
          const restarted = await connectModel({ ui, ...managedRuntime(ui), modelLater: () => {} })
          if (restarted) {
            const saved = shellConfig.read(paths)
            if (saved?.mode === 'managed') {
              saved.modelLater = (await accounts.status()).method === 'none'
              shellConfig.write(paths, saved)
            }
            again()
          }
        } catch {
          if (e2eOut) throw Error('계정 변경 실패')
          dialog.showErrorBox('AI 계정', '변경 결과를 확인하지 못했습니다. Haven을 다시 열어 주세요.')
        } finally {
          ui.close()
          accountWindow = null
        }
      },
    },
    canAutostart && {
      id: 'autostart',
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
  log(`게이트웨이 ${connection.mode}`)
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
  log(`실패: ${explain(error)}`)
  if (e2eOut) {
    fs.mkdirSync(e2eOut, { recursive: true })
    fs.writeFileSync(path.join(e2eOut, 'result.json'), JSON.stringify({ error: explain(error), code: failureCode(error) }))
  }
  app.exit(1)
})
