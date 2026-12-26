import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { chmod, mkdir, readFile, realpath, writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, watchEvents } from '../../desktop/src/ui-bridge.js'
import { displayFolders } from './folder-display.mjs'

const [videoDir] = process.argv.slice(2)
const { HOME: home, HERMES_HOME: hermes } = process.env
const path = '/agents/researcher/instructions'
const settings = '/agents/researcher/settings'
const captures = resolve('../docs/captures/agent')
const request = (path, method = 'GET', body) => apiRequest(hermes, { path: apiPath(path, method), method, body })
async function api(...args) {
  const result = await request(...args)
  assert.ok(result.status >= 200 && result.status < 300, 'Haven 응답 ' + result.status)
  return result.json
}
assert.match(home, /^\/(private\/)?tmp\/hv-[\w-]{6}$/)
assert.equal(await realpath(home), home)
assert.equal((await api('/folders')).root, join(home, 'Haven'))
const soul = join(hermes, 'profiles/haven-researcher/SOUL.md')
assert.ok(soul.startsWith(home + '/') && await realpath(soul) === soul)
const legacy = '숫자에는 출처를 붙입니다.'
await api('/projects', 'POST', { slug: 'autumn', name: '가을 신제품 캠페인' })
await api(settings, 'PUT', { response_format: { custom_instructions: legacy } })
const agent = (await api('/agents')).agents.find(a => a.id === 'researcher')
assert.ok(agent.model)
const browser = await chromium.launch()
const viewport = { width: 1280, height: 960 }
const options = { viewport, locale: 'ko-KR', colorScheme: 'light' }
const page = await browser.newPage({ ...options,
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const root = page.locator('.hv-app')
const card = tab => tab.getByRole('region', { name: agent.name, exact: true })
const panel = tab => card(tab).getByRole('region', { name: '내 지침', exact: true })
const editor = panel(page)
const button = (name, where = editor) => where.getByRole('button', { name, exact: true })
const pause = async () => { if (videoDir) await page.waitForTimeout(1800) }
const conflicts = []
async function open(tab) {
  await tab.exposeFunction('requestHaven', async (url, method, body) => {
    const response = await request(url, method, body)
    if (response.status >= 400) {
      if (url === path && response.status === 409) conflicts.push(method)
      return { havenFailure: { status: response.status, error: response.json?.error } }
    }
    return url === '/folders' ? displayFolders(response.json, '~') : response.json
  })
  await tab.addInitScript(() => {
    window.havenShell = {
      embedded: false, request: window.requestHaven,
      subscribe(event, connected) {
        window.onHaven = type => type === 'change' ? event() : connected(type === 'open')
        return () => { delete window.onHaven }
      }
    }
  })
  await tab.goto(pathToFileURL(resolve('../plugin/dashboard/dist/haven.html')).href)
  await detail(tab)
}
async function detail(tab) {
  await button('에이전트', tab.locator('.hv-sidebar')).press('Enter')
  await button('관리', tab).click()
  await button('상세 설정', card(tab)).click()
  await panel(tab).waitFor()
}
async function capture(name, theme = 'light') {
  await page.emulateMedia({ colorScheme: theme })
  await page.locator('.hv-app[data-theme=' + theme + ']').waitFor()
  await card(page).evaluate(el => el.scrollIntoView({ block: 'start' }))
  const visible = await root.evaluate(el => [el.innerText, ...Array.from(el.querySelectorAll('textarea,input'), f => f.value)].join('\n'))
  assert.ok(!/\/Users\/|\/private\/|\/tmp\/|@\w+\.|api_key|haven-researcher|SOUL\.md|AGENTS\.md/.test(visible))
  await page.screenshot({ path: join(captures, name + '.png') })
  await pause()
}
async function saved(n, tab = page) {
  await panel(tab).getByRole('status').filter({ hasText: n + '판' }).waitFor()
  const data = await api(path)
  assert.equal(data.current.revision, n)
  return data
}
const personality = editor.getByLabel('성격과 말투', { exact: true })
const rules = editor.getByLabel('일하는 규칙', { exact: true })
let stop
try {
  await mkdir(captures, { recursive: true })
  await open(page)
  stop = watchEvents(hermes, type => page.evaluate(t => window.onHaven?.(t), type).catch(() => {}))
  await card(page).getByText('모델 ' + agent.model, { exact: false }).waitFor()
  await editor.getByText('저장한 적 없음').waitFor()
  await capture('import')
  await card(page).getByLabel('결론 먼저').selectOption('true')
  await button('답변 형식 저장', card(page)).click()
  await card(page).getByText('저장했습니다. 새 세션부터 적용됩니다.').waitFor()
  assert.ok((await api(path)).import_candidate.text === legacy)
  await rules.fill('범위를 먼저 확인합니다.')
  await button('저장').click()
  await editor.getByText('이 글은 저장한 뒤 더 이상 적용되지 않습니다.').waitFor()
  await button('가져오지 않고 저장').waitFor()
  assert.equal((await api(path)).current, null)
  await pause()
  await button('돌아가기').click()
  await button('상세 설정', card(page)).click()
  await button('상세 설정', card(page)).click()
  assert.ok(await rules.inputValue() === '범위를 먼저 확인합니다.')
  await editor.getByText('저장하지 않은 글입니다').waitFor()
  await pause()
  await button('적던 글 버리기').click()
  assert.ok(await rules.inputValue() === '' && (await api(path)).current === null)
  await button('내 지침으로 가져오기').click()
  assert.ok(await personality.inputValue() === legacy && (await api(path)).current === null)
  await capture('before')
  await button('저장').click()
  assert.equal((await saved(1)).delivery.status, 'delivered')
  await pause()
  const tone = '존댓말로 짧게 답합니다.'
  const scope = '최근 2년 이내의 자료를 먼저 살펴봅니다.'
  await personality.fill(tone)
  await rules.fill(scope)
  // 연결 오류 화면은 소켓 경로를 포함할 수 있으므로 일반 검사에서만 재현한다.
  if (!videoDir) {
    assert.equal((await api('/projects/autumn/runs')).runs.length, 0)
    execFileSync('bash', ['../scripts/hermes-stop.sh'], { stdio: 'ignore' })
    try {
      await button('저장').click()
      await page.locator('.hv-sidebar').waitFor({ state: 'detached' })
      await button('다시 시도', root).waitFor()
    } finally {
      execFileSync('bash', ['../scripts/hermes-start.sh'], { stdio: 'ignore' })
    }
    await detail(page)
    assert.ok(await personality.inputValue() === tone && await rules.inputValue() === scope)
    assert.equal((await api(path)).current.revision, 1)
  }
  await button('저장').click()
  assert.equal((await saved(2)).delivery.status, 'delivered')
  await capture('saved', 'dark')
  await button('판 기록').click()
  await button('1판 보기').click()
  await button('이 판으로 되돌리기').waitFor()
  await capture('history')
  await button('이 판으로 되돌리기').click()
  const restored = await saved(3)
  assert.ok(restored.current.personality === legacy && restored.current.rules === '')
  await pause()
  await chmod(soul, 0o400)
  try {
    await rules.fill('조사한 날짜를 함께 적습니다.')
    await button('저장').click()
    const failed = await saved(4)
    assert.equal(failed.delivery.status, 'failed')
    assert.equal(failed.delivery.revision, 3)
    await editor.getByText(/저장한 판은 남아 있습니다/).waitFor()
    await editor.getByText(/3판이 실려 있습니다/).waitFor()
    assert.equal(await editor.getByText(/에이전트별 글도 적용되지 않습니다/).count(), 0)
    await capture('failed')
  } finally {
    await chmod(soul, 0o600)
  }
  async function recover() {
    await button('다시 전달').click()
    await button('다시 전달').waitFor({ state: 'detached' })
    assert.equal((await saved(4)).delivery.status, 'delivered')
    await pause()
  }
  await recover()
  const whole = await readFile(soul, 'utf8')
  assert.ok(whole.includes(legacy))
  await writeFile(soul, whole.replace(legacy, '근거를 함께 적습니다.'))
  await button('상세 설정', card(page)).click()
  await button('상세 설정', card(page)).click()
  await editor.getByText(/예전 지침이 계속/).waitFor()
  assert.equal((await api(path)).delivery.status, 'changed_outside')
  await capture('outside')
  await recover()

  const mine = '자료의 발행일을 확인합니다.'
  await rules.fill(mine)
  const other = await browser.newPage(options)
  await open(other)
  await panel(other).getByLabel('일하는 규칙', { exact: true }).fill('조사 범위를 먼저 정리합니다.')
  await button('저장', panel(other)).click()
  await saved(5, other)
  await other.close()
  await button('저장').click()
  await editor.getByText(/다른 창에서 먼저 저장했습니다/).waitFor()
  assert.deepEqual(conflicts, ['PUT'])
  await capture('conflict')
  await button('최신 판 보기').click()
  await editor.getByText('조사 범위를 먼저 정리합니다.').waitFor()
  assert.ok(await personality.evaluate(el => document.activeElement === el))
  assert.ok(await rules.inputValue() === mine)
  await pause()
  await button('저장').click()
  assert.ok((await saved(6)).current.rules === mine)
  await button(agent.name + ' 모델 바꾸기', card(page)).click()
  await root.getByRole('heading', { name: '에이전트별 모델', exact: true }).waitFor()
  await pause()
} finally {
  stop?.()
  await page.close()
  if (videoDir) {
    await mkdir(videoDir, { recursive: true })
    await page.video().saveAs(resolve(videoDir, 'agent.webm'))
  }
  await browser.close()
  assert.ok((await api('/projects/autumn/runs')).runs.every(r => ['succeeded', 'failed', 'cancelled'].includes(r.status)))
}
console.log('에이전트 상세에서 가져오기·저장·되돌리기·다시 전달·충돌·모델 이동 통과')
