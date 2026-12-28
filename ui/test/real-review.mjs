import { displayFolders } from './folder-display.mjs'
// 실제 게이트웨이와 고정 모델을 연결한다. 검수와 작업자 응답만 붙잡고 상태는 앱에서 읽는다.
import assert from 'node:assert/strict'
import { mkdir, unlink, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, chat, watchEvents } from '../../desktop/src/ui-bridge.js'

const [plan, hang, videoDir] = process.argv.slice(2)
const home = process.env.HERMES_HOME
const project = 'autumn'
const captures = resolve('../docs/captures/review')
const verdict = value => writeFile(plan, value + '\n')
async function api(path, method = 'GET', body) {
  const response = await apiRequest(home, { path: apiPath(path, method), method, body })
  assert.ok(response.status < 300, 'Haven 응답 ' + response.status)
  return response.json
}
async function until(read, label) {
  for (let i = 0; i < 300; i++) {
    const value = await read()
    if (value) return value
    await new Promise(resolve => setTimeout(resolve, 500))
  }
  throw Error('확인하지 못한 상태 · ' + label)
}
const start = async playbook => (await api('/runs', 'POST', { project, playbook, args: {} })).run_id
const state = (id, status) => until(async () => {
  const run = await api('/runs/' + id)
  return run.status === status && run
}, status)

await api('/projects', 'POST', { slug: project, name: '가을 신제품 캠페인' })
await mkdir(captures, { recursive: true })
const browser = await chromium.launch()
const viewport = { width: 1400, height: 1020 }
const page = await browser.newPage({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const root = page.locator('.hv-app')
const side = root.locator('.hv-sidebar')
const button = (name, where = root) => where.getByRole('button', { name, exact: true })
const lane = name => root.locator('.hv-board > section[aria-label="' + name + '"]')
const pause = async () => { if (videoDir) await page.waitForTimeout(2500) }
async function capture(name) {
  assert.doesNotMatch(await root.innerText(), /\/Users\/|\/private\/|\/home\/|@\w+\.|api_key|haven-cmo|run_id|review_id|waiting_human/)
  await page.screenshot({ path: resolve(captures, name + '.png') })
  await pause()
}

async function boardStep(id, status, column, text) {
  const run = await state(id, status)
  const card = lane(column).getByRole('button').filter({ hasText: text })
  await card.waitFor()
  const actual = (await api('/projects/' + project + '/board')).cards.find(c => c.run_id === id)
  assert.equal(actual.lane, status === 'reviewing' ? 'review' : 'working')
  assert.equal(actual.turn, false)
  assert.equal(await card.locator('.hv-attention').count(), 0)
  assert.equal((await api('/inbox?project=' + project)).items.length, 0)
  return run
}

async function approve(id, shot, label) {
  const run = await state(id, 'waiting_human')
  assert.equal(run.reason.kind, 'approval')
  await button('프로젝트', side).click()
  const card = root.getByRole('article').filter({ hasText: label })
  await button('승인', card).waitFor()
  await button('수정 요청', card).waitFor()
  const notes = card.locator('.hv-opinion')
  assert.deepEqual(await notes.locator('time').evaluateAll(times => times.map(t => t.dateTime)),
    run.reviews.map(r => r.closed_at))
  for (const [i, review] of run.reviews.entries()) {
    const note = await notes.nth(i).innerText()
    if (review.comment) assert.ok(note.includes(review.comment))
    if (review.refusal) assert.ok(note.includes(review.refusal))
    if (review.status === 'lapsed') assert.match(note, /검수 의견 없음.*시간 초과/s)
  }
  if (run.review.redo_used) assert.match(await card.innerText(), /다시 요청 1회 사용/)
  await card.scrollIntoViewIfNeeded()
  const missed = run.review.current.status === 'lapsed'
  if (missed) {
    await card.getByText(/직접 확인한 뒤 승인하세요/).waitFor()
    await card.locator('details[open] summary').filter({ hasText: /경고 .*추정/ }).waitFor()
  }
  for (const theme of missed ? ['light', 'dark'] : ['light']) {
    await page.emulateMedia({ colorScheme: theme })
    await page.locator('.hv-app[data-theme=' + theme + ']').waitFor()
    const colors = await card.locator('.hv-review').evaluate(el => {
      const style = getComputedStyle(el)
      const expected = token => style.getPropertyValue('--hv-' + token).trim()
      const hex = rgb => '#' + rgb.match(/\d+/g).map(n => Number(n).toString(16).padStart(2, '0')).join('')
      return { title: hex(getComputedStyle(el.querySelector('.hv-opinion:last-child strong')).color),
        line: hex(style.borderInlineStartColor), ink: expected('ink'), muted: expected('muted'), accent: expected('accent') }
    })
    assert.equal(colors.title, missed ? colors.ink : colors.accent)
    assert.equal(colors.line, missed ? colors.muted : colors.accent)
    await capture(theme === 'light' ? shot : shot + '-dark')
  }
  await page.emulateMedia({ colorScheme: 'light' })
  await button('승인', card).click()
  await card.waitFor({ state: 'detached' })
  await state(id, 'succeeded')
  console.log(shot + ' · 사람 승인 뒤 완료')
}

let stop
try {
  await page.exposeFunction('requestHaven', async (...args) => {
    const data = await api(...args)
    return args[0] === '/folders' ? displayFolders(data, '~') : data
  })
  await page.exposeFunction('chatHaven', turn => chat(home, turn))
  await page.addInitScript(() => {
    window.havenShell = {
      embedded: false, request: window.requestHaven, chat: window.chatHaven,
      subscribe(event, connected) {
        window.onHaven = type => type === 'change' ? event() : connected(type === 'open')
        return () => { delete window.onHaven }
      }
    }
  })
  await page.goto(pathToFileURL(resolve('../plugin/dashboard/dist/haven.html')).href)
  stop = watchEvents(home, type => page.evaluate(t => window.onHaven?.(t), type).catch(() => {}))
  await verdict('hang hang')
  await root.getByLabel('메시지', { exact: true }).fill(
    '기획을 위해 브리프부터 시작해 주세요. 가을 신제품 구매가 목표입니다. 할인 문구는 빼 주세요. 예산은 3천만 원, 기간은 12월 15일부터 1월 15일까지입니다.')
  await pause()
  await button('보내기').click()
  await root.getByText('요청하신 일을 담당 에이전트에게 맡겼습니다.').first().waitFor({ timeout: 90000 })
  const id = await until(async () => (await api('/projects/' + project + '/runs')).runs[0]?.id, '위임')
  await button('작업 보드', side).click()
  const first = await boardStep(id, 'reviewing', '검수', 'CMO 검수 중')
  assert.equal(first.review.current.round, 1)
  await capture('board')
  await writeFile(hang, 'draft\n')
  await verdict('redo hang')
  const returned = await boardStep(id, 'running', '진행중', '다시 만드는 중')
  assert.equal(returned.review.current.outcome, 'returned')
  await capture('working')
  await unlink(hang)
  const second = await boardStep(id, 'reviewing', '검수', 'CMO 검수 중')
  assert.equal(second.review.current.round, 2)
  await pause()
  await verdict('redo pass')
  const ready = await state(id, 'waiting_human')
  assert.deepEqual(ready.reviews.map(r => r.verdict), ['redo', 'pass'])
  assert.deepEqual(ready.reviews.map(r => r.versions[0].version), [1, 2])
  await lane('검수').getByText('● 내 차례 · 승인 대기').waitFor()
  await button('채팅', side).click()
  const history = root.getByLabel('대화 내용')
  const opinions = history.locator(':scope > .hv-opinion')
  await opinions.nth(3).waitFor()
  assert.deepEqual(await opinions.locator('time').evaluateAll(times => times.map(t => t.dateTime)),
    ready.reviews.flatMap(r => [r.opened_at, r.closed_at]))
  assert.match((await opinions.allTextContents()).join(' '), /검수 시작.*다시 요청.*검수 시작.*그대로 올림/s)
  await opinions.first().evaluate(el => el.scrollIntoView({ block: 'start' }))
  await capture('chat')
  await approve(id, 'approval-redo', '이전 판의 의견')

  await verdict('pass')
  await approve(await start('strategy.build'), 'approval-pass', '그대로 올림')
  await verdict('hang')
  const mix = await start('mix.plan')
  const lapsed = await state(mix, 'waiting_human')
  assert.equal(lapsed.review.current.close_reason.kind, 'timeout')
  await verdict('pass')
  await approve(mix, 'approval-lapsed', '검수 의견 없음')
  await button('에이전트', side).click()
  await root.locator('.hv-flow > .hv-opinion').filter({ hasText: '시간 초과' }).waitFor()

  assert.equal((await api('/settings', 'PUT', { team_mode: 'solo' })).team_mode, 'solo')
  await button('프로젝트', side).click()
  const result = await state(await start('content.plan'), 'succeeded')
  assert.equal(result.agent, 'cmo')
  assert.equal(result.review.current.self_review, true)
  const [unread] = (await api('/inbox?project=' + project)).unread
  assert.equal(unread.run_id, result.id)
  await button('● ' + unread.title + ' · v' + unread.version).click()
  const viewer = root.getByRole('region', { name: '산출물 상세' })
  await viewer.getByText('CMO 에이전트가 자기 결과를 다시 읽었습니다.').waitFor()
  assert.ok((await viewer.innerText()).includes(result.review.current.comment))
  await viewer.locator('.hv-review').scrollIntoViewIfNeeded()
  await capture('result')
  if (videoDir) {
    await mkdir(videoDir, { recursive: true })
    const video = page.video()
    await page.close()
    await video.saveAs(resolve(videoDir, 'review.webm'))
  }
} finally {
  stop?.()
  await browser.close()
}
console.log('검수 보드·채팅·승인·시간 초과·1인 콘텐츠 기획 통과')
