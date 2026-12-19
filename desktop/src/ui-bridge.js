'use strict'
const { apiRequest, identify, mintTicket, TICKET_HEADER } = require('./gateway-attach')
const API = '/api/plugins/haven-marketing'
const PAGE = '/dashboard-plugins/haven-marketing/dist/haven.html'

function apiPath(path, method) {
  if (method === 'POST' && ['/calc/mix.allocate', '/calc/mix.forecast'].includes(path)) return API + path
  if (
    method === 'GET' &&
    typeof path === 'string' &&
    (path === '/api/plugins/kanban/board' ||
      /^\/api\/sessions\/[\w-]+\/messages\?profile=haven-[a-z0-9-]+&inline_images=false(?:&order=oldest&limit=8)?$/.test(path))
  )
    return path
  if (
    typeof path !== 'string' ||
    !/^\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*(?:\.(?:csv|html))?(?:\?[\w%=&-]+)?$/.test(path) ||
    !['GET', 'POST', 'PATCH', 'PUT'].includes(method)
  )
    throw new Error('요청 경로 또는 메서드가 올바르지 않습니다.')
  return API + path
}

// 티켓은 메인 프로세스 안에서 한 번만 쓴다. 창에는 데이터 변경 신호만 보낸다.
function watchEvents(hermesHome, notify) {
  let stopped = false,
    socket,
    timer
  async function connect() {
    try {
      const identity = await identify(hermesHome)
      const ticket = await mintTicket(hermesHome, identity)
      if (stopped) return
      socket = new WebSocket(identity.api_origin.replace(/^http/, 'ws') + API + '/events', {
        headers: { [TICKET_HEADER]: ticket }
      })
      socket.onopen = () => notify('open')
      socket.onmessage = () => notify('change')
      socket.onerror = () => socket.close()
      socket.onclose = retry
    } catch {
      retry()
    }
  }
  function retry() {
    if (stopped) return
    notify('offline')
    timer = setTimeout(connect, 5000)
  }
  connect()
  return () => {
    stopped = true
    clearTimeout(timer)
    socket?.close()
  }
}
async function chat(home, turn) {
  const { project, profile, text, session } = turn
  if (
    typeof project !== 'string' ||
    !/^[a-z0-9_-]+$/.test(project) ||
    typeof text !== 'string' ||
    !text.trim()
  )
    throw new Error('프로젝트와 메시지를 확인하세요.')
  async function request(path, method = 'GET', body) {
    const response = await apiRequest(home, { path: apiPath(path, method), method, body })
    if (response.status !== 200) throw new Error(response.json?.error || '대화 연결을 확인하지 못했습니다.')
    return response.json
  }
  const { agents } = await request('/agents')
  if (!agents.some((a) => a.profile === profile && a.installed && !a.disabled))
    throw new Error('켜진 에이전트를 선택하세요.')
  if (session) {
    const { threads } = await request('/projects/' + project + '/threads')
    if (!threads.some((t) => t.agent === profile && t.session_id === session && t.direct === true))
      throw new Error('직접 시작한 대화만 이어갈 수 있습니다.')
  }
  const { sendTurn } = await import('./chat.mjs')
  const identity = await identify(home)
  const ticket = await mintTicket(home, identity, { profile, interactive: true })
  const socket = new WebSocket(identity.api_origin.replace(/^http/, 'ws') + '/api/ws', [
    'hermes-gateway-v1',
    'hermes-gateway-ticket.' + ticket
  ])
  return sendTurn(socket, turn, request)
}
module.exports = { chat, apiPath, watchEvents, PAGE }
