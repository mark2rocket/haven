'use strict'
// Haven 앱이 쓸 게이트웨이를 마련한다.
//
//   전용 런타임(Path A): ~/.haven/runtime. 없으면 설치하고, 꺼져 있으면 띄운다.
//   사용자의 Hermes(Path B): 이미 떠 있는 게이트웨이에 연결만 한다. 설치·기동·종료를 하지 않는다.
//
// 설치와 기동은 scripts/ 의 스크립트가 한다(고정 커밋·설치 순서의 원본). 여기는 순서와 기다림만 맡는다.

const fs = require('node:fs')
const path = require('node:path')
const { spawn } = require('node:child_process')

const { AttachError, identify } = require('./gateway-attach')

const GATEWAY_WAIT_MS = 60_000
const POLL_MS = 500

class RuntimeError extends Error {
  constructor(code, message) {
    super(message)
    this.name = 'RuntimeError'
    this.code = code
  }
}

function havenPaths(home) {
  const havenHome = path.join(home, '.haven')
  return {
    havenHome,
    hermesHome: path.join(havenHome, 'runtime'),
    installRecord: path.join(havenHome, 'state.json'), // `hermes haven setup` 이 쓰기 시작할 때 생긴다
    // 런타임 준비의 마지막 단계(scripts/hermes-lock.sh)가 쓴다.
    lockMarker: path.join(havenHome, 'runtime', '.managed'),
    // 설정이 넣는 샘플 프로젝트(부록 A의 슬러그 sample). 다 만든 것만 이 자리에 생긴다. 이 셋이 다 있어야 준비가 끝난 것이다.
    sampleProject: path.join(havenHome, 'workspaces', 'sample'),
    appData: path.join(havenHome, 'app'),
    plugin: path.join(havenHome, 'plugin'), // 앱 묶음의 플러그인을 복사해 둔 자리(scripts/haven-bootstrap.sh)
  }
}

const BUILD_MARK = '.haven-plugin-build'

// 앱에 든 플러그인(배포 묶음)이 복사해 둔 것과 다른가. 앱을 올린 뒤 첫 실행이 그렇다. 저장소에서 도는 개발 실행은 묶음이 없어 늘 false.
function pluginStale(bundledPlugin, paths) {
  const mark = (dir) => {
    try {
      return fs.readFileSync(path.join(dir, BUILD_MARK), 'utf8').trim()
    } catch {
      return null
    }
  }
  const bundled = bundledPlugin ? mark(bundledPlugin) : null
  return bundled !== null && bundled !== mark(paths.plugin)
}

// 스크립트를 끝까지 돌린다. 출력은 줄 단위로 onLine 에 넘기고, 끝나면 마지막 줄들을 돌려준다.
function runScript(script, args, { env, onLine }) {
  return new Promise((resolve, reject) => {
    const child = spawn('bash', [script, ...args], { env, stdio: ['ignore', 'pipe', 'pipe'] })
    const tail = []
    const feed = (chunk) => {
      for (const line of chunk.toString('utf8').split('\n')) {
        if (!line.trim()) continue
        tail.push(line)
        if (tail.length > 20) tail.shift()
        if (onLine) onLine(line)
      }
    }
    child.stdout.on('data', feed)
    child.stderr.on('data', feed)
    child.on('error', (error) => reject(new RuntimeError('script_failed', `${path.basename(script)}: ${error.message}`)))
    child.on('close', (code) => {
      if (code === 0) resolve(tail)
      else reject(new RuntimeError('script_failed', `${path.basename(script)} 종료 코드 ${code}\n${tail.join('\n')}`))
    })
  })
}

async function waitForGateway(hermesHome, { identifyGateway, timeoutMs, sleep }) {
  const deadline = Date.now() + timeoutMs
  let last
  while (Date.now() < deadline) {
    try {
      return await identifyGateway(hermesHome)
    } catch (error) {
      last = error
      await sleep(POLL_MS)
    }
  }
  throw new RuntimeError('gateway_timeout', `게이트웨이가 준비되지 않았다: ${last ? last.message : '응답 없음'}`)
}

// 반환: { mode: 'attached' | 'started' | 'installed' | 'updated', hermesHome, identity }
//   attached  — 이미 떠 있는 게이트웨이에 연결했다
//   started   — 설치돼 있던 전용 런타임을 띄웠다
//   installed — 전용 런타임을 설치하고 띄웠다
//   updated   — 앱에 든 플러그인이 새것이라 전용 런타임을 내리고 다시 맞춘 뒤 띄웠다
async function connect(options) {
  const {
    home,
    scriptsDir,
    attachTo, // Path B: 사용자의 Hermes 홈. 주면 연결만 한다
    bundledPlugin, // 묶인 앱: 앱에 든 플러그인 폴더. 복사해 둔 것과 다르면 런타임을 다시 맞춘다
    env = process.env,
    onProgress = () => {},
    identifyGateway = identify,
    run = runScript,
    sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    gatewayWaitMs = GATEWAY_WAIT_MS,
  } = options
  const paths = havenPaths(home)
  const hermesHome = attachTo || paths.hermesHome

  const installed = fs.existsSync(paths.installRecord) && fs.existsSync(paths.lockMarker)
  // 샘플을 만들지 못한 채 끝난 설정(자료가 검사를 통과하지 못한 경우)이 준비 끝으로 굳지 않게 샘플도 본다.
  // 그때는 켤 때마다 준비 스크립트를 다시 돌린다(setup 은 샘플이 있으면 건드리지 않고, 없으면 다시 만든다).
  const prepared = installed && fs.existsSync(paths.sampleProject)
  const stale = !attachTo && installed && pluginStale(bundledPlugin, paths)
  // 표식까지 쓴 전용 런타임에 샘플만 없다. 게이트웨이가 떠 있어도 연결만 하지 않는다(그러면 그 상태로 굳는다).
  // 사용자의 Hermes(Path B)에는 하지 않는다: 그쪽의 설정은 사용자가 돌린다.
  const unfinished = !attachTo && installed && !prepared
  const scriptEnv = { ...env, HOME: home }
  const script = (name) => path.join(scriptsDir, name)
  if (stale || unfinished) {
    // 떠 있는 게이트웨이는 옛 플러그인을 물고 있다(또는 준비가 덜 끝났다). 내리고 다시 맞춘다(끊긴 실행은 재개로 잇는다).
    onProgress(stale ? 'Haven을 새 버전에 맞추는 중' : 'Haven 설치를 마무리하는 중')
    await run(script('hermes-stop.sh'), [], { env: scriptEnv, onLine: onProgress })
  } else {
    try {
      return { mode: 'attached', hermesHome, identity: await identifyGateway(hermesHome) }
    } catch (error) {
      const notRunning = error instanceof AttachError && error.code === 'gateway_not_running'
      if (!notRunning || attachTo) throw error
    }
  }

  let mode = 'started'
  // 설치·Haven 설정이 도중에 끊겼으면 준비 스크립트를 다시 돌린다(이어서 하도록 만들어져 있다).
  if (stale || !prepared) {
    mode = stale ? 'updated' : 'installed'
    onProgress(stale ? 'Haven 플러그인을 바꾸는 중' : 'Hermes를 설치하는 중')
    await run(script('haven-bootstrap.sh'), [], { env: scriptEnv, onLine: onProgress })
  }
  onProgress('Hermes를 시작하는 중')
  await run(script('hermes-start.sh'), ['--no-wait'], { env: scriptEnv, onLine: onProgress })
  const identity = await waitForGateway(hermesHome, { identifyGateway, timeoutMs: gatewayWaitMs, sleep })
  return { mode, hermesHome, identity }
}

// 전용 런타임의 게이트웨이를 내렸다 다시 띄운다(모델 연결을 바꾼 뒤: 새 연결은 새로 뜨는 프로세스부터 쓰인다). 새 연결 정보를 돌려준다.
async function restart(options) {
  const {
    home,
    scriptsDir,
    env = process.env,
    onProgress = () => {},
    identifyGateway = identify,
    run = runScript,
    sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    gatewayWaitMs = GATEWAY_WAIT_MS,
  } = options
  const scriptEnv = { ...env, HOME: home }
  await run(path.join(scriptsDir, 'hermes-stop.sh'), [], { env: scriptEnv, onLine: onProgress })
  await run(path.join(scriptsDir, 'hermes-start.sh'), ['--no-wait'], { env: scriptEnv, onLine: onProgress })
  return waitForGateway(havenPaths(home).hermesHome, { identifyGateway, timeoutMs: gatewayWaitMs, sleep })
}

module.exports = { RuntimeError, connect, havenPaths, pluginStale, restart, runScript }
