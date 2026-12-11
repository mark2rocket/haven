#!/usr/bin/env node
'use strict'
// Haven 이벤트 스트림(`/api/plugins/haven-marketing/events`)에 붙어 받은 이벤트를 한 줄에 하나씩 출력한다.
//
//   HERMES_HOME=<루트 홈> node scripts/e2e-events.js > events.jsonl &
//
// 앱 셸의 주 프로세스가 붙는 것과 같은 길이다: REST 와 같은 1회용 티켓을 `X-Hermes-Gateway-Ticket` 헤더로 낸다.
// 죽일 때까지 받는다.

const { TICKET_HEADER, identify, mintTicket } = require('../desktop/src/gateway-attach')

async function main() {
  const hermesHome = process.env.HERMES_HOME
  if (!hermesHome) throw new Error('HERMES_HOME 이 필요하다')
  const identity = await identify(hermesHome)
  const ticket = await mintTicket(hermesHome, identity)
  const url = `${identity.api_origin.replace(/^http/, 'ws')}/api/plugins/haven-marketing/events`
  const socket = new WebSocket(url, { headers: { [TICKET_HEADER]: ticket } })
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', () => console.error('haven: 이벤트 스트림에 붙었다'))
    socket.addEventListener('message', (event) => console.log(event.data))
    socket.addEventListener('error', () => reject(new Error(`WebSocket 연결 실패: ${url}`)))
    socket.addEventListener('close', (event) => (event.code === 1000 ? resolve() : reject(new Error(`닫힘: ${event.code}`))))
  })
}

main().then(
  () => process.exit(0),
  (error) => {
    console.error(error.message)
    process.exit(1)
  },
)
