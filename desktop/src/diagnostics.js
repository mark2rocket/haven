'use strict'

const fs = require('node:fs')
const path = require('node:path')

const LIMIT = 64 * 1024
const STAGE = /^haven: 설치 단계 (prerequisites|repository|venv|python-deps|config|products|setup|gateway|complete|profiles)$/
const STEPS = new Map([
  ['haven-bootstrap.sh', 'install'], ['hermes-sample.sh', 'sample'],
  ['hermes-start.sh', 'gateway'], ['hermes-stop.sh', 'stop'], ['hermes-model.sh', 'model'],
])

// 원문을 고쳐 쓰지 않는다. 이 모듈에서 만든 고정 필드와 숫자만 직렬화한다.
function append(root, record) {
  if (!root) return
  let fd
  try {
    const line = JSON.stringify(record) + '\n'
    for (const dir of [path.dirname(root), root]) {
      if (!fs.existsSync(dir)) fs.mkdirSync(dir, { mode: 0o700 })
      if (!fs.lstatSync(dir).isDirectory()) return
    }
    const { O_APPEND, O_CREAT, O_NOFOLLOW, O_NONBLOCK, O_WRONLY } = fs.constants
    fd = fs.openSync(path.join(root, 'haven-start.jsonl'), O_APPEND | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_WRONLY, 0o600)
    const info = fs.fstatSync(fd)
    if (!info.isFile() || info.nlink !== 1) return
    fs.fchmodSync(fd, 0o600)
    if (info.size + Buffer.byteLength(line) > LIMIT) fs.ftruncateSync(fd)
    fs.writeSync(fd, line)
  } catch {
    // 공간 부족·권한 오류가 원래의 실패와 복구 동작을 바꾸지 않게 한다.
  } finally {
    if (fd !== undefined) fs.closeSync(fd)
  }
}

function scriptFailure(root, script, args) {
  let step = STEPS.get(path.basename(script))
  if (step === 'model' && !args.length) step = 'key'
  let stage, kind, http
  return {
    inspect(line) {
      if (step === 'install') {
        const match = STAGE.exec(line)
        if (match) {
          stage = match[1]
          return true
        }
        if (/^curl: \((5|6|7|28|35|60)\)|Could not resolve host|Failed to connect/.test(line)) kind = 'network'
      }
      if (step === 'sample') {
        if (/^✗ 샘플( 자료가|의) /.test(line)) kind = 'validation'
        if (line.startsWith('✗ ') && line.includes('건드리지 않는다. 옮기거나 지우면')) kind = 'conflict'
      }
      if (step === 'key') {
        const match = /^✗ 모델 연결을 확인하지 못했다(?:: HTTP ([45]\d\d))?\. 주소·모델 이름·키를 확인한다$/.exec(line)
        if (match) {
          http = Number(match[1]) || undefined
          kind = !http ? 'network' : [401, 403].includes(http) ? 'auth' : 'http'
        }
      }
    },
    record(code) {
      const exit = Number.isInteger(code) ? code : undefined
      kind ||= exit === 127 ? 'missing' : exit === 126 ? 'permission' : exit === undefined ? 'interrupted' : 'exit'
      if (step) append(root, { step, stage, exit, kind, http })
      return kind
    },
  }
}

function gatewayTimeout(root, code) {
  const known = ['gateway_not_running', 'gateway_not_ready', 'gateway_not_loopback',
    'control_timeout', 'control_bad_reply', 'control_refused']
  append(root, { step: 'gateway', kind: 'timeout', cause: known.includes(code) ? code : undefined })
}

module.exports = { scriptFailure, gatewayTimeout }

// 직접 실행한 hermes-start.sh는 앱 대신 스스로 게이트웨이를 기다린다.
if (require.main === module) {
  const root = process.env.HERMES_HOME
  const reason = process.argv[2]
  if (reason === 'timeout') gatewayTimeout(root)
  else if (/^\d{1,3}$/.test(reason)) scriptFailure(root, 'hermes-start.sh', []).record(Number(reason))
}
