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
    // 런타임 준비의 마지막 단계(scripts/hermes-lock.sh)가 쓴다. 이 둘이 다 있어야 준비가 끝난 것이다.
    lockMarker: path.join(havenHome, 'runtime', '.managed'),
    appData: path.join(havenHome, 'app'),
  }
}

// 스크립트를 끝까지 돌린다. 출력은 줄 단위로 onLine 에 넘긴다.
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
      if (code === 0) resolve()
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

// 반환: { mode: 'attached' | 'started' | 'installed', hermesHome, identity }
//   attached  — 이미 떠 있는 게이트웨이에 연결했다
//   started   — 설치돼 있던 전용 런타임을 띄웠다
//   installed — 전용 런타임을 설치하고 띄웠다
async function connect(options) {
  const {
    home,
    scriptsDir,
    attachTo, // Path B: 사용자의 Hermes 홈. 주면 연결만 한다
    env = process.env,
    onProgress = () => {},
    identifyGateway = identify,
    run = runScript,
    sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    gatewayWaitMs = GATEWAY_WAIT_MS,
  } = options
  const paths = havenPaths(home)
  const hermesHome = attachTo || paths.hermesHome

  try {
    return { mode: 'attached', hermesHome, identity: await identifyGateway(hermesHome) }
  } catch (error) {
    const notRunning = error instanceof AttachError && error.code === 'gateway_not_running'
    if (!notRunning || attachTo) throw error
  }

  const scriptEnv = { ...env, HOME: home }
  const script = (name) => path.join(scriptsDir, name)
  let mode = 'started'
  // 설치·Haven 설정이 도중에 끊겼으면 준비 스크립트를 다시 돌린다(이어서 하도록 만들어져 있다).
  if (!fs.existsSync(paths.installRecord) || !fs.existsSync(paths.lockMarker)) {
    mode = 'installed'
    onProgress('Hermes를 설치하는 중')
    await run(script('haven-bootstrap.sh'), [], { env: scriptEnv, onLine: onProgress })
  }
  onProgress('Hermes를 시작하는 중')
  await run(script('hermes-start.sh'), ['--no-wait'], { env: scriptEnv, onLine: onProgress })
  const identity = await waitForGateway(hermesHome, { identifyGateway, timeoutMs: gatewayWaitMs, sleep })
  return { mode, hermesHome, identity }
}

module.exports = { RuntimeError, connect, havenPaths }
