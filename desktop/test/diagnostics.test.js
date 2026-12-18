'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')
const { runScript, connect, havenPaths } = require('../src/runtime')
const { AttachError } = require('../src/gateway-attach')
const { connectModel } = require('../src/setup-flow')
const { signInService } = require('../src/signin')

function fixture(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'hv-'))
  t.after(() => fs.rmSync(home, { recursive: true, force: true }))
  const { hermesHome } = havenPaths(home)
  const log = path.join(hermesHome, 'haven-start.jsonl')
  const script = (name, body) => {
    const file = path.join(home, name + '.sh')
    fs.writeFileSync(file, body)
    return file
  }
  return { home, log, script, env: { HOME: home },
    records: () => fs.readFileSync(log, 'utf8').trim().split('\n').map(line => JSON.parse(line)) }
}

test('설치와 샘플 실패는 원문 없이 단계와 종료 사유만 기록한다', async t => {
  const { script, env, records, log } = fixture(t)
  const install = script('haven-bootstrap', 'echo "haven: 설치 단계 repository"\necho "curl: (6) https://host/?secret" >&2\nexit 6')
  const sample = script('hermes-sample', 'echo "✗ 샘플 자료가 secret 의 secret 검사를 통과하지 못했다: secret" >&2\nexit 1')
  for (const file of [install, sample]) await assert.rejects(runScript(file, [], { env }))
  assert.deepEqual(records(), [
    { step: 'install', stage: 'repository', exit: 6, kind: 'network' },
    { step: 'sample', exit: 1, kind: 'validation' },
  ])
  assert.equal(fs.statSync(log).mode & 0o777, 0o600)
  fs.chmodSync(log, 0o644)
  fs.truncateSync(log, 65536)
  await assert.rejects(runScript(sample, [], { env }))
  assert.equal(fs.statSync(log).mode & 0o777, 0o600)
  assert.deepEqual(records(), [{ step: 'sample', exit: 1, kind: 'validation' }])
  fs.unlinkSync(log)
  fs.symlinkSync(install, log)
  const before = fs.readFileSync(install)
  await assert.rejects(runScript(sample, [], { env }), { code: 'script_failed' })
  assert.deepEqual(fs.readFileSync(install), before)
})

test('게이트웨이가 시간 안에 뜨지 않으면 마지막 제어 오류의 종류만 기록한다', async t => {
  const { home, records } = fixture(t)
  await assert.rejects(connect({
    home, scriptsDir: home, run: async () => {}, gatewayWaitMs: 20,
    identifyGateway: async () => { throw new AttachError('gateway_not_running', 'secret') },
  }), { code: 'gateway_timeout' })
  assert.deepEqual(records(), [{ step: 'gateway', kind: 'timeout', cause: 'gateway_not_running' }])
})

for (const [http, kind] of [[401, 'auth'], [503, 'http'], [null, 'network']]) {
  test('키 시험 오류를 구분해 화면에 전달한다 · ' + kind, async t => {
    const { home, script, records } = fixture(t)
    const status = http ? ': HTTP ' + http : ''
    script('hermes-model', 'echo "입력 원문"\necho "✗ 모델 연결을 확인하지 못했다' + status +
      '. 주소·모델 이름·키를 확인한다" >&2\necho "$HAVEN_MODEL_API_KEY" >&2\nexit 1')
    const service = signInService({ home, scriptsDir: home })
    const ui = { model: async error => {
      if (!error) return { key: 'secret', model: 'local', baseUrl: 'http://localhost' }
      assert.equal(error, kind)
      return null
    } }
    await connectModel({ ui, saveModel: service.saveModel, modelLater: () => {} })
    assert.deepEqual(records(), [{ step: 'key', exit: 1, kind, ...(http && { http }) }])
  })
}

test('잠긴 게이트웨이가 바로 종료되면 출력 없이 종료 코드만 남긴다', async () => {
  const { execFileSync } = require('node:child_process')
  const scripts = path.resolve(__dirname, '../../scripts')
  const home = execFileSync(path.join(scripts, 'new-home.sh'), { encoding: 'utf8' }).trim()
  const root = havenPaths(home).hermesHome
  const bin = path.join(root, 'hermes-agent/.hermes/bin/hermes')
  const env = { HOME: home, PATH: process.env.PATH }
  try {
    fs.mkdirSync(path.dirname(bin), { recursive: true })
    fs.writeFileSync(path.join(root, '.managed'), 'haven')
    const start = path.join(scripts, 'hermes-start.sh')
    await assert.rejects(runScript(start, ['--no-wait'], { env }), { kind: 'missing' })
    fs.writeFileSync(bin, '#!/bin/bash\necho secret >&2\nexit 17\n', { mode: 0o700 })
    assert.throws(() => execFileSync(start, { env, stdio: 'ignore', timeout: 10000 }), { status: 1 })
    const lines = fs.readFileSync(path.join(root, 'haven-start.jsonl'), 'utf8')
    assert.deepEqual(lines.trim().split('\n').map(line => JSON.parse(line)), [
      { step: 'gateway', exit: 127, kind: 'missing' },
      { step: 'gateway', exit: 17, kind: 'exit' },
    ])
    assert.ok(!fs.existsSync(path.join(root, 'logs/haven-gateway.out')))
  } finally {
    execFileSync(path.join(scripts, 'remove-temp.sh'), [home])
  }
})
