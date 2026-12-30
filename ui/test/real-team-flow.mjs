import { checkTrackingTable } from './tracking-layout.mjs'
import { displayFolders } from './folder-display.mjs'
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
const member = root.getByLabel('에이전트 필터')
const content = root.getByLabel('콘텐츠 필터')
const pause = (ms = 4000) => page.waitForTimeout(videoDir ? ms : 80)
const captures = resolve('../docs/captures/team')
const clean = async () => assert.doesNotMatch(await root.innerText(),
  /팀원|리서처|에이전트 에이전트|\/Users\/|\/private\/|@\w+\.|api_key|haven-cmo|run_id|Kanban task|haven_next|waiting_human|tracking\.build/)
async function capture(name, dir = captures) {
  await clean()
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await page.locator('.hv-app[data-theme=' + theme + ']').waitFor()
    await page.screenshot({ path: resolve(dir, name + '-' + theme + '.png') })
  }
  await page.emulateMedia({ colorScheme: 'light' })
}
const chatShot = name => capture(name, resolve('../docs/captures/chat'))
const request = '가을 신제품 광고의 추적 표를 만들어 주세요.\n네이버 구매 전환 캠페인으로요.'
async function checkChatLayout(tab, embedded) {
  const chat = tab.locator('.hv-app[data-embedded="' + embedded + '"] .hv-conversation')
  await chat.getByRole('article').filter({ hasText: 'UTM 표' }).getByText('승인', { exact: true }).waitFor()
  await chat.locator('.hv-composer').waitFor()
  for (const width of [viewport.width, 640]) {
    await tab.setViewportSize({ ...viewport, width })
    const samples = await chat.evaluate(box => {
      const history = box.querySelector('.hv-history')
      const composer = box.querySelector('.hv-composer')
      const last = [...history.querySelectorAll('article')].at(-1)
      const work = box.closest('.hv-work')
      const scrollers = [history, work, document.scrollingElement]
      return [0, 0.25, 0.5, 0.75, 1].map(fraction => {
        for (const el of scrollers) el.scrollTop = (el.scrollHeight - el.clientHeight) * fraction
        const input = composer.getBoundingClientRect()
        // 이력의 표시 영역 자체가 입력창 위에서 끝나야 스크롤 도중에도 틈으로 비치지 않는다.
        const gap = input.top - history.getBoundingClientRect().bottom
        const card = last.getBoundingClientRect()
        const visible = last.contains(document.elementFromPoint(card.left + card.width / 2, card.bottom - 2))
        return { gap, cardGap: input.top - card.bottom, visible, input: input.top, bottom: input.bottom }
      })
    })
    for (const sample of samples) assert.ok(sample.gap >= 0,
      '입력창과 대화가 겹칩니다. 끼움 ' + embedded + ', 폭 ' + width + ', 간격 ' + sample.gap)
    if (!embedded && width > 720) {
      for (const sample of samples) assert.ok(sample.input >= 0 && sample.bottom <= viewport.height,
        '스크롤할 때 입력창이 화면 밖으로 나갑니다. ' + JSON.stringify(sample))
    }
    const end = samples.at(-1)
    assert.ok(end.cardGap > 0 && end.visible && end.input < viewport.height,
      '마지막 승인 카드와 입력창 위치 ' + JSON.stringify(end))
    console.log('채팅 끼움 %s 폭 %d · 마지막 카드 간격 %dpx', embedded, width, end.cardGap)
  }
  await tab.setViewportSize(viewport)
}

let stop
try {
  // 실제 앱 번들에 데스크톱의 읽기·전송 경로를 연결한다. 격리 게이트웨이 티켓은 Node에만 남는다.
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
  await projectChip.waitFor()
  stop = watchEvents(home, type => page.evaluate(t => window.onHaven?.(t), type).catch(() => {}))
  await projectChip.selectOption('autumn')
  await field.waitFor()
  await pause()
  await chatShot('empty')
  await field.fill(request)
  await pause()
  await button('보내기').press('Enter')
  const history = root.locator('[aria-label="대화 내용"]')
  await history.getByText('CMO 에이전트 → 퍼포먼스 에이전트 · 위임', { exact: true }).waitFor()
  assert.equal(await history.locator('.hv-origin p').innerText(), request)
  await pause()
  await history.getByText('퍼포먼스 에이전트 → CMO 에이전트 · 대답').waitFor({ timeout: 60000 })
  await pause()
  const naming = history.getByRole('article').filter({ hasText: '네이밍 표' })
  await button('승인', naming).waitFor()
  await checkChatLayout(page, false)
  const embedded = await browser.newPage({ viewport, locale: 'ko-KR' })
  await embedded.exposeFunction('requestHaven', api)
  await embedded.addInitScript(() => {
    window.havenShell = { embedded: true, request: window.requestHaven, subscribe: () => () => {} }
  })
  await embedded.goto(page.url())
  await embedded.evaluate(() => document.body.classList.remove('hv-standalone'))
  await embedded.getByLabel('프로젝트 필터').selectOption('autumn')
  await checkChatLayout(embedded, true)
  await embedded.close()
  await history.getByRole('article').last().evaluate(el => el.scrollIntoView({ block: 'end' }))
  await chatShot('approval')
  await pause()
  const open = button('옆에서 열기', naming)
  await open.press('Enter')
  await root.locator('.hv-panel h2:focus').waitFor()
  await button('승인 카드로 이동', root.locator('.hv-panel')).waitFor()
  await chatShot('viewer')
  await checkTrackingTable(page)
  await pause()
  await page.keyboard.press('Escape')
  assert.ok(await open.evaluate(e => e === document.activeElement))
  await button('승인', naming).press('Enter')
  await naming.waitFor({ state: 'detached' })
  await pause()
  await button('에이전트', root.locator('.hv-sidebar')).press('Enter')
  await flow.getByText('퍼포먼스 에이전트 → CMO 에이전트 · 대답').waitFor()
  await flow.getByText('나 → CMO 에이전트', { exact: true }).waitFor()
  const card = flow.getByRole('article').filter({ hasText: 'UTM 표' })
  await button('승인', card).waitFor()
  assert.match(await flow.innerText(), /CMO 에이전트 → 퍼포먼스 에이전트 · 위임[\s\S]*대답[\s\S]*퍼포먼스 에이전트 · 진행[\s\S]*퍼포먼스 에이전트 → CMO 에이전트 · 결과/)
  await flow.getByText('나 → CMO 에이전트', { exact: true }).evaluate(e => e.closest('.hv-request').scrollIntoView({ block: 'start' }))
  await pause()
  await capture('timeline')
  if (!videoDir) {
    await button('관리').press('Enter')
    await root.getByRole('heading', { name: '에이전트 5개' }).waitFor()
    await chatShot('team')
    await button('프로젝트', root.locator('.hv-switch')).press('Enter')
    await root.getByRole('heading', { name: '프로젝트 진행' }).waitFor()
    await chatShot('project')
    await button('채팅', root.locator('.hv-switch')).press('Enter')
    await history.getByText(request, { exact: true }).first().waitFor()
    await chatShot('conversation')
    await button('에이전트', root.locator('.hv-sidebar')).press('Enter')
  }
  await card.focus()
  await pause()
  await page.keyboard.press('a')
  await card.waitFor({ state: 'detached' })
  await waitFor(async () => (await api(project + '/runs')).runs.every(r => r.status === 'succeeded'))
  await projectChip.selectOption('winter')
  await flow.getByText('원래 요청 기록 없음').waitFor()
  await button('승인', flow).waitFor()
  await flow.getByText(/겨울 신제품 재구매/).waitFor()
  assert.doesNotMatch(await flow.innerText(), /대답|가을 신제품|퍼포먼스 에이전트 → CMO 에이전트/)
  await pause()
  await capture('unrecorded')
  await projectChip.selectOption('autumn')
  await member.selectOption('performance')
  await flow.getByText('CMO 에이전트 → 퍼포먼스 에이전트 · 위임').waitFor()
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
  await flow.getByText('퍼포먼스 에이전트 → 나', { exact: true }).waitFor()
  await pause()
  await button('퍼포먼스 에이전트').press('Enter')
  await flow.getByText('퍼포먼스 에이전트 → 나', { exact: true }).waitFor()
  await flow.getByText('CMO 에이전트 → 퍼포먼스 에이전트 · 위임').waitFor()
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
  } else {
    await exerciseDirectHistory()
    await exerciseCampaignReplies()
    await exercisePriorRoster()
  }
} finally {
  stop?.()
  await browser.close()
}

// --team은 녹화용 장면 뒤에 첫 방을 재개하는 회귀 검사까지 실행한다.
async function exerciseDirectHistory() {
  const profile = 'haven-performance'
  const send = (text, session) => chat(home, { project: 'autumn', profile, text, session })
  const links = async () => (await api('/threads?project=autumn')).threads.filter(t => t.direct && t.agent === profile)
  const [first] = await links()
  const path = '/api/sessions/' + first.session_id + '/messages?profile=' + profile + '&inline_images=false'
  await button('채팅').press('Enter')
  await field.waitFor()
  const original = '# Kanban task 인용 [E:abc] 그대로  \n\n  링크 https://example.org/?q=봄  '
  await field.fill('@')
  await field.press('ArrowDown')
  await field.press('ArrowDown')
  await field.press('Enter')
  await field.fill(original)
  await button('보내기').press('Enter')
  const history = root.locator('[aria-label="대화 내용"]')
  await history.locator('.hv-request').getByText(original, { exact: true }).waitFor()
  const stored = async () => (await api(path)).messages
  assert.equal((await stored()).filter(m => m.role === 'user').at(-1).content, original)
  const verify = async section => {
    const row = section.locator('.hv-request .hv-prose').filter({ hasText: 'Kanban task' })
    await row.waitFor()
    assert.equal(await row.textContent(), original)
    assert.doesNotMatch((await section.locator('.hv-reply').allTextContents()).join(' '),
      /Available tools:|haven_read|haven_start|does not exist|마지막 도구 결과/)
  }
  await verify(history)
  const denied = 'HAVEN_START brief.create autumn {"request":"테스트 수정 요청"}'
  await field.fill(denied)
  await button('보내기').press('Enter')
  await history.getByText(denied, { exact: true }).waitFor()
  await waitFor(async () => (await stored()).some(m => m.role === 'assistant' && m.content?.includes('Available tools:')))
  await verify(history)
  await button('에이전트', root.locator('.hv-sidebar')).press('Enter')
  await verify(flow)
  await button('퍼포먼스 에이전트').press('Enter')
  await verify(flow)
  assert.equal((await api(project + '/runs')).runs.length, 2)

  await button('채팅').press('Enter')
  await field.waitFor()
  const selected = root.locator('.hv-recent [aria-current="page"]')
  await selected.waitFor()
  const initial = await selected.textContent()
  for (let i = 1; i < 123; i++) {
    await send('이전 대화 ' + i)
    if (i % 30 === 0) console.log('직접 대화', i + 1)
  }
  assert.equal((await links()).length, 123)
  const last = 'HAVEN_SAY 가장 늦은 질문입니다'
  await send(last, first.session_id)
  const newest = await links()
  const resumed = newest.find(t => t.session_id === first.session_id)
  assert.equal(resumed.created_at, first.created_at)
  assert.ok(resumed.last_message_at > Math.max(...newest.filter(t => t !== resumed).map(t => t.last_message_at)))
  assert.equal(await selected.textContent(), initial)
  for (let i = 0; i < 2; i++) {
    await button('에이전트', root.locator('.hv-sidebar')).press('Enter')
    await flow.getByText(last, { exact: true }).waitFor()
    await flow.getByText('가장 늦은 질문입니다', { exact: true }).waitFor()
    assert.ok(await flow.locator('.hv-request').count() < 20)
    if (!i) await button('채팅').press('Enter')
  }
  await field.fill('@')
  await field.press('ArrowDown')
  await field.press('ArrowDown')
  await field.press('Enter')
  await field.fill('같은 대화에 이어서 질문합니다')
  await button('보내기').press('Enter')
  await flow.getByText('같은 대화에 이어서 질문합니다', { exact: true }).waitFor()
  assert.equal((await stored()).filter(m => m.role === 'user').at(-1).content, '같은 대화에 이어서 질문합니다')
  assert.equal((await links()).length, 123)
  console.log('사용자 원문·도구 오류 숨김·직접 대화 123개 중 첫 방 재개와 지목 확인')
}

// 사용자 글에도 같은 문자열이 들어가므로 답변 말풍선만 세션 기록과 대조한다.
async function exerciseCampaignReplies() {
  const history = root.locator('[aria-label="대화 내용"]')
  const replies = ['haven_summer', 'summer_haven'].map(name =>
    `이번 광고의 utm_campaign 값은 ${name} 입니다. 보고서에서는 이 이름으로 검색하세요.`)
  replies.push('영문 안내 제목은 “Available tools:”로 정했습니다.')
  await button('채팅').press('Enter')
  await field.fill('@')
  await field.press('ArrowDown')
  await field.press('Enter')
  for (const reply of replies) {
    const prompt = 'HAVEN_SAY ' + reply
    await field.fill(prompt)
    await button('보내기').press('Enter')
    await history.locator('.hv-request').getByText(prompt, { exact: true }).waitFor()
  }
  const links = (await api(project + '/threads')).threads.filter(t => t.direct && t.agent === 'haven-researcher')
  assert.equal(links.length, 1)
  const session = await api('/api/sessions/' + links[0].session_id + '/messages?profile=haven-researcher&inline_images=false')
  const recorded = session.messages.filter(m => m.role === 'assistant').map(m => m.content)
  assert.deepEqual(recorded, replies)
  const verify = async section => {
    const answers = section.locator('.hv-reply')
    for (const text of recorded) await answers.getByText(text, { exact: true }).waitFor()
  }
  await verify(history)
  await button('에이전트', root.locator('.hv-sidebar')).press('Enter')
  await verify(flow)
  await button('리서치 에이전트').press('Enter')
  await verify(flow)
  console.log('리서치 에이전트 답변의 캠페인명과 영문 제목을 채팅·팀 전체·개인 대화에서 세션과 대조했습니다.')
}

async function exercisePriorRoster() {
  const scratch = process.env.TMPDIR
  const { session_id } = JSON.parse(await readFile(resolve(scratch, 'prior.json'), 'utf8'))
  await projectChip.selectOption('prior')
  await flow.getByText('이전 조사입니다.', { exact: true }).waitFor()
  await field.fill('@')
  const choices = root.getByRole('listbox', { name: '받을 에이전트' })
  assert.deepEqual(await choices.getByRole('option').allTextContents(), [
    'CMO 에이전트', '리서치 에이전트', '퍼포먼스 에이전트', '콘텐츠 에이전트', '시장 분석가'
  ])
  await choices.getByRole('option', { name: '리서치 에이전트', exact: true }).click()
  await field.fill('이전 조사에 이어서 질문합니다.')
  await button('보내기').press('Enter')
  await flow.getByText('이전 조사에 이어서 질문합니다.', { exact: true }).waitFor()
  const session = await api('/api/sessions/' + session_id + '/messages?profile=haven-researcher&inline_images=false')
  assert.equal(session.messages.filter(m => m.role === 'user').at(-1).content, '이전 조사에 이어서 질문합니다.')
  assert.deepEqual(await readFile(resolve(process.env.HAVEN_HOME, 'config/roster.yaml')), await readFile(resolve(scratch, 'prior.yaml')))
}
