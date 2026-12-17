'use strict'
// 게이트웨이 마련 순서: 연결 → (없으면) 설치 → 기동 → 기다림.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')

const { AttachError } = require('../src/gateway-attach')
const { connect, havenPaths, restart, samplePending } = require('../src/runtime')

const IDENTITY = { state: 'ready', api_origin: 'http://127.0.0.1:5000' }

function tempHome(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'hv-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

// 준비 스크립트가 끝까지 갔을 때 남는 것: 설치 기록과 잠금 표식.
function markPrepared(home, { record = true, lock = true } = {}) {
  const paths = havenPaths(home)
  fs.mkdirSync(path.dirname(paths.lockMarker), { recursive: true })
  if (record) fs.writeFileSync(paths.installRecord, '{}')
  if (lock) fs.writeFileSync(paths.lockMarker, 'haven\n')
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
      if (path.basename(script) === 'haven-bootstrap.sh') markPrepared(home)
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
    lockMarker: '/h/.haven/runtime/.managed',
    appData: '/h/.haven/app',
    plugin: '/h/.haven/plugin',
    sampleProject: '/h/.haven/workspaces/sample',
    sampleMark: '/h/.haven/sample.json',
  })
})

// 배포 묶음의 표시(scripts/build-plugin.sh 가 쓰는 내용 해시).
function markBuild(dir, digest) {
  fs.mkdirSync(dir, { recursive: true })
  fs.writeFileSync(path.join(dir, '.haven-plugin-build'), `${digest}\n`)
}

test('앱에 든 플러그인이 복사해 둔 것과 다르면, 떠 있어도 내리고 다시 맞춘 뒤 띄운다', async (t) => {
  const home = tempHome(t)
  markPrepared(home)
  const bundledPlugin = path.join(home, 'Haven.app', 'plugin')
  markBuild(bundledPlugin, 'new')
  markBuild(havenPaths(home).plugin, 'old')
  const host = fakeHost(home, { running: true })
  const connection = await connect({ ...host.options, bundledPlugin })
  assert.equal(connection.mode, 'updated')
  assert.deepEqual(host.scripts, [['hermes-stop.sh'], ['haven-bootstrap.sh'], ['hermes-start.sh', '--no-wait']])
})

test('샘플이 없어도 준비는 끝난 것이다: 게이트웨이를 내리거나 준비 스크립트를 다시 돌리지 않는다', async (t) => {
  // 사람이 샘플을 지웠거나 아직 넣지 못했다. 샘플은 준비 뒤에 따로 넣는다(setup-flow.js): 샘플 때문에 런타임을 다시 맞추지 않는다.
  const up = tempHome(t)
  markPrepared(up)
  fs.writeFileSync(havenPaths(up).sampleMark, '{"state": "seeded"}\n')
  const running = fakeHost(up, { running: true })
  assert.equal((await connect(running.options)).mode, 'attached')
  assert.deepEqual(running.scripts, [])

  const down = tempHome(t)
  markPrepared(down)
  const stopped = fakeHost(down)
  assert.equal((await connect(stopped.options)).mode, 'started')
  assert.deepEqual(stopped.scripts, [['hermes-start.sh', '--no-wait']])
})

test('샘플을 넣어 볼 때: 넣었다는(또는 건너뛴) 표식도 없고 그 이름의 프로젝트도 없을 때뿐이다', (t) => {
  const home = tempHome(t)
  const paths = havenPaths(home)
  fs.mkdirSync(paths.havenHome, { recursive: true })
  assert.equal(samplePending(paths), true)
  fs.mkdirSync(paths.sampleProject, { recursive: true })
  assert.equal(samplePending(paths), false, '샘플이든 사람의 프로젝트든 그 이름이 있으면 넣지 않는다')
  fs.rmSync(paths.sampleProject, { recursive: true })
  fs.writeFileSync(paths.sampleMark, '{"state": "seeded"}\n')
  assert.equal(samplePending(paths), false, '표식이 있는데 프로젝트가 없으면 사람이 지운 것이다')
})

test('앱에 든 플러그인이 복사해 둔 것과 같으면 떠 있는 게이트웨이를 건드리지 않는다', async (t) => {
  const home = tempHome(t)
  markPrepared(home)
  const bundledPlugin = path.join(home, 'Haven.app', 'plugin')
  markBuild(bundledPlugin, 'same')
  markBuild(havenPaths(home).plugin, 'same')
  const host = fakeHost(home, { running: true })
  assert.equal((await connect({ ...host.options, bundledPlugin })).mode, 'attached')
  assert.deepEqual(host.scripts, [])
})

test('사용자의 Hermes 에 붙을 때는 앱의 플러그인이 달라도 아무것도 내리거나 바꾸지 않는다', async (t) => {
  const home = tempHome(t)
  markPrepared(home)
  const bundledPlugin = path.join(home, 'Haven.app', 'plugin')
  markBuild(bundledPlugin, 'new')
  const host = fakeHost(home, { running: true })
  assert.equal((await connect({ ...host.options, bundledPlugin, attachTo: '/users/hermes' })).mode, 'attached')
  assert.deepEqual(host.scripts, [])
})

test('다시 시작은 내리고 띄운 뒤 새 연결 정보를 돌려준다', async (t) => {
  const home = tempHome(t)
  const host = fakeHost(home)
  assert.deepEqual(await restart(host.options), IDENTITY)
  assert.deepEqual(host.scripts, [['hermes-stop.sh'], ['hermes-start.sh', '--no-wait']])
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
  markPrepared(home)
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

test('준비가 도중에 끊긴 런타임은 띄우기 전에 준비 스크립트를 다시 돌린다', async (t) => {
  // 설치 기록은 Haven 설정이 쓰기 시작할 때 생긴다. 프로필을 만들다 끊기면 기록만 있고 잠금 표식이 없다.
  for (const left of [{ lock: false }, { record: false }]) {
    const home = tempHome(t)
    markPrepared(home, left)
    const host = fakeHost(home)
    const connection = await connect(host.options)
    assert.equal(connection.mode, 'installed')
    assert.deepEqual(host.scripts, [['haven-bootstrap.sh'], ['hermes-start.sh', '--no-wait']])
  }
})

test('준비 스크립트의 인증 오류 원문은 진행 로그와 예외에 남지 않는다', async t => {
  const { runScript } = require('../src/runtime')
  const home = tempHome(t)
  const script = path.join(home, 'haven-bootstrap.sh')
  const leak = 'ABCD-1234 login@example.org dummy-oauth-value'
  fs.writeFileSync(script, 'echo "haven: 설치 단계 config"\necho "' + leak + '"\necho "' + leak + '" >&2\nexit 1\n')
  const progress = []
  await assert.rejects(runScript(script, [], { env: { HOME: home }, onLine: line => progress.push(line) }),
    error => error.code === 'script_failed' && !error.message.includes(leak))
  assert.deepEqual(progress, ['haven: 설치 단계 config'])
})

test('모델·주소·키 입력은 Hermes 프로세스 인자에 포함되지 않는다', () => {
  const { spawnSync } = require('node:child_process')
  const scripts = path.resolve(__dirname, '../../scripts')
  const home = spawnSync('bash', [path.join(scripts, 'new-home.sh')], { encoding: 'utf8' }).stdout.trim()
  assert.ok(home)
  try {
    const bin = path.join(home, '.haven/runtime/hermes-agent/.hermes/bin/hermes')
    fs.mkdirSync(path.dirname(bin), { recursive: true })
    fs.writeFileSync(bin, '#!/bin/bash\nfor arg in "$@"; do [[ "$arg" == *sensitive* ]] && exit 1; done\n' +
      '[[ "$HAVEN_MODEL_NAME" == sensitive-model && "$HAVEN_MODEL_BASE_URL" == https://sensitive-url && "$HAVEN_MODEL_API_KEY" == sensitive-key ]]\n', { mode: 0o700 })
    for (const args of [[], ['subscribe']]) {
      const result = spawnSync('bash', [path.join(scripts, 'hermes-model.sh'), ...args], { env: {
        HOME: home, PATH: process.env.PATH, HAVEN_MODEL_PROVIDER: 'nous', HAVEN_MODEL_NAME: 'sensitive-model',
        HAVEN_MODEL_BASE_URL: 'https://sensitive-url', HAVEN_MODEL_API_KEY: 'sensitive-key',
      } })
      assert.equal(result.status, 0)
    }
  } finally {
    assert.equal(spawnSync('bash', [path.join(scripts, 'remove-temp.sh'), home]).status, 0)
  }
})
