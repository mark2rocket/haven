'use strict'
// 게이트웨이 마련 순서: 연결 → (없으면) 설치 → 기동 → 기다림.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')

const { AttachError } = require('../src/gateway-attach')
const { connect, havenPaths } = require('../src/runtime')

const IDENTITY = { state: 'ready', api_origin: 'http://127.0.0.1:5000' }

function tempHome(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'hv-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

// 스크립트가 돌면 게이트웨이가 뜬 것으로 치는 가짜 환경.
function fakeHost(home, { running = false, upAfterStart = true } = {}) {
  const host = { scripts: [], identified: [], running }
  host.options = {
    home,
    scriptsDir: '/app/scripts',
    env: { PATH: '/usr/bin' },
    gatewayWaitMs: 50,
    sleep: () => new Promise((resolve) => setTimeout(resolve, 5)),
    identifyGateway: async (hermesHome) => {
      host.identified.push(hermesHome)
      if (!host.running) throw new AttachError('gateway_not_running', '제어 소켓이 없다')
      return IDENTITY
    },
    run: async (script, args, { env }) => {
      host.scripts.push([path.basename(script), ...args])
      host.lastEnv = env
      if (path.basename(script) === 'haven-bootstrap.sh') {
        fs.mkdirSync(path.dirname(havenPaths(home).installRecord), { recursive: true })
        fs.writeFileSync(havenPaths(home).installRecord, '{}')
      }
      if (path.basename(script) === 'hermes-start.sh' && upAfterStart) host.running = true
    },
  }
  return host
}

test('경로는 모두 HOME 의 .haven 아래다', () => {
  assert.deepEqual(havenPaths('/h'), {
    havenHome: '/h/.haven',
    hermesHome: '/h/.haven/runtime',
    installRecord: '/h/.haven/state.json',
    appData: '/h/.haven/app',
  })
})

test('게이트웨이가 떠 있으면 연결만 한다', async (t) => {
  const home = tempHome(t)
  const host = fakeHost(home, { running: true })
  const connection = await connect(host.options)
  assert.deepEqual(connection, { mode: 'attached', hermesHome: path.join(home, '.haven', 'runtime'), identity: IDENTITY })
  assert.deepEqual(host.scripts, [])
})

test('처음이면 설치한 뒤 띄운다', async (t) => {
  const home = tempHome(t)
  const host = fakeHost(home)
  const connection = await connect(host.options)
  assert.equal(connection.mode, 'installed')
  assert.deepEqual(host.scripts, [['haven-bootstrap.sh'], ['hermes-start.sh', '--no-wait']])
  assert.equal(host.lastEnv.HOME, home)
})

test('설치돼 있으면 띄우기만 한다', async (t) => {
  const home = tempHome(t)
  fs.mkdirSync(path.join(home, '.haven'))
  fs.writeFileSync(path.join(home, '.haven', 'state.json'), '{}')
  const host = fakeHost(home)
  const connection = await connect(host.options)
  assert.equal(connection.mode, 'started')
  assert.deepEqual(host.scripts, [['hermes-start.sh', '--no-wait']])
})

test('사용자의 Hermes 에는 연결만 한다: 꺼져 있어도 설치하거나 띄우지 않는다', async (t) => {
  const home = tempHome(t)
  const host = fakeHost(home)
  await assert.rejects(
    connect({ ...host.options, attachTo: '/users/hermes' }),
    (error) => error.code === 'gateway_not_running',
  )
  assert.deepEqual(host.scripts, [])
  assert.deepEqual(host.identified, ['/users/hermes'])

  host.running = true
  const connection = await connect({ ...host.options, attachTo: '/users/hermes' })
  assert.deepEqual([connection.mode, connection.hermesHome], ['attached', '/users/hermes'])
})

test('띄웠는데 준비되지 않으면 gateway_timeout', async (t) => {
  const home = tempHome(t)
  const host = fakeHost(home, { upAfterStart: false })
  await assert.rejects(connect(host.options), (error) => error.code === 'gateway_timeout')
})

test('설치 스크립트가 실패하면 띄우지 않는다', async (t) => {
  const home = tempHome(t)
  const host = fakeHost(home)
  host.options.run = async (script) => {
    host.scripts.push([path.basename(script)])
    throw new Error('haven-bootstrap.sh 종료 코드 1')
  }
  await assert.rejects(connect(host.options), /haven-bootstrap\.sh 종료 코드 1/)
  assert.deepEqual(host.scripts, [['haven-bootstrap.sh']])
})

test('연결 자체가 잘못되면(꺼진 것이 아니면) 설치로 넘어가지 않는다', async (t) => {
  const home = tempHome(t)
  const host = fakeHost(home)
  host.options.identifyGateway = async () => {
    throw new AttachError('gateway_not_loopback', '루프백이 아닌 api_origin')
  }
  await assert.rejects(connect(host.options), (error) => error.code === 'gateway_not_loopback')
  assert.deepEqual(host.scripts, [])
})
