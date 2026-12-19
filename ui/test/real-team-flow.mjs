import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, chat, watchEvents } from '../../desktop/src/ui-bridge.js'

const [hermes, videoDir] = process.argv.slice(2)
const home = process.env.HERMES_HOME
const project = '/projects/autumn'
async function api(path, method = 'GET', body) {
  const response = await apiRequest(home, { path: apiPath(path, method), method, body })
  assert.ok(response.status < 300, 'Haven 응답 ' + response.status)
  return response.json
}
async function waitFor(read) {
  for (let i = 0; i < 120; i++) {
    const result = await read()
    if (result) return result
    await new Promise(resolve => setTimeout(resolve, 500))
  }
  throw Error('실제 실행의 상태를 확인하지 못했습니다.')
}

await api('/projects', 'POST', { slug: 'autumn', name: '가을 신제품 캠페인' })
await api('/projects', 'POST', { slug: 'winter', name: '겨울 캠페인' })
const brief = await api('/runs', 'POST', { project: 'autumn', playbook: 'brief.create',
  args: { request: '가을 신제품 구매 전환을 늘리고 싶어요.', title: '가을 신제품 브리프' } })
const approval = await waitFor(async () => (await api('/runs/' + brief.run_id)).reason?.approval_ids?.[0])
await api('/approvals/' + approval + '/approve', 'POST')
await waitFor(async () => (await api('/runs/' + brief.run_id)).status === 'succeeded')
// 루틴은 채팅 원문이 없고 고정 모델이 말 없이 도구를 호출한다.
const fixture = resolve(process.env.TMPDIR, 'evals/judge-fixtures.json')
const responses = JSON.parse(await readFile(fixture, 'utf8'))
responses['brief.create/draft'].goal.statement = '겨울 신제품 재구매를 늘린다'
await writeFile(fixture, JSON.stringify(responses))
execFileSync(hermes, ['haven', 'run', 'brief.create', '--project', 'winter', '--args',
  JSON.stringify({ request: '겨울 캠페인 목표 정리', title: '겨울 캠페인 브리프' })], { stdio: 'pipe' })

const browser = await chromium.launch()
const viewport = { width: 1400, height: 1020 }
const page = await browser.newPage({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const root = page.locator('.hv-app')
const button = (name, where = root) => where.getByRole('button', { name, exact: true })
const flow = root.locator('.hv-flow')
const field = root.getByLabel('메시지', { exact: true })
const projectChip = root.getByLabel('프로젝트 필터')
const member = root.getByLabel('팀원 필터')
const content = root.getByLabel('콘텐츠 필터')
const pause = (ms = 4000) => page.waitForTimeout(videoDir ? ms : 80)
const captures = resolve('../docs/captures/team')
const clean = async () => assert.doesNotMatch(await root.innerText(),
  /\/Users\/|\/private\/|@\w+\.|api_key|haven-cmo|run_id|Kanban task|haven_next|waiting_human|tracking\.build/)
async function capture(name) {
  await clean()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await page.locator('.hv-app[data-theme=' + theme + ']').waitFor()
    await page.screenshot({ path: resolve(captures, name + '-' + theme + '.png') })
  }
  await page.emulateMedia({ colorScheme: 'light' })
}
const request = '가을 신제품 광고의 추적 표를 만들어 주세요.\n네이버 구매 전환 캠페인으로요.'
let stop
try {
  // 실제 앱 번들에 데스크톱의 읽기·전송 경로를 연결한다. 격리 게이트웨이 티켓은 Node에만 남는다.
  await page.exposeFunction('requestHaven', api)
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
  await projectChip.waitFor()
  stop = watchEvents(home, type => page.evaluate(t => window.onHaven?.(t), type).catch(() => {}))
  await projectChip.selectOption('autumn')
  await field.waitFor()
  await pause()
  await field.fill(request)
  await pause()
  await button('보내기').press('Enter')
  const history = root.locator('[aria-label="대화 내용"]')
  await history.getByText('CMO → 퍼포먼스 · 위임', { exact: true }).waitFor()
  assert.equal(await history.locator('.hv-origin p').innerText(), request)
  await pause()
  await history.getByText('퍼포먼스 → CMO · 대답').waitFor({ timeout: 60000 })
  await pause()
  const naming = history.getByRole('article').filter({ hasText: '네이밍 표' })
  await button('승인', naming).waitFor()
  await naming.scrollIntoViewIfNeeded()
  await pause()
  const open = button('옆에서 열기', naming)
  await open.press('Enter')
  await root.locator('.hv-panel h2:focus').waitFor()
  await pause()
  await page.keyboard.press('Escape')
  assert.ok(await open.evaluate(e => e === document.activeElement))
  await button('승인', naming).press('Enter')
  await naming.waitFor({ state: 'detached' })
  await pause()
  await button('팀원').press('Enter')
  await flow.getByText('퍼포먼스 → CMO · 대답').waitFor()
  await flow.getByText('나 → CMO', { exact: true }).waitFor()
  const card = flow.getByRole('article').filter({ hasText: 'UTM 표' })
  await button('승인', card).waitFor()
  assert.match(await flow.innerText(), /CMO → 퍼포먼스 · 위임[\s\S]*대답[\s\S]*퍼포먼스 · 진행[\s\S]*퍼포먼스 → CMO · 결과/)
  await flow.getByText('나 → CMO', { exact: true }).evaluate(e => e.closest('.hv-request').scrollIntoView({ block: 'start' }))
  await pause()
  await capture('timeline')
  await card.focus()
  await pause()
  await page.keyboard.press('a')
  await card.waitFor({ state: 'detached' })
  await waitFor(async () => (await api(project + '/runs')).runs.every(r => r.status === 'succeeded'))
  await projectChip.selectOption('winter')
  await flow.getByText('원래 요청 기록 없음').waitFor()
  await button('승인', flow).waitFor()
  await flow.getByText(/겨울 신제품 재구매/).waitFor()
  assert.doesNotMatch(await flow.innerText(), /대답|가을 신제품|퍼포먼스 → CMO/)
  await pause()
  await capture('unrecorded')
  await projectChip.selectOption('autumn')
  await member.selectOption('performance')
  await flow.getByText('CMO → 퍼포먼스 · 위임').waitFor()
  await pause()
  const artifact = (await api(project + '/artifacts')).artifacts.find(x => x.type === 'naming_table')
  await content.selectOption(artifact.artifact_id)
  await flow.getByText('네이밍 표 · 가을 신제품 브리프 · v1').waitFor()
  assert.doesNotMatch(await flow.innerText(), /UTM 표 · 가을 신제품 브리프 · v1/)
  await pause()
  await capture('filtered')
  await button('산출물만').press('Enter')
  assert.equal(await flow.locator('.hv-bubble').count(), 0)
  const focused = locator => locator.evaluate(el => el === document.activeElement)
  await page.keyboard.press('Tab')
  assert.ok(await focused(flow))
  await page.keyboard.press('Tab')
  assert.ok(await focused(button('옆에서 열기', flow)))
  await page.keyboard.press('Enter')
  await root.locator('.hv-panel h2:focus').press('Escape')
  assert.ok(await focused(button('옆에서 열기', flow)))
  await page.keyboard.press('Tab')
  assert.ok(await focused(field))
  assert.equal(await content.inputValue(), artifact.artifact_id)
  assert.equal(await button('산출물만').getAttribute('aria-pressed'), 'true')
  await member.selectOption('')
  await content.selectOption('')
  await flow.getByText('UTM 표 · 가을 신제품 브리프 · v1').waitFor()
  await pause()
  await capture('results')
  await button('산출물만').press('Enter')
  await field.focus()
  await field.fill('@')
  await field.press('ArrowDown')
  await field.press('ArrowDown')
  await pause()
  await capture('mention')
  await field.press('Enter')
  await field.fill('어떤 기준으로 이름을 지었나요?')
  await pause()
  await button('보내기').press('Enter')
  await flow.getByText('퍼포먼스 → 나', { exact: true }).waitFor()
  await pause()
  await button('퍼포먼스').press('Enter')
  await flow.getByText('퍼포먼스 → 나', { exact: true }).waitFor()
  await flow.getByText('CMO → 퍼포먼스 · 위임').waitFor()
  await pause()
  await capture('direct')
  const direct = async () => (await api(project + '/threads')).threads.filter(t => t.direct && t.agent === 'haven-performance')
  const prior = await direct()
  assert.equal(prior.length, 1)
  await field.fill('가격도 수정해 주세요.')
  await button('보내기').press('Enter')
  await flow.getByText('확인.', { exact: true }).waitFor()
  assert.deepEqual(await direct(), prior)
  assert.equal((await api(project + '/runs')).runs.length, 2)
  await clean()
  await pause(3000)
  if (videoDir) {
    await mkdir(videoDir, { recursive: true })
    const video = page.video()
    await page.close()
    await video.saveAs(resolve(videoDir, 'team.webm'))
  }
} finally {
  stop?.()
  await browser.close()
}
