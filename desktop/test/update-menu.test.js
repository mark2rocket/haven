'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { test } = require('node:test')
const shell = require('../src/shell-config')
const { updateMenu } = require('../src/update-menu')

function fixture(t) {
  const paths = { appData: fs.mkdtempSync(path.join(process.env.HOME, 'hv-update-')) }
  t.after(() => fs.rmSync(paths.appData, { recursive: true, force: true }))
  const state = {
    paths, messages: [], opened: [], logs: [], calls: 0, response: 1,
    release: { draft: false, prerelease: false, tag_name: 'v1.1.0', html_url: 'https://example.org/file' },
    menu: () => updateMenu({
      paths, version: '1.0.0', log: line => state.logs.push(line),
      show: async options => {
        state.messages.push(options)
        return { response: state.response }
      },
      open: async url => state.opened.push(url),
      refresh: () => {},
      request: async () => {
        state.calls++
        return Response.json(state.release)
      },
    }),
  }
  return state
}

test('자동 알림은 하루 한 번, 나중에 누른 뒤 메뉴로 직접 확인하고 받는다', async t => {
  const host = fixture(t)
  const menu = host.menu()
  assert.equal(menu.items()[0].label, '업데이트 확인…')
  assert.equal(menu.items()[1].checked, true)
  await menu.start()
  const [notice] = host.messages
  assert.equal(notice.message, 'Haven 1.1.0 버전이 나왔습니다')
  assert.deepEqual(notice.buttons, ['받으러 가기', '나중에', '이 버전 건너뛰기'])
  assert.equal(notice.cancelId, 1)
  assert.match(notice.detail, /개인정보 보호 및 보안.*그래도 열기/)
  assert.equal(menu.items()[0].label, '새 버전 1.1.0 받기…')
  await host.menu().start()
  assert.equal(host.calls, 1)
  assert.deepEqual(host.opened, [])
  host.response = 0
  await menu.items()[0].click()
  assert.equal(host.calls, 2)
  assert.deepEqual(host.opened, ['https://github.com/mark2rocket/haven/releases/latest'])
})

test('건너뛰기는 그 버전의 자동 안내에만 적용한다', async t => {
  const host = fixture(t)
  host.response = 2
  await host.menu().start()
  const nextDay = () => shell.writeUpdates(host.paths, { ...shell.readUpdates(host.paths), lastCheckedAt: Date.now() - 86400000 })
  nextDay()
  await host.menu().start()
  assert.equal(host.calls, 2)
  assert.equal(host.messages.length, 1)
  await host.menu().items()[0].click()
  assert.equal(host.messages.length, 2)
  nextDay()
  host.release.tag_name = 'v1.1.1'
  await host.menu().start()
  assert.equal(host.messages[2].message, 'Haven 1.1.1 버전이 나왔습니다')
  assert.deepEqual(host.opened, [])
})

test('자동 확인을 꺼도 직접 확인하며 연결 방식·모델·운용 방식과 독립적으로 저장한다', async t => {
  const host = fixture(t)
  const choice = { mode: 'managed', modelLater: true, teamPending: true }
  shell.write(host.paths, choice)
  host.menu().items()[1].click({ checked: false })
  assert.deepEqual(shell.read(host.paths), choice)
  shell.write(host.paths, { mode: 'managed' })
  shell.forget(host.paths)
  assert.equal(shell.read(host.paths), null)
  shell.write(host.paths, { mode: 'attach', hermesHome: host.paths.appData })
  const menu = host.menu()
  assert.equal(menu.items()[1].checked, false)
  await menu.start()
  assert.equal(host.calls, 0)
  await menu.items()[0].click()
  assert.equal(host.messages.length, 1)
  menu.items()[1].click({ checked: true })
  await host.menu().start()
  assert.equal(host.calls, 2)
})

test('자동 확인 실패는 로그만 남기고 같은 날 재시작해도 다시 요청하지 않는다', async t => {
  const host = fixture(t)
  host.release = {}
  await host.menu().start()
  await host.menu().start()
  assert.equal(host.calls, 1)
  assert.equal(host.logs.length, 1)
  assert.deepEqual(host.messages, [])
  await host.menu().items()[0].click()
  assert.equal(host.messages[0].message, '확인하지 못했습니다')
})

test('같거나 이전인 버전은 직접 확인할 때만 최신이라고 알린다', async t => {
  const host = fixture(t)
  host.release.tag_name = 'v1.0.0'
  await host.menu().start()
  assert.deepEqual(host.messages, [])
  host.release.tag_name = 'v0.9.9'
  await host.menu().items()[0].click()
  assert.equal(host.messages[0].message, '최신 버전입니다')
})

test('자동 확인과 겹친 직접 확인은 하나의 요청과 안내를 공유한다', async t => {
  const host = fixture(t)
  host.release = {}
  const menu = host.menu()
  await Promise.all([menu.start(), menu.items()[0].click(), menu.items()[0].click()])
  assert.equal(host.calls, 1)
  assert.equal(host.messages.length, 1)
  assert.equal(host.messages[0].message, '확인하지 못했습니다')
})
