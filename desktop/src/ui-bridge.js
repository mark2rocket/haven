'use strict'
const { identify, mintTicket, TICKET_HEADER } = require('./gateway-attach')
const API = '/api/plugins/haven-marketing'
const PAGE = '/dashboard-plugins/haven-marketing/dist/haven.html'

function apiPath(path, method) {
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
module.exports = { apiPath, watchEvents, PAGE }
