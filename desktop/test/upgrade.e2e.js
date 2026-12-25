'use strict'
// scripts/e2e-upgrade.sh가 만드는 시험 묶음의 진입점. 외부 브라우저만 열지 않는다.
const assert = require('node:assert/strict')
const { setTimeout: delay } = require('node:timers/promises')
const { app, Menu, BrowserWindow, shell } = require('electron')
const setup = require('./setup-window')
const records = require('./e2e-record')
const out = process.env.HAVEN_DESKTOP_E2E_OUT
assert(app.isPackaged && /^\/(private\/)?tmp\/hv-\w{6}$/.test(process.env.HOME))
assert(['upgrade', 'again', 'switch'].some(name => out === process.env.HOME + '/' + name))
let opened = false
shell.openExternal = async url => {
  assert.equal(new URL(url).hostname, 'api.minimax.io')
  opened = true
}

async function drive(phase, web) {
  assert.equal(phase, 'model')
  for (const id of ['switch', 'others', 'minimax-oauth', 'continue']) {
    const selector = id === 'others' ? '#others summary' : '#' + id
    const until = Date.now() + 90000
    while (!await web.executeJavaScript(`(() => {
      const button = document.querySelector('${selector}')
      if (!button?.getClientRects().length || button.disabled) return false
      button.click()
      return true
    })()`)) {
      if (Date.now() > until) throw Error('계정 메뉴 대기 실패')
      await delay(100)
    }
  }
}

const setupUi = setup.setupUi
setup.setupUi = options => setupUi({ ...options, drive: options.menu ? drive : undefined })
const record = records.recordE2e
records.recordE2e = async options => {
  assert(await record(options))
  assert.deepEqual(options.ui.phases, ['working'])
  const names = await options.window.webContents.executeJavaScript(
    'Array.from(document.querySelectorAll("header select option"), e => e.textContent)')
  assert(names.includes('업그레이드 검증') && names.some(name => name.includes('담소 티')))
  const account = Menu.getApplicationMenu().getMenuItemById('account')
  assert.equal(account.label, 'AI 계정')
  if (out.endsWith('/switch')) {
    const count = BrowserWindow.getAllWindows().length
    account.click()
    for (let n = 0; n < 1200 && BrowserWindow.getAllWindows().length > count; n++) await delay(100)
    assert(opened && BrowserWindow.getAllWindows().length === count)
  }
  return true
}
require('./main')
