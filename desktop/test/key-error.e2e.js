'use strict'
// 새 HOME에서 scripts/haven-bootstrap.sh 직후 실행한다. 게이트웨이와 외부 공급자는 쓰지 않는다.
const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')
const { once } = require('node:events')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { signInService } = require('../src/signin')
const { havenPaths } = require('../src/runtime')
const { refusal } = require('../src/setup-flow')

const home = process.env.HOME
assert.match(home, /^\/(private\/)?tmp\/hv-\w{6}$/)
assert.equal(fs.realpathSync(home), home)
const { hermesHome } = havenPaths(home)
assert.equal(fs.readlinkSync(path.join(hermesHome, 'plugins/haven-marketing')), path.resolve(__dirname, '../../plugin'))
const key = randomUUID()
const code = randomUUID().slice(0, 13)
const email = randomUUID() + '@example.invalid'
const token = randomUUID()
const model = randomUUID()
const secrets = [key, code, email, token, model]
let received = false
const server = http.createServer((request, response) => {
  assert.ok(request.headers.authorization === 'Bearer ' + key)
  received = true
  response.writeHead(401, { 'Content-Type': 'application/json' })
  response.end(JSON.stringify({ error: secrets.join(' ') }))
})

function scan(dir) {
  for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
    const file = path.join(dir, item.name)
    if (item.isDirectory()) scan(file)
    const bytes = item.isFile() ? fs.readFileSync(file) : item.isSymbolicLink() ? fs.readlinkSync(file) : ''
    assert.ok(!secrets.some(value => item.name.includes(value) || bytes.includes(value)), '임시 HOME에 비밀이 남았다')
  }
}

async function main() {
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const env = { ...process.env, HTTP_PROXY: 'http://127.0.0.1:1', HTTPS_PROXY: 'http://127.0.0.1:1', NO_PROXY: '127.0.0.1' }
  const service = signInService({ home, scriptsDir: path.resolve(__dirname, '../../scripts'), env })
  const baseUrl = 'http://127.0.0.1:' + server.address().port
  for (const kind of ['auth', 'network']) {
    await assert.rejects(service.saveModel({ key, model, baseUrl }), error => refusal(error) === kind)
    if (server.listening) await new Promise(resolve => server.close(resolve))
  }
  assert.ok(received)
  const log = fs.readFileSync(path.join(hermesHome, 'haven-start.jsonl'), 'utf8')
  assert.deepEqual(log.trim().split('\n').map(line => JSON.parse(line).kind), ['auth', 'network'])
  scan(home)
  console.log('키 거부·연결 실패 구분 및 HOME 전체 비밀 잔존 검사 통과')
}

main().finally(() => server.close())
