#!/usr/bin/env bash
# npm run dmg 뒤 HOME=$(scripts/new-home.sh) scripts/e2e-updates.sh
# 격리 HOME의 묶인 앱에서 로컬 릴리스 서버만 부른다. 대화 상자와 브라우저 호출의 인자를 검사한다.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/e2e-lib.sh"
[ "$(uname)" = Darwin ] || fail "macOS의 묶인 앱과 sandbox-exec가 필요하다"
[ ! -e "$HAVEN_HOME/app" ] || fail "새 격리 HOME이 필요하다"
out="$HOME/e2e-updates"
. "$E2E_SCRIPTS/e2e-desktop-lib.sh"
echo "(deny file-read* (subpath \"$real_home/Library\") (subpath \"$real_home/.hermes\") (subpath \"$real_home/.haven\"))" >> "$guard"
trap '"$E2E_SCRIPTS/hermes-stop.sh" >/dev/null' EXIT
"$E2E_SCRIPTS/hermes-install.sh"
cd "$HAVEN_REPO_ROOT/desktop"
mkdir -p "$HOME/Applications"
cp -R dist/mac*/Haven.app "$HOME/Applications/"
node - "$out" "$guard" <<'JS'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const http = require('node:http')
const execFile = require('node:util').promisify(require('node:child_process').execFile)
const { version } = require('./package.json')
const [out, guard] = process.argv.slice(2)
const home = process.env.HOME
const config = home + '/.haven/app/shell.json'
const next = (parseInt(version, 10) + 1) + '.0.0'
const pages = 'https://github.com/mark2rocket/haven/releases/'
const release = { tag_name: 'v' + next, draft: false, prerelease: false, html_url: pages + 'tag/v' + next }
const requests = []
let body = JSON.stringify(release)
const server = http.createServer((req, res) => {
  requests.push([req.method, req.url, req.headers['user-agent'], req.headers.cookie, req.headers.authorization])
  res.end(body)
})

async function launch(name, options = {}) {
  const dir = out + '/' + name
  const before = requests.length
  await execFile('/usr/bin/sandbox-exec', ['-f', guard, home + '/Applications/Haven.app/Contents/MacOS/Haven', '--no-sandbox'], {
    env: {
      ...process.env, CFFIXED_USER_HOME: home, HAVEN_DESKTOP_E2E_OUT: dir,
      HAVEN_DESKTOP_E2E_UPDATE_PORT: String(server.address().port),
      HAVEN_DESKTOP_E2E_UPDATE_MANUAL: options.manual ? '1' : '',
      HAVEN_DESKTOP_E2E_UPDATE_RESPONSE: String(options.response ?? 0),
    },
  })
  const result = require(dir + '/result.json')
  assert.equal(result.packaged, true)
  assert.equal(result.page.state, 'ok')
  const expected = ['GET', '/repos/mark2rocket/haven/releases/latest', 'Haven/' + version, undefined, undefined]
  assert.deepEqual(requests.slice(before), options.silent ? [] : [expected])
  const probe = require(dir + '/updates.json')
  console.log(name, probe.label, probe.dialogs.map(dialog => dialog.message))
  return probe
}

async function verify() {
  const first = await launch('first', { response: 2 })
  assert.equal(first.label, '새 버전 ' + next + ' 받기…')
  assert.deepEqual(first.dialogs.map(d => d.message), ['Haven ' + next + ' 버전이 나왔습니다'])
  assert.deepEqual(first.opened, [])
  const saved = JSON.parse(fs.readFileSync(config))
  assert.equal(saved.updates.skippedVersion, next)
  assert.deepEqual((await launch('same-day', { silent: true })).dialogs, [])
  saved.updates.lastCheckedAt = 0
  fs.writeFileSync(config, JSON.stringify(saved))
  assert.deepEqual((await launch('skipped')).dialogs, [])
  const manual = { manual: true }
  assert.deepEqual((await launch('direct', manual)).opened, [release.html_url])
  body = JSON.stringify({ ...release, html_url: 'https://example.org/file.dmg' })
  assert.deepEqual((await launch('fallback', manual)).opened, [pages + 'latest'])
  body = JSON.stringify({ ...release, tag_name: 'v' + version })
  assert.deepEqual((await launch('current', manual)).dialogs, [{ message: '최신 버전입니다' }])
  saved.updates.lastCheckedAt = 0
  fs.writeFileSync(config, JSON.stringify(saved))
  body = JSON.stringify({ ...release, tag_name: 'v01.2.3', html_url: pages + 'tag/v01.2.3' })
  const invalid = await launch('leading-zero')
  assert.deepEqual(invalid, { dialogs: [], opened: [], label: '업데이트 확인…' })
  const direct = await launch('leading-zero-direct', manual)
  assert.equal(direct.label, '업데이트 확인…')
  assert.deepEqual(direct.opened, [])
  assert.ok(direct.dialogs.every(d => d.message === '최신 버전입니다'))
  body = '{'
  assert.equal((await launch('broken', manual)).dialogs[0].message, '확인하지 못했습니다')
  body = JSON.stringify({ ...release, body: 'x'.repeat(256 * 1024) })
  assert.equal((await launch('large', manual)).dialogs[0].message, '확인하지 못했습니다')
}

server.listen(0, '127.0.0.1', () => {
  verify().catch(error => {
    console.error(error.message)
    process.exitCode = 1
  }).finally(() => server.close())
})
JS
