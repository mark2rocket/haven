#!/usr/bin/env node
'use strict'
// 셸 스크립트용 연결 도구. HERMES_HOME 의 게이트웨이에 Attach 해 한 가지를 하고 JSON 을 출력한다.
//
//   node desktop/src/attach-cli.js identify
//   node desktop/src/attach-cli.js ticket
//   node desktop/src/attach-cli.js request GET /api/plugins/haven-marketing/health

const { apiRequest, identify, mintTicket } = require('./gateway-attach')

async function main() {
  const hermesHome = process.env.HERMES_HOME
  if (!hermesHome) throw new Error('HERMES_HOME 이 필요하다')
  const [command, ...rest] = process.argv.slice(2)
  if (command === 'identify') {
    console.log(JSON.stringify(await identify(hermesHome)))
    return 0
  }
  if (command === 'ticket') {
    const identity = await identify(hermesHome)
    console.log(JSON.stringify({ api_origin: identity.api_origin, ticket: await mintTicket(hermesHome, identity) }))
    return 0
  }
  if (command === 'request') {
    const [method, requestPath, body] = rest
    const response = await apiRequest(hermesHome, {
      method,
      path: requestPath,
      body: body === undefined ? undefined : JSON.parse(body),
    })
    console.log(JSON.stringify({ status: response.status, body: response.json ?? response.body }))
    return response.status >= 200 && response.status < 300 ? 0 : 1
  }
  throw new Error('사용법: attach-cli.js identify | ticket | request <METHOD> <PATH> [JSON 본문]')
}

main().then(
  (code) => process.exit(code),
  (error) => {
    console.error(`${error.code ? `${error.code}: ` : ''}${error.message}`)
    process.exit(2)
  },
)
