// 두 호스트에서 같은 순서로 한 턴만 보낸다. 프로젝트 연결 실패 시 첫 메시지도 보내지 않는다.
export function sendTurn(socket, turn, request) {
  let { project, profile, text, session } = turn
  return new Promise((resolve, reject) => {
    let next = 1,
      started = false,
      submitted = false
    const pending = new Map()
    const timer = setTimeout(
      () => finish(new Error('답변이 지연됩니다. 다시 보내기 전에 대화를 확인하세요.')),
      300000
    )
    function finish(error) {
      clearTimeout(timer)
      socket.onclose = socket.onerror = socket.onmessage = null
      socket.close()
      if (error) reject(error)
      else resolve(session)
    }
    const call = (method, params) =>
      new Promise((done, fail) => {
        const id = next++
        pending.set(id, { done, fail })
        socket.send(JSON.stringify({ jsonrpc: '2.0', id, method, params: { ...params, profile } }))
      })
    socket.onerror = socket.onclose = () =>
      finish(new Error('채팅 연결이 끊겼습니다. 에이전트 실행 서비스 상태를 확인하세요.'))
    socket.onmessage = async (event) => {
      try {
        const msg = JSON.parse(event.data)
        const reply = pending.get(msg.id)
        if (reply) {
          pending.delete(msg.id)
          if (msg.error) reply.fail(new Error(msg.error.message || '대화 요청을 처리하지 못했습니다.'))
          else reply.done(msg.result)
          return
        }
        const type = msg.method === 'event' ? msg.params?.type : msg.method
        const payload = msg.method === 'event' ? msg.params?.payload : msg.params
        if (type === 'gateway.ready' && !started) {
          started = true
          if (!session) {
            const created = await call('session.create', { request_id: crypto.randomUUID(), source: 'gui' })
            session = created.session_id
            if (!session) throw Error('대화를 만들지 못했습니다.')
            await request('/projects/' + project + '/threads', 'POST', {
              session_id: session,
              agent: profile
            })
          }
          await call('session.resume', { session_id: session })
          submitted = true
          await call('prompt.submit', { session_id: session, text, submission_id: crypto.randomUUID() })
        } else if (
          submitted &&
          type === 'message.complete' &&
          (!msg.params?.session_id || msg.params.session_id === session)
        ) {
          finish(
            ['error', 'failed'].includes(payload?.status)
              ? new Error(payload.text || '답변을 받지 못했습니다.')
              : null
          )
        }
      } catch (error) {
        finish(error)
      }
    }
  })
}
