'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const { apiPath } = require('../src/ui-bridge')

test('화면 요청을 Haven API에만 연결한다', () => {
  for (const [path, method] of [
    ['/inbox?project=fall', 'GET'],
    ['/approvals/app-1/request-changes', 'POST'],
    ['/projects/fall/exports/utm_table-ut1-v1.csv', 'GET'],
    ['/projects/fall', 'PATCH'],
    ['/projects/fall/performance', 'GET'],
    ['/projects/fall/performance?date_from=2026-12-01&date_to=2026-12-21', 'GET'],
    ['/projects/fall/imports/ev_123/exclude', 'POST'],
    ['/projects/fall/imports/ev_123/restore', 'POST'],
    ['/settings', 'PUT'],
    ['/agents/researcher/instructions', 'GET'],
    ['/agents/researcher/instructions/1', 'GET'],
    ['/agents/researcher/instructions', 'PUT'],
    ['/agents/researcher/instructions/restore', 'POST'],
    ['/agents/researcher/instructions/deliver', 'POST'],
    ['/custom-tasks', 'GET'],
    ['/custom-tasks?include_archived=true', 'GET'],
    ['/custom-tasks', 'POST'],
    ['/custom-tasks/task-123', 'GET'],
    ['/custom-tasks/task-123', 'PUT'],
    ['/custom-tasks/task-123/archive', 'POST'],
    ['/custom-tasks/task-123/restore', 'POST'],
    ['/folders', 'GET'],
    ['/folders', 'PUT'],
    ['/folders/refill', 'POST']
  ]) {
    assert.equal(apiPath(path, method), '/api/plugins/haven-marketing' + path)
  }
  for (const path of [
    '//elsewhere.example',
    '/../health',
    '/%2e%2e/other',
    'https://example.org/',
    '/runs#fragment'
  ]) {
    assert.throws(() => apiPath(path, 'GET'))
  }
  assert.throws(() => apiPath('/projects/fall', 'DELETE'))
})

test('Hermes 쪽은 보드와 프로필별 세션 메시지 읽기만 허용한다', () => {
  const path = '/api/sessions/worker_1/messages?profile=haven-researcher&inline_images=false'
  for (const p of ['/api/plugins/kanban/board', path, path + '&order=oldest&limit=8']) {
    assert.equal(apiPath(p, 'GET'), p)
    assert.notEqual(apiPath(p, 'POST'), p)
  }
  for (const p of [
    path + '&more=1',
    path + '&order=oldest&limit=9',
    path + '&order=oldest&limit=8&more=1',
    path.replace('haven-researcher', 'default'),
    '/api/plugins/kanban/tasks'
  ]) {
    assert.notEqual(apiPath(p, 'GET'), p)
  }
})

test('새 세션은 프로젝트 연결 후에만 전송한다. 연결 실패 시 메시지 없이 소켓을 닫는다', async () => {
  const { sendTurn } = await import('../src/chat.mjs')
  for (const fail of [false, true]) {
    const events = []
    const turn = { profile: 'haven-cmo', project: 'autumn', text: '시장 조사' }
    const send = (data) => socket.onmessage({ data: JSON.stringify(data) })
    const socket = {
      close() {
        events.push('종료')
      },
      send(line) {
        const { id, method, params } = JSON.parse(line)
        events.push(method)
        assert.equal(params.profile, turn.profile)
        void send({ id, result: { session_id: 's1' } })
        if (method === 'prompt.submit')
          void send({ method: 'event', params: { type: 'message.complete', payload: { status: 'ok' } } })
      }
    }
    const result = sendTurn(socket, turn, async (path, method, body) => {
      events.push('연결')
      assert.equal(path, '/projects/autumn/threads')
      assert.equal(method, 'POST')
      assert.deepEqual(body, { session_id: 's1', agent: 'haven-cmo' })
      if (fail) throw Error('프로젝트 없음')
    })
    await send({ method: 'gateway.ready' })
    if (fail) await assert.rejects(result, /프로젝트 없음/)
    else assert.equal(await result, 's1')
    assert.deepEqual(
      events,
      fail
        ? ['session.create', '연결', '종료']
        : ['session.create', '연결', 'session.resume', 'prompt.submit', '종료']
    )
  }
})

test('기존 세션은 다시 만들지 않고 그 세션의 완료만 기다리며 서버 실패 문장을 보인다', async () => {
  const { sendTurn } = await import('../src/chat.mjs')
  const calls = []
  const socket = {
    close() {
      calls.push('종료')
    },
    send(line) {
      const { id, method, params } = JSON.parse(line)
      calls.push(method)
      assert.equal(params.session_id, 'direct')
      void receive({ id, result: {} })
    }
  }
  const receive = (msg) => socket.onmessage({ data: JSON.stringify(msg) })
  const result = sendTurn(socket, { profile: 'haven-cmo', session: 'direct', text: '이어서 조사' }, assert.fail)
  await receive({ method: 'gateway.ready' })
  await receive({ method: 'message.complete', params: { session_id: 'another', status: 'ok' } })
  assert.deepEqual(calls, ['session.resume', 'prompt.submit'])
  await receive({ method: 'message.complete', params: { session_id: 'direct', status: 'failed', text: '응답 실패' } })
  await assert.rejects(result, /응답 실패/)
  assert.equal(calls.at(-1), '종료')
})

test('표 미리보기의 두 계산기만 점이 있는 POST 경로로 허용한다', () => {
  for (const path of ['/calc/mix.allocate', '/calc/mix.forecast']) {
    assert.equal(apiPath(path, 'POST'), '/api/plugins/haven-marketing' + path)
    assert.throws(() => apiPath(path, 'GET'))
  }
  for (const path of ['/calc/mix.other', '/calc/mix.allocate/..', '/calc/other.name'])
    assert.throws(() => apiPath(path, 'POST'))
})
