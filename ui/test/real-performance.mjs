// 새 사본과 새 HOME에서 실제 플러그인의 가져오기·계산·채팅 위임·내보내기를 확인한다.
import assert from 'node:assert/strict'
import { mkdir, readFile, realpath } from 'node:fs/promises'
import { join, resolve, sep } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, chat, watchEvents } from '../../desktop/src/ui-bridge.js'
import { displayFolders } from './folder-display.mjs'

const [videoDir] = process.argv.slice(2)
const { HOME: home, HERMES_HOME: hermes, HAVEN_HOME: haven, E2E_DASHBOARD_PROJECT: project } = process.env
assert.match(home, /^\/(private\/)?tmp\/hv-[\w-]{6}$/)
assert.equal(await realpath(home), home)
assert.equal(await realpath(haven), join(home, '.haven'))
assert.equal(project, 'winter')
const captures = resolve('../docs/captures/dashboard')
const raw = (path, method = 'GET', body, file) => apiRequest(hermes, { path: apiPath(path, method), method, body, file })
async function api(...args) {
  const response = await raw(...args)
  assert.ok(response.status >= 200 && response.status < 300, 'Haven 응답 ' + response.status)
  return response.json
}
const runs = async () => (await api('/projects/' + project + '/runs')).runs
const active = async () => (await runs()).filter(r => !['succeeded', 'failed', 'cancelled'].includes(r.status))
async function until(read, label) {
  for (let i = 0; i < 360; i++) {
    const value = await read()
    if (value) return value
    await new Promise(done => setTimeout(done, 500))
  }
  throw Error(label + ' 대기 시간 초과')
}
assert.equal((await api('/folders')).root, join(home, 'Haven'))
await api('/projects', 'POST', { slug: project, name: '겨울 캠페인 · 가상 매체 수치' })
await mkdir(captures, { recursive: true })
const browser = await chromium.launch()
const viewport = { width: 1440, height: 1440 }
const page = await browser.newPage({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const root = page.locator('.hv-app')
const side = root.locator('.hv-sidebar')
const button = (name, where = root) => where.getByRole('button', { name, exact: true })
const press = (name, where) => button(name, where).press('Enter')
// 파이프라인의 작업 순서에도 같은 이름이 있으므로 카드 제목만 찾는다.
const card = name => root.locator('.hv-pipelines button').filter({
  has: page.locator('strong').and(page.getByText(name, { exact: true }))
})
const pipelines = () => press('파이프라인', side.locator('.hv-switch'))
const pause = async () => { if (videoDir) await page.waitForTimeout(1800) }
async function capture(name, theme = 'light') {
  await page.emulateMedia({ colorScheme: theme })
  await page.locator('.hv-app[data-theme=' + theme + ']').waitFor()
  assert.ok(!/\/Users\/|\/private\/|\/tmp\/|@\w+\.|api_key|haven-cmo|perf\.|performance_summary|ev_[a-z0-9]+|undefined|(?:task-|art_|run_|custom-)[a-f0-9]{6}/.test(
    await root.innerText()), '캡처에 내부 정보가 있습니다.')
  assert.equal(await root.evaluate(el => el.scrollWidth > el.clientWidth), false, '창을 벗어났습니다')
  await page.screenshot({ fullPage: name === 'narrow', path: join(captures, name + '.png') })
  await pause()
}

const header = 'date,channel,campaign,spend,impressions,clicks,conversions,revenue'
const first = '가상실적_겨울.csv'
const second = '가상실적_중복.csv'
const csv = [header,
  '2026-12-01,meta,겨울 신제품,120000,16000,310,12,360000',
  '2026-12-02,google,브랜드 검색,160000,22000,450,18,520000',
  '2026-12-03,meta,겨울 신제품,140000,18500,380,15,480000',
  '2026-12-05,google,브랜드 검색,210000,24000,500,21,620000',
  '2026-12-06,meta,연말 행사,180000,24000,470,19,550000',
  '2026-12-07,meta,연말 행사,220000,31000,650,26,700000',
  '2026-12-08,google,브랜드 검색,290000,42000,820,31,930000'
].join('\n')
const dashboard = root.getByRole('region', { name: '대시보드', exact: true })
const viewer = root.getByRole('region', { name: '산출물 상세' })
const media = where => where.getByRole('table', { name: '매체별' })
const totals = async () => dashboard.locator('dd').allTextContents()
async function upload(name, data) {
  await root.getByLabel('CSV 파일').setInputFiles({ name, mimeType: 'text/csv', buffer: Buffer.from(data) })
  await root.getByRole('checkbox', { name: '이 파일의 금액은 KRW입니다.' }).check()
  await press('미리보기')
  await root.getByRole('table', { name: '가져올 내용' }).waitFor()
  await press('매핑 확인 후 저장')
  await button('파일 증거 보기').waitFor()
  await press('대시보드로 돌아가기')
}
let stop
try {
  await page.exposeFunction('requestHaven', async (path, method, body, file) => {
    const res = await raw(path, method, body, file)
    if (res.status < 200 || res.status >= 300) return { havenFailure: { status: res.status, error: res.json?.error } }
    if (file) return Array.from(res.body)
    return path === '/folders' ? displayFolders(res.json, '~') : res.json
  })
  await page.exposeFunction('chatHaven', turn => {
    assert.equal(turn.project, project)
    return chat(hermes, turn)
  })
  await page.addInitScript(() => {
    window.havenShell = {
      embedded: false, chat: window.chatHaven,
      async request(path, method, body, file) {
        const data = await window.requestHaven(path, method, body, file)
        return file && Array.isArray(data) ? new Uint8Array(data).buffer : data
      },
      subscribe(event, connected) {
        window.onHaven = type => type === 'change' ? event() : connected(type === 'open')
        return () => { delete window.onHaven }
      }
    }
  })
  await page.goto(pathToFileURL(resolve('../plugin/dashboard/dist/haven.html')).href)
  stop = watchEvents(hermes, type => page.evaluate(t => window.onHaven?.(t), type).catch(() => {}))
  // 새 설치의 샘플이 먼저 올 수 있다. 채팅과 실행을 같은 프로젝트에 연결한다.
  const selected = root.locator('header select')
  await selected.selectOption(project)
  assert.equal(await selected.inputValue(), project)
  await pipelines()
  await card('대시보드').press('Enter')
  await button('성과 CSV 가져오기').waitFor()
  await capture('empty')
  await press('성과 CSV 가져오기')
  await upload(first, csv)
  await media(dashboard).waitFor()
  assert.deepEqual(await totals(), ['1,320,000원', '142건', '9,296원', '3.15배'])
  assert.equal(await dashboard.locator('svg line').count(), 5)
  await capture('light')
  await capture('dark', 'dark')
  await page.setViewportSize({ width: 620, height: 1100 })
  assert.ok(await dashboard.evaluate(el => el.scrollWidth <= el.clientWidth))
  await page.setViewportSize({ width: 480, height: 1100 })
  assert.ok(await dashboard.evaluate(el => el.scrollWidth <= el.clientWidth))
  const names = dashboard.locator('table[aria-label="매체별"] tbody th, table[aria-label="캠페인별"] tbody td:first-of-type')
  assert.equal(await names.count(), 5)
  assert.ok(await names.evaluateAll(cells => cells.every(cell => {
    const range = document.createRange()
    range.selectNodeContents(cell)
    return range.getClientRects().length === 1
  })), '좁은 창에서 매체 이름이 중간에 끊깁니다.')
  await capture('narrow')
  await page.setViewportSize(viewport)
  await press('파일 관리')
  await upload(second, [header, csv.split('\n')[4]].join('\n'))
  await button(second + ' 빼기').waitFor()
  assert.equal(await dashboard.locator('dl, table, svg').count(), 0)
  await dashboard.getByRole('button', { name: second + ' 빼기' }).first().click()
  await press('빼기 확인')
  await media(dashboard).waitFor()
  assert.deepEqual(await totals(), ['1,320,000원', '142건', '9,296원', '3.15배'])
  await press('파일 관리')
  await root.getByText('뺀 파일 1개').click()
  await button(second + ' 다시 넣기').waitFor()
  await press('대시보드로 돌아가기')
  await dashboard.getByLabel('시작일').fill('2026-12-05')
  await press('기간 적용')
  await dashboard.getByText('900,000원', { exact: true }).first().waitFor()
  assert.deepEqual(await totals(), ['900,000원', '97건', '9,278원', '3.11배'])
  await press('주', dashboard)
  await press('전환', dashboard)
  const graph = dashboard.getByLabel('주별 전환 추이').and(page.locator('svg'))
  assert.equal(await graph.locator('circle').count(), 2)
  await button('전환', dashboard).focus()
  await page.keyboard.press('Tab')
  assert.ok(await graph.locator('circle').first().evaluate(el => el === document.activeElement))
  await page.keyboard.press('ArrowRight')
  assert.ok(await graph.locator('circle').last().evaluate(el => el === document.activeElement))
  await dashboard.locator('output').getByText('2026-12-07 · 57건').waitFor()
  await pause()
  await page.keyboard.press('Home')
  assert.ok(await graph.locator('circle').first().evaluate(el => el === document.activeElement))
  await page.keyboard.press('Tab')
  assert.ok(await dashboard.locator('summary').filter({ hasText: '추이를 표로 보기' }).evaluate(el => el === document.activeElement))
  await press('일', dashboard)
  assert.equal(await dashboard.locator('svg circle').count(), 4)
  const table = await media(dashboard).innerText()
  await press('CMO 에이전트에게 성과 요약 요청')
  const message = root.getByLabel('메시지', { exact: true })
  assert.equal(await message.inputValue(), '2026-12-05부터 2026-12-08까지 성과 요약을 부탁합니다.')
  assert.deepEqual(await runs(), [])
  await pause()
  await press('보내기')
  const run = await until(async () => (await runs()).find(r => r.playbook_id === 'perf.summarize'), '채팅 위임')
  await press('작업 보드', side)
  const tile = root.locator('.hv-board button').filter({ hasText: '성과 요약' })
  await tile.waitFor({ timeout: 180000 })
  await until(async () => (await api('/runs/' + run.id)).status === 'succeeded', '성과 요약 완료')
  const title = '성과 요약 · 2026-12-05 ~ 2026-12-08'
  await press('프로젝트', side)
  await press('● ' + title + ' · v1')
  await viewer.locator('.hv-review').waitFor()
  assert.equal(await media(viewer).innerText(), table)
  await viewer.getByRole('table', { name: '주별' }).waitFor()
  await viewer.getByRole('table', { name: '캠페인별' }).waitFor()
  await viewer.getByText('해석', { exact: true }).waitFor()
  await capture('summary')
  await press('계산 기록 보기', viewer)
  const evidence = root.getByRole('region', { name: '증거 상세' })
  assert.equal(await media(evidence).innerText(), table)
  await press('증거 닫기')
  const download = page.waitForEvent('download')
  await press('HTML 내보내기', viewer)
  const downloaded = await download
  assert.equal(downloaded.suggestedFilename(), title + ' v1.html')
  const html = await readFile(await downloaded.path(), 'utf8')
  assert.ok(html.includes('900,000') && html.includes('매체별') && html.includes('주별'))
  assert.ok(html.includes('900,000원') && html.includes('97건') && html.includes('9,278원') && html.includes('3.11배'))
  assert.ok(html.includes(first) && html.includes(second + ' · 사용자가 뺌'))
  assert.doesNotMatch(html, /ev_|art_|perf\.|performance_summary|evidence_id|content_hash/)
  await pipelines()
  await card('분석').press('Enter')
  await root.getByLabel('파이프라인 상세').getByRole('button').filter({ hasText: title }).click()
  assert.equal(await media(viewer).innerText(), table)
  const folder = await until(async () => (await api('/folders')).projects.find(p =>
    p.project === project && p.filled_at && !p.pending && !p.last_error), '폴더 갱신')
  const copy = await realpath(join(folder.path, '5 분석', '성과 요약 v1.md'))
  assert.ok(copy.startsWith(home + sep))
  const md = await readFile(copy, 'utf8')
  assert.ok(md.includes(title) && md.includes('900,000') && md.includes('그대로 올림'))
  assert.ok(md.includes('900,000원') && md.includes('97건') && md.includes('9,278원') && md.includes('3.11배'))
  assert.doesNotMatch(md, /ev_|art_|perf\.|performance_summary|evidence_id|content_hash/)
  await press('설정 · AI 모델', side)
  await press('프로젝트 폴더')
  await root.getByRole('article', { name: folder.name }).getByText('파일 ' + folder.file_count + '개', { exact: false }).waitFor()
  await pipelines()
  await card('대시보드').press('Enter')
  await press('파일 관리')
  await upload('가상실적_노출누락.csv', header + '\n2026-12-09,meta,연말 행사,300000.5,,900,35,990000')
  await dashboard.getByText('합계 · 노출 1줄 비어 있음').waitFor()
  await dashboard.locator('.hv-axis').getByText('300,001원', { exact: true }).waitFor()
  await dashboard.locator('svg circle').last().hover()
  await dashboard.locator('output').getByText('2026-12-09 · 300,001원').waitFor()
  await capture('missing')
  // 같은 이름으로 내려받은 수정본도 가져온 시각을 보고 정확히 뺄 수 있다.
  await press('파일 관리')
  await upload(first, [header, csv.split('\n')[4]].join('\n'))
  const same = dashboard.getByRole('button', { name: first + ' 빼기' })
  await same.nth(1).waitFor()
  const labels = await same.allTextContents()
  assert.equal(new Set(labels).size, 2)
  for (const name of labels) {
    assert.ok(name.includes('가져온 시각'))
    await button(name, dashboard).waitFor()
  }
  await capture('overlap')
  await same.first().click()
  await root.getByRole('group', { name: '파일 빼기 확인' }).getByText(labels[0].split(' · ')[1]).waitFor()
  await press('취소')
  await press('파일 관리')
  await root.getByText('뺀 파일 1개').click()
  for (const name of labels) await button(name).waitFor()
  await capture('files')
  assert.equal((await active()).length, 0)
  if (videoDir) {
    await mkdir(videoDir, { recursive: true })
    const video = page.video()
    await page.close()
    await video.saveAs(resolve(videoDir, 'dashboard.webm'))
  }
} finally {
  stop?.()
  try {
    for (const run of await active()) await api('/runs/' + run.id + '/cancel', 'POST')
    assert.equal((await active()).length, 0, '끝나지 않은 실행이 있습니다.')
  } finally {
    await browser.close()
  }
}
console.log('성과 CSV·겹침·빼기·기간과 추이·채팅 위임·요약 표·계산 기록·내보내기·폴더 사본 확인')
