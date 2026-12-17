'use strict'
// 실행 중인 Hermes 게이트웨이에 연결(Attach)한다.
//
// 절차(Hermes 데스크톱의 apps/desktop/electron/local-gateway.ts 와 같다):
//   1. HERMES_HOME 의 제어 소켓에 `identify` 를 보내 instance_id 와 api_origin 을 받는다.
//   2. 같은 소켓에 `session-ticket`(purpose=native-http)을 보내 1회용 티켓을 받는다.
//   3. api_origin 에 `X-Hermes-Gateway-Ticket` 헤더로 요청한다. 티켓은 요청마다 새로 받는다.
//
// 게이트웨이는 Origin 헤더가 붙은 요청을 거부하므로 fetch 가 아니라 node:http 를 쓴다.
// 포트는 항상 소켓이 알려 준 api_origin 에서 읽는다(고정 포트를 가정하면 다른 Hermes 에 닿을 수 있다).

const fs = require('node:fs')
const http = require('node:http')
const net = require('node:net')
const path = require('node:path')

const CONTROL_PROTOCOL = 1
const TICKET_HEADER = 'X-Hermes-Gateway-Ticket'
const TICKET_PURPOSE = 'native-http'
const SOCKET_TIMEOUT_MS = 5000

class AttachError extends Error {
  constructor(code, message) {
    super(message)
    this.name = 'AttachError'
    this.code = code
  }
}

// 소켓 경로가 유닉스 소켓 한도를 넘으면 Hermes 는 짧은 경로에 소켓을 만들고
// 실제 위치를 gateway.sock.path 에 적어 둔다.
function controlSocketPath(hermesHome) {
  if (process.platform === 'win32') {
    throw new AttachError('unsupported_platform', 'Windows 이름 있는 파이프 연결은 MVP 범위 밖이다')
  }
  const direct = path.join(hermesHome, 'gateway.sock')
  if (fs.existsSync(direct)) return direct
  const pointer = path.join(hermesHome, 'gateway.sock.path')
  if (fs.existsSync(pointer)) return fs.readFileSync(pointer, 'utf8').trim()
  throw new AttachError('gateway_not_running', `제어 소켓이 없다: ${direct}`)
}

// 제어 소켓은 요청 한 줄을 받고 응답 한 줄을 준 뒤 닫는다.
function controlRequest(socketPath, verb, params) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(socketPath)
    let buffer = ''
    socket.setEncoding('utf8')
    socket.setTimeout(SOCKET_TIMEOUT_MS, () => {
      socket.destroy(new AttachError('control_timeout', `제어 소켓 응답이 없다: ${verb}`))
    })
    socket.on('connect', () => {
      socket.write(`${JSON.stringify({ protocol: CONTROL_PROTOCOL, id: 1, verb, params })}\n`)
    })
    socket.on('data', (chunk) => {
      buffer += chunk
    })
    socket.on('error', (error) => {
      reject(error instanceof AttachError ? error : new AttachError('gateway_not_running', error.message))
    })
    socket.on('close', () => {
      let reply
      try {
        reply = JSON.parse(buffer)
      } catch {
        reject(new AttachError('control_bad_reply', `제어 소켓 응답을 읽지 못했다: ${verb}`))
        return
      }
      if (!reply.ok) {
        const detail = reply.error && (reply.error.message || reply.error.code || JSON.stringify(reply.error))
        reject(new AttachError('control_refused', `${verb} 거부: ${detail || 'unknown'}`))
        return
      }
      resolve(reply.result)
    })
  })
}

function isLoopbackOrigin(origin) {
  try {
    const url = new URL(origin)
    return url.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
  } catch {
    return false
  }
}

async function identify(hermesHome) {
  const identity = await controlRequest(controlSocketPath(hermesHome), 'identify')
  if (identity.state !== 'ready') {
    throw new AttachError('gateway_not_ready', `게이트웨이 상태: ${identity.state}`)
  }
  if (!isLoopbackOrigin(identity.api_origin)) {
    throw new AttachError('gateway_not_loopback', `루프백이 아닌 api_origin: ${identity.api_origin}`)
  }
  return identity
}

async function mintTicket(hermesHome, identity, { profile, interactive = false } = {}) {
  // 기록과 대화는 해당 프로필의 티켓으로만 연다. 루트 티켓은 다른 프로필에 통하지 않는다.
  let profileId = identity.hermes_home
  if (profile) {
    const target = path.join(identity.hermes_home, 'profiles', profile)
    const served = identity.served_profiles?.find((entry) => entry.home === target)
    if (!/^haven-[a-z0-9-]+$/.test(profile) || !served) {
      throw new AttachError('profile_not_served', '게이트웨이에서 이 에이전트를 찾을 수 없습니다.')
    }
    profileId = served.profile_id
  }
  const result = await controlRequest(controlSocketPath(hermesHome), 'session-ticket', {
    profile_id: profileId,
    instance_id: identity.instance_id,
    purpose: interactive ? 'interactive' : TICKET_PURPOSE,
  })
  return result.ticket
}

function httpRequest(origin, { method, requestPath, headers, body, timeoutMs }) {
  return new Promise((resolve, reject) => {
    const url = new URL(requestPath, origin)
    const payload = body === undefined ? null : Buffer.from(JSON.stringify(body))
    const request = http.request(
      url,
      {
        method,
        headers: {
          ...headers,
          ...(payload ? { 'Content-Type': 'application/json', 'Content-Length': payload.length } : {}),
        },
      },
      (response) => {
        const chunks = []
        response.on('error', reject)
        response.on('data', (chunk) => chunks.push(chunk))
        response.on('end', () => {
          resolve({ status: response.statusCode, body: Buffer.concat(chunks) })
        })
      },
    )
    request.on('error', (error) => reject(new AttachError('http_failed', error.message)))
    if (timeoutMs) request.setTimeout(timeoutMs, () => request.destroy(new Error('timeout')))
    if (payload) request.write(payload)
    request.end()
  })
}

// 플러그인 API 한 번 호출. 반환: { status, body(파일 성공 시 Buffer, 그 외 문자열), json(파싱되면) }.
async function apiRequest(hermesHome, { method = 'GET', path: requestPath, body, timeoutMs, file = false } = {}) {
  const identity = await identify(hermesHome)
  const profile = (requestPath.startsWith('/api/sessions/') || requestPath.startsWith('/api/model/info?') ||
    requestPath.startsWith('/api/providers/oauth?'))
    ? new URL(requestPath, identity.api_origin).searchParams.get('profile')
    : null
  const ticket = await mintTicket(hermesHome, identity, { profile })
  const response = await httpRequest(identity.api_origin, {
    method,
    requestPath,
    timeoutMs,
    headers: { [TICKET_HEADER]: ticket },
    body,
  })
  if (file && response.status >= 200 && response.status < 300) return response
  response.body = response.body.toString('utf8')
  let json
  try {
    json = JSON.parse(response.body)
  } catch {
    json = undefined
  }
  return { ...response, json }
}

module.exports = { AttachError, TICKET_HEADER, apiRequest, controlSocketPath, identify, mintTicket }
