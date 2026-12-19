'use strict'
// 게이트웨이 연결(Attach): 가짜 제어 소켓과 가짜 API 서버로 절차를 검증한다.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const http = require('node:http')
const net = require('node:net')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')

const { AttachError, TICKET_HEADER, apiRequest, controlSocketPath, identify } = require('../src/gateway-attach')

// 소켓 경로 한도 때문에 짧은 폴더를 쓴다.
function tempHome(t) {
  const dir = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()).length < 40 ? fs.realpathSync(os.tmpdir()) : '/tmp', 'hv-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

function listen(server, target) {
  return new Promise((resolve) => server.listen(target, resolve))
}

// 요청 한 줄을 받아 answer(request) 의 결과 한 줄을 주고 닫는 제어 소켓.
async function controlSocket(t, socketPath, answer) {
  const requests = []
  const server = net.createServer((socket) => {
    socket.setEncoding('utf8')
    socket.once('data', (line) => {
      const request = JSON.parse(line)
      requests.push(request)
      socket.end(`${JSON.stringify(answer(request))}\n`)
    })
  })
  await listen(server, socketPath)
  t.after(() => server.close())
  return requests
}

async function apiServer(t, handler) {
  const seen = []
  const server = http.createServer((request, response) => {
    seen.push({ method: request.method, url: request.url, headers: request.headers })
    handler(request, response)
  })
  await listen(server, { host: '127.0.0.1', port: 0 })
  t.after(() => server.close())
  return { origin: `http://127.0.0.1:${server.address().port}`, seen }
}

function gateway(home, origin, overrides = {}) {
  let tickets = 0
  return (request) => {
    if (request.verb === 'identify') {
      return {
        ok: true,
        result: { state: 'ready', instance_id: 'inst-1', hermes_home: home, api_origin: origin, ...overrides },
      }
    }
    if (request.verb === 'session-ticket') {
      tickets += 1
      return { ok: true, result: { ticket: `ticket-${tickets}` } }
    }
    return { ok: false, error: { code: 'unknown_verb' } }
  }
}

test('플러그인 API를 부를 때마다 새 티켓을 받아 헤더로 보낸다', async (t) => {
  const home = tempHome(t)
  const api = await apiServer(t, (request, response) => {
    response.setHeader('Content-Type', 'application/json')
    response.end(JSON.stringify({ ok: true }))
  })
  const requests = await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, api.origin))

  const first = await apiRequest(home, { path: '/api/plugins/haven-marketing/health' })
  const second = await apiRequest(home, { path: '/api/plugins/haven-marketing/health' })

  assert.deepEqual([first.status, first.json], [200, { ok: true }])
  assert.equal(second.status, 200)
  assert.deepEqual(api.seen.map((entry) => entry.headers[TICKET_HEADER.toLowerCase()]), ['ticket-1', 'ticket-2'])
  assert.equal(api.seen[0].url, '/api/plugins/haven-marketing/health')
  assert.equal(api.seen[0].headers.origin, undefined) // 게이트웨이는 Origin 이 붙은 요청을 거부한다
  const ticketRequest = requests.find((request) => request.verb === 'session-ticket')
  assert.deepEqual(ticketRequest.params, { profile_id: home, instance_id: 'inst-1', purpose: 'native-http' })
  assert.equal(ticketRequest.protocol, 1)
})

test('본문이 있으면 JSON 으로 보낸다', async (t) => {
  const home = tempHome(t)
  let received = ''
  const api = await apiServer(t, (request, response) => {
    request.on('data', (chunk) => (received += chunk))
    request.on('end', () => response.end('{}'))
  })
  await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, api.origin))

  await apiRequest(home, { method: 'POST', path: '/api/plugins/haven-marketing/x', body: { a: 1 } })

  assert.equal(api.seen[0].method, 'POST')
  assert.equal(api.seen[0].headers['content-type'], 'application/json')
  assert.equal(received, '{"a":1}')
})

test('JSON 이 아닌 응답은 본문 문자열만 준다', async (t) => {
  const home = tempHome(t)
  const api = await apiServer(t, (request, response) => {
    response.statusCode = 401
    response.end('unauthorized')
  })
  await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, api.origin))

  const reply = await apiRequest(home, { path: '/x' })
  assert.deepEqual([reply.status, reply.body, reply.json], [401, 'unauthorized', undefined])
})

test('게이트웨이가 꺼져 있으면 gateway_not_running', async (t) => {
  const home = tempHome(t)
  await assert.rejects(identify(home), (error) => error instanceof AttachError && error.code === 'gateway_not_running')
  // 소켓 파일만 남고 프로세스가 없는 경우
  fs.writeFileSync(path.join(home, 'gateway.sock'), '')
  await assert.rejects(identify(home), (error) => error.code === 'gateway_not_running')
})

test('준비되지 않은 게이트웨이에는 붙지 않는다', async (t) => {
  const home = tempHome(t)
  await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, 'http://127.0.0.1:1', { state: 'starting' }))
  await assert.rejects(identify(home), (error) => error.code === 'gateway_not_ready')
})

test('루프백이 아닌 주소를 알려 주는 게이트웨이에는 티켓을 보내지 않는다', async (t) => {
  const home = tempHome(t)
  const requests = await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, 'http://203.0.113.9:8000'))
  await assert.rejects(apiRequest(home, { path: '/x' }), (error) => error.code === 'gateway_not_loopback')
  assert.deepEqual(requests.map((request) => request.verb), ['identify'])
})

test('소켓이 거부하면 사유를 담아 실패한다', async (t) => {
  const home = tempHome(t)
  await controlSocket(t, path.join(home, 'gateway.sock'), () => ({ ok: false, error: { message: 'ticket denied' } }))
  await assert.rejects(identify(home), (error) => error.code === 'control_refused' && /ticket denied/.test(error.message))
})

test('경로가 길어 소켓이 다른 곳에 있으면 gateway.sock.path 를 따른다', async (t) => {
  const home = tempHome(t)
  const elsewhere = path.join(tempHome(t), 's.sock')
  fs.writeFileSync(path.join(home, 'gateway.sock.path'), `${elsewhere}\n`)
  assert.equal(controlSocketPath(home), elsewhere)
})

test('대화 기록은 게이트웨이가 맡은 해당 프로필의 티켓을 쓴다', async (t) => {
  const home = tempHome(t)
  const api = await apiServer(t, (_, response) => response.end('{}'))
  const served = { profile_id: 'agent-1', home: path.join(home, 'profiles', 'haven-cmo') }
  const requests = await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, api.origin, {
    served_profiles: [served],
  }))
  await apiRequest(home, { path: '/api/sessions/one/messages?profile=haven-cmo&inline_images=false' })
  assert.equal(requests.find((r) => r.verb === 'session-ticket').params.profile_id, served.profile_id)
  await assert.rejects(apiRequest(home, { path: '/api/sessions/one/messages?profile=haven-unknown' }),
    (error) => error.code === 'profile_not_served')
  assert.equal(api.seen.length, 1)
})

test('파일 요청은 PNG 바이트를 그대로 돌려주고 오류는 JSON으로 읽는다', async (t) => {
  const home = tempHome(t)
  const png = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10, 255])
  const api = await apiServer(t, (request, response) => {
    if (request.url === '/image') return response.end(png)
    response.statusCode = 409
    response.end(JSON.stringify({ error: '소재가 바뀌었습니다.' }))
  })
  await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, api.origin))
  assert.deepEqual((await apiRequest(home, { path: '/image', file: true })).body, png)
  assert.equal((await apiRequest(home, { path: '/missing', file: true })).json.error, '소재가 바뀌었습니다.')
})

test('모델과 로그인 상속 확인은 프로필 티켓을 받고 무응답이면 끝낸다', async t => {
  const home = tempHome(t)
  const api = await apiServer(t, (req, res) => {
    if (req.url.startsWith('/api/model/info')) res.end('{}')
  })
  const requests = await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, api.origin, {
    served_profiles: [{ home: path.join(home, 'profiles', 'haven-cmo'), profile_id: 'cmo' }],
  }))
  await apiRequest(home, { path: '/api/model/info?profile=haven-cmo' })
  await assert.rejects(apiRequest(home, { path: '/api/providers/oauth?profile=haven-cmo', timeoutMs: 25 }),
    { code: 'http_failed' })
  assert.deepEqual(requests.filter(r => r.verb === 'session-ticket').map(r => r.params.profile_id), ['cmo', 'cmo'])
})

test('사용자가 등록한 프로필의 대화만 실행 연결 후에도 같은 세션으로 이어 보낸다', async t => {
  const { chat } = require('../src/ui-bridge')
  const home = tempHome(t)
  const profile = 'haven-cmo'
  const turn = { profile, project: 'acme', session: 'talk', text: '계속' }
  const original = { session_id: 'talk', agent: profile, run_id: null, direct: true }
  const threads = [
    original,
    { ...original, run_id: 'run', direct: false },
    { ...original, session_id: 'worker', direct: false },
    { ...original, session_id: 'other', agent: 'haven-researcher' }
  ]
  const api = await apiServer(t, (req, res) => {
    res.end(JSON.stringify(req.url.endsWith('/agents') ? { agents: [{ profile, installed: true }] } : { threads }))
  })
  const served = { profile_id: 'cm', home: path.join(home, 'profiles', profile) }
  await controlSocket(t, path.join(home, 'gateway.sock'), gateway(home, api.origin, { served_profiles: [served] }))
  const calls = []
  const socket = globalThis.WebSocket
  t.after(() => { globalThis.WebSocket = socket })
  globalThis.WebSocket = class {
    constructor() { queueMicrotask(() => this.receive({ method: 'gateway.ready' })) }
    receive(msg) { this.onmessage({ data: JSON.stringify(msg) }) }
    close() {}
    send(line) {
      const { id, method, params } = JSON.parse(line)
      calls.push([method, params.session_id])
      this.receive({ id, result: {} })
      if (method === 'prompt.submit') this.receive({ method: 'message.complete', params: { session_id: params.session_id } })
    }
  }
  assert.equal(await chat(home, turn), 'talk')
  for (const session of ['worker', 'other'])
    await assert.rejects(chat(home, { ...turn, session }), /직접 시작한 대화/)
  assert.deepEqual(calls, [['session.resume', 'talk'], ['prompt.submit', 'talk']])
})
