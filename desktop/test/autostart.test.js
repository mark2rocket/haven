'use strict'
// 로그인 자동 시작: 계정의 LaunchAgents 폴더에 파일 하나를 쓰고 지운다. launchctl 은 부르지 않는다.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')

const autostart = require('../src/autostart')

function tempHome(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'hv-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

test('켜면 그 HOME 의 LaunchAgents 에 앱을 여는 파일이 생기고, 끄면 없어진다', (t) => {
  const home = tempHome(t)
  assert.equal(autostart.enabled(home), false)

  const file = autostart.enable(home, '/Applications/Haven & Co <1>.app')
  assert.equal(file, path.join(home, 'Library', 'LaunchAgents', 'com.haven.desktop.login.plist'))
  assert.equal(autostart.enabled(home), true)
  const written = fs.readFileSync(file, 'utf8')
  assert.match(written, /<key>Label<\/key>\s*<string>com\.haven\.desktop\.login<\/string>/)
  assert.match(written, /<key>RunAtLoad<\/key>\s*<true\/>/)
  // 경로의 특수 문자는 XML 로 풀어 쓴다.
  assert.match(written, /<string>\/usr\/bin\/open<\/string>\s*<string>-g<\/string>\s*<string>-j<\/string>\s*<string>-a<\/string>\s*<string>\/Applications\/Haven &amp; Co &lt;1&gt;\.app<\/string>/)
  assert.deepEqual(fs.readdirSync(path.dirname(file)), ['com.haven.desktop.login.plist'], '쓰다 만 파일이 남지 않는다')

  autostart.disable(home)
  assert.equal(autostart.enabled(home), false)
  autostart.disable(home) // 이미 꺼져 있어도 된다
})

test('앱 묶음의 경로가 아니면 쓰지 않는다', (t) => {
  const home = tempHome(t)
  assert.throws(() => autostart.enable(home, 'Haven.app'), /앱 묶음의 경로가 아니다/)
  assert.throws(() => autostart.enable(home, '/usr/bin/electron'), /앱 묶음의 경로가 아니다/)
  assert.equal(fs.existsSync(path.join(home, 'Library')), false)
})
