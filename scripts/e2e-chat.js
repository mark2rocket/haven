#!/usr/bin/env node
'use strict'
// 앱 채팅 경로(`/api/ws`, JSON-RPC)로 한 턴을 보낸다. Haven 앱이 채팅을 붙이는 것과 같은 길이다.
//
//   HERMES_HOME=<루트 홈> node scripts/e2e-chat.js <프로필> <보낼 글> [--link <프로젝트> | --session <세션 ID>]
//
// 세션을 만들고(--link 가 있으면 첫 메시지 전에 Haven 프로젝트에 잇고, --session 이 있으면 그 세션을 이어) 글을 보낸 뒤, 턴이 끝나면
// { session_id, text, status, tools[] } 를 JSON 으로 출력한다. 프로필은 session.create 의 profile 로 고른다(Hermes 데스크톱과 같다).

const net = require('node:net')
const { apiRequest, controlSocketPath, identify } = require('../desktop/src/gateway-attach')

const TURN_TIMEOUT_MS = 120000

function control(socketPath, verb, params) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(socketPath)
    let buffer = ''
    socket.setEncoding('utf8')
    socket.on('connect', () => socket.write(`${JSON.stringify({ protocol: 1, id: 1, verb, params })}\n`))
    socket.on('data', (chunk) => (buffer += chunk))
    socket.on('error', reject)
    socket.on('close', () => {
      const reply = JSON.parse(buffer)
      if (reply.ok) resolve(reply.result)
      else reject(new Error(`${verb} 거부: ${JSON.stringify(reply.error)}`))
    })
  })
}

async function main() {
  const [profile, text, ...rest] = process.argv.slice(2)
  const project = rest[0] === '--link' ? rest[1] : null
  const existing = rest[0] === '--session' ? rest[1] : null
  const hermesHome = process.env.HERMES_HOME
  if (!hermesHome || !profile || !text) throw new Error('사용법: HERMES_HOME=… e2e-chat.js <프로필> <글> [--link <프로젝트>]')
  const identity = await identify(hermesHome)
  const { ticket } = await control(controlSocketPath(hermesHome), 'session-ticket', {
    profile_id: identity.hermes_home,
    instance_id: identity.instance_id,
    purpose: 'interactive',
    scope: 'host', // 한 소켓에서 이 게이트웨이가 맡는 프로필을 골라 쓴다(Hermes 데스크톱의 방식)
  })
  const url = `${identity.api_origin.replace(/^http/, 'ws')}/api/ws`
  const socket = new WebSocket(url, ['hermes-gateway-v1', `hermes-gateway-ticket.${ticket}`])
  const tools = []
  let sessionId = null
  let nextId = 1
  const pending = new Map()
  const call = (method, params) =>
    new Promise((resolve, reject) => {
      const id = nextId++
      pending.set(id, { resolve, reject })
      socket.send(JSON.stringify({ jsonrpc: '2.0', id, method, params }))
    })

  const result = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('턴이 시간 안에 끝나지 않았다')), TURN_TIMEOUT_MS)
    socket.addEventListener('error', () => reject(new Error(`WebSocket 연결 실패: ${url}`)))
    socket.addEventListener('close', (event) => reject(new Error(`WebSocket 이 닫혔다: ${event.code} ${event.reason}`)))
    socket.addEventListener('message', async (event) => {
      const message = JSON.parse(event.data)
      try {
        if (message.id !== undefined && pending.has(message.id)) {
          const waiter = pending.get(message.id)
          pending.delete(message.id)
          if (message.error) waiter.reject(new Error(JSON.stringify(message.error)))
          else waiter.resolve(message.result)
          return
        }
        const kind = message.method === 'event' ? message.params?.type : message.method
        const payload = message.method === 'event' ? message.params?.payload : message.params
        if (kind === 'gateway.ready') {
          sessionId = existing ?? (await call('session.create', { request_id: `e2e-${Date.now()}`, source: 'gui', profile })).session_id
          if (project) {
            const linked = await apiRequest(hermesHome, {
              method: 'POST',
              path: `/api/plugins/haven-marketing/projects/${project}/threads`,
              body: { session_id: sessionId, agent: profile },
            })
            if (linked.status !== 200) throw new Error(`세션을 프로젝트에 잇지 못했다: ${linked.body}`)
          }
          await call('session.resume', { session_id: sessionId, profile }) // 구독: 이 연결이 턴의 이벤트를 받는다
          await call('prompt.submit', { session_id: sessionId, text, submission_id: `e2e-${Date.now()}`, profile })
        } else if (kind === 'tool.start' || kind === 'tool.complete') {
          tools.push({ event: kind, name: payload?.name ?? payload?.tool_name ?? null })
        } else if (kind === 'message.complete') {
          clearTimeout(timer)
          resolve({ session_id: sessionId, text: payload?.text ?? null, status: payload?.status ?? null, tools })
        }
      } catch (error) {
        reject(error)
      }
    })
  })
  socket.close()
  console.log(JSON.stringify(result))
}

main().then(
  () => process.exit(0),
  (error) => {
    console.error(error.message)
    process.exit(1)
  },
)
