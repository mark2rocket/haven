'use strict'
// Haven 앱 셸(Electron 메인 프로세스).
//   1. 게이트웨이를 마련한다: 전용 Hermes를 설치·기동하거나, 떠 있는 게이트웨이에 연결한다(runtime.js).
//   2. 게이트웨이가 서빙하는 Haven 페이지(플러그인 UI)를 창에 띄운다.
//   3. 페이지의 API 요청을 받아 1회용 티켓을 붙여 플러그인 API로 넘긴다(gateway-attach.js).
//
// 실행 옵션(환경 변수)
//   HAVEN_ATTACH_HERMES_HOME  사용자의 Hermes 홈(Path B). 주면 연결만 하고 설치·기동하지 않는다.
//   HAVEN_DESKTOP_E2E_OUT     검증용. 창을 보이지 않게 띄우고 이 폴더에 result.json 과 page.png 를 쓴 뒤 끝낸다.

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { app, BrowserWindow, ipcMain, shell } = require('electron')

const { apiRequest } = require('./gateway-attach')
const { connect, havenPaths } = require('./runtime')

const { chat, apiPath, watchEvents, PAGE: PAGE_PATH } = require('./ui-bridge')
const E2E_PAGE_WAIT_MS = 20_000

const home = os.homedir()
const paths = havenPaths(home)
const e2eOut = process.env.HAVEN_DESKTOP_E2E_OUT || ''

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

function scriptEnv() {
  const env = { ...process.env }
  delete env.HAVEN_DESKTOP_E2E_OUT
  delete env.HAVEN_ATTACH_HERMES_HOME
  // 설치 스크립트는 실제 사용자 HOME을 기본으로 거부한다(개발·테스트 보호). 묶인 앱만 허용한다.
  if (app.isPackaged) env.HAVEN_ALLOW_REAL_HOME = '1'
  return env
}

function log(line) {
  process.stdout.write(`haven-desktop: ${line}\n`)
}

function createWindow(connection) {
  const origin = connection.identity.api_origin
  const window = new BrowserWindow({
    width: 1200,
    height: 800,
    show: !e2eOut,
    title: 'Haven',
    webPreferences: {
      additionalArguments: [process.env.HAVEN_ATTACH_HERMES_HOME ? '--haven-attached' : '--haven-managed'],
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
      void shell.openExternal(target.href).catch(() => {})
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
    ipcMain.removeHandler('haven:chat')
    ipcMain.removeHandler('haven:request')
  })

  return window.loadURL(origin + PAGE_PATH).then(() => window)
}

// 검증 실행: 페이지가 연결 상태를 그릴 때까지 기다렸다가 화면과 결과를 파일로 남긴다.
async function recordE2e(window, connection) {
  const deadline = Date.now() + E2E_PAGE_WAIT_MS
  let page
  while (Date.now() < deadline) {
    page = await window.webContents.executeJavaScript(`({
      title: document.querySelector('.hv-title') && document.querySelector('.hv-title').textContent,
      status: document.querySelector('.hv-status') && document.querySelector('.hv-status').textContent,
      sidebar: !!document.querySelector('.hv-sidebar nav') && !document.querySelector('.hv-tabs'),
      ready: !!document.querySelector('.hv-content, .hv-onboard') &&
        !Array.from(document.querySelectorAll('.hv-app [role=status]')).some(el => el.textContent.includes('불러오는 중')),
      state: document.querySelector('.hv-status') && document.querySelector('.hv-status').dataset.state || null,
    })`)
    if (page.state && page.ready) break
    await new Promise((resolve) => setTimeout(resolve, 200))
  }
  const image = await window.webContents.capturePage()
  fs.mkdirSync(e2eOut, { recursive: true })
  fs.writeFileSync(path.join(e2eOut, 'page.png'), image.toPNG())
  fs.writeFileSync(
    path.join(e2eOut, 'result.json'),
    JSON.stringify(
      {
        mode: connection.mode,
        hermes_home: connection.hermesHome,
        api_origin: connection.identity.api_origin,
        url: window.webContents.getURL(),
        page,
        packaged: app.isPackaged,
        user_data: app.getPath('userData'),
      },
      null,
      2,
    ),
  )
  return page && page.ready && page.state === 'ok'
}

async function main() {
  if (e2eOut && app.dock) app.dock.hide()
  await app.whenReady()
  const connection = await connect({
    home,
    scriptsDir: scriptsDir(),
    attachTo: process.env.HAVEN_ATTACH_HERMES_HOME || undefined,
    env: scriptEnv(),
    onProgress: log,
  })
  log(`게이트웨이 ${connection.mode}: ${connection.identity.api_origin}`)
  const window = await createWindow(connection)
  if (e2eOut) {
    const ok = await recordE2e(window, connection)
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
