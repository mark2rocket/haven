// 실제 Hermes + 고정 응답 모델: 파이프라인 카드 → 내 지침 저장 → 위임 문장 채움 → CMO 위임 → 작업 보드의 열 이동.
// node test/real-pipeline.mjs flow <붙잡기 파일> <가짜 CDP 포트> [녹화 폴더]
// node test/real-pipeline.mjs failed <붙잡기 파일> <가짜 CDP 포트> [녹화 폴더]   (e2e-ui.sh 가 실패한 실행을 만든 뒤)
import assert from 'node:assert/strict'
import { mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, chat, watchEvents } from '../../desktop/src/ui-bridge.js'

const [phase, hang, cdpPort, videoDir] = process.argv.slice(2)
const home = process.env.HERMES_HOME
const slug = 'autumn'
const fixtures = resolve('test/pipeline-screen.json')
async function api(path, method = 'GET', body) {
  const response = await apiRequest(home, { path: apiPath(path, method), method, body })
  assert.ok(response.status < 300, 'Haven 응답 ' + response.status + ' ' + (response.json?.error || ''))
  return response.json
}
async function waitFor(read, what) {
  for (let i = 0; i < 240; i++) {
    const result = await read()
    if (result) return result
    await new Promise(r => setTimeout(r, 500))
  }
  throw Error('기다리던 상태가 되지 않았습니다: ' + what)
}
const hold = step => writeFile(hang, step + '\n')
const release = () => rm(hang, { force: true })
const boardCard = async run => (await api('/projects/' + slug + '/board')).cards.find(c => c.run_id === run)
async function newRun(playbook, before) {
  return waitFor(async () => (await api('/projects/' + slug + '/runs')).runs.find(r => r.playbook_id === playbook && !before.includes(r.id))?.id,
    playbook + ' 실행 생성')
}

if (phase === 'flow') {
  await api('/projects', 'POST', { slug, name: '가을 신제품 캠페인' })
  assert.equal((await api('/settings')).team_mode, 'team')
  const connected = await api('/connectors/ego_browser/connect', 'POST',
    { endpoint: 'ws://127.0.0.1:' + cdpPort + '/devtools/browser/fake' })
  assert.equal(connected.status, 'connected')
  await api('/projects/' + slug, 'PATCH', { settings: { research_browser: 'ego_browser' } })
}

const browser = await chromium.launch()
const viewport = { width: 1400, height: 940 }
const context = await browser.newContext({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const pause = (ms = 4000) => page.waitForTimeout(videoDir ? ms : 60)
// 한 화면의 저장(PUT) 응답만 붙잡아 두 화면이 연달아 저장하는 경우를 만든다. 서버에는 이미 기록된 뒤다.
let held
async function openApp(embedded) {
  const tab = await context.newPage()
  await tab.exposeFunction('requestHaven', async (path, method, body) => {
    const answer = await api(path, method, body)
    if (method === 'PUT' && held?.tab === tab) { held.recorded(); await held.released }
    return answer
  })
  await tab.exposeFunction('chatHaven', turn => chat(home, turn))
  await tab.addInitScript(flag => {
    window.havenShell = {
      embedded: flag, request: window.requestHaven, chat: window.chatHaven,
      subscribe(event, connected) {
        window.onHaven = type => type === 'change' ? event() : connected(type === 'open')
        return () => { delete window.onHaven }
      }
    }
  }, embedded)
  await tab.goto(pathToFileURL(resolve('../plugin/dashboard/dist/haven.html')).href)
  return tab
}
const page = await openApp(false)
const stop = watchEvents(home, type => page.evaluate(t => window.onHaven?.(t), type).catch(() => {}))
const root = page.locator('.hv-app')
const button = (name, where = root) => where.getByRole('button', { name, exact: true })
const side = root.locator('.hv-sidebar')
const field = root.getByLabel('메시지', { exact: true })
const lane = name => root.locator('.hv-board > section[aria-label="' + name + '"]')
const pipeCard = name => root.locator('.hv-pipelines button').filter({ has: page.locator('strong', { hasText: new RegExp('^' + name + '$') }) })
const detail = root.getByLabel('파이프라인 상세')
async function capture(dir, name, where = page) {
  assert.doesNotMatch(await where.locator('.hv-app').innerText(),
    /팀원|리서처|에이전트 에이전트|\/Users\/|\/private\/|@\w+\.|api_key|haven-cmo|run_id|run_[0-9a-f]{6}|art_[0-9a-f]{6}|waiting_human|brief\.create|research\.run|content\.plan/)
  const folder = resolve('../docs/captures', dir)
  await mkdir(folder, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await where.emulateMedia({ colorScheme: theme })
    await where.locator('.hv-app[data-theme=' + theme + ']').waitFor()
    await where.screenshot({ path: resolve(folder, name + '-' + theme + '.png') })
  }
  await where.emulateMedia({ colorScheme: 'light' })
}
async function delegate(pipeline) {
  await button('파이프라인', side.locator('.hv-switch')).press('Enter')
  await pipeCard(pipeline).press('Enter')
  const request = (await api('/pipelines/' + { 기획: 'planning', 리서치: 'research' }[pipeline])).request
  await button('CMO 에이전트에게 위임하기', detail).press('Enter')
  // 위임하기는 입력 칸만 채운다: 아직 아무 실행도 없다.
  assert.equal(await field.inputValue(), request)
  return request
}
async function send(playbook) {
  const before = (await api('/projects/' + slug + '/runs')).runs.map(r => r.id)
  await pause()
  await button('보내기').press('Enter')
  await root.getByText('요청하신 일을 담당 에이전트에게 맡겼습니다.').first().waitFor({ timeout: 90000 })
  const run = await newRun(playbook, before)
  await button('작업 보드', side).press('Enter')
  return run
}
async function inLane(run, title, name, expected) {
  await lane(name).locator('button', { hasText: title }).first().waitFor({ timeout: 120000 })
  const card = await boardCard(run)
  assert.equal(card.lane, expected, title + ' 의 실제 열')
  return card
}
const seen = {}
try {
  await field.waitFor()
  if (phase === 'flow') {
    await root.locator('.hv-starters').getByRole('group', { name: '파이프라인' }).waitFor()
    await capture('pipeline', 'new-chat')
    await pause()
    await button('파이프라인', side.locator('.hv-switch')).press('Enter')
    await pipeCard('리서치').waitFor()
    assert.ok(await pipeCard('대시보드').isEnabled())
    assert.match(await pipeCard('대시보드').innerText(), /대시보드[\s\S]*화면 열기/)
    await capture('pipeline', 'cards')
    await pause()

    // 기획 파이프라인: 브리프 카드가 진행중 → 검수(CMO 검수 → 내 차례) → 승인 → 완료
    await hold('draft')
    await delegate('기획')
    const brief = await send('brief.create')
    seen.working = await inLane(brief, '브리프 만들기', '진행중', 'working')
    await pause()
    await release()
    await inLane(brief, '브리프 만들기', '검수', 'review')
    // 검수 열에서 먼저 CMO가 검수하고(6단계, 내 차례 아님) 그 뒤 승인 대기(내 차례)가 된다.
    seen.review = await waitFor(async () => {
      const card = await boardCard(brief)
      return card.status === 'waiting_human' && card
    }, '브리프가 CMO 검수 뒤 승인 대기가 되지 않았다')
    assert.ok(seen.review.turn && seen.review.lane === 'review')
    await lane('검수').getByText('● 내 차례 · 승인 대기').waitFor()
    await capture('board', 'my-turn')
    await pause()
    await lane('검수').locator('button', { hasText: '브리프 만들기' }).press('Enter')
    const drawer = root.getByLabel('카드 상세')
    await button('승인', drawer).press('Enter')
    seen.done = await inLane(brief, '브리프 만들기', '완료', 'done')
    await pause()

    // 리서치 파이프라인: 내 지침 저장 → 위임 → 기획 → 진행중 → 완료
    await button('파이프라인', side.locator('.hv-switch')).press('Enter')
    await pipeCard('미디어믹스').press('Enter')
    await detail.getByText('이 작업에는 내 지침이 쓰이지 않습니다.').first().waitFor()
    await capture('pipeline', 'unused')
    await pipeCard('리서치').press('Enter')
    await detail.getByText('작업 시작 안내').waitFor()
    const delegateButton = button('CMO 에이전트에게 위임하기', detail)
    const position = await delegateButton.evaluate(el => {
      const heading = el.closest('aside').querySelector('h2')
      const rect = el.getBoundingClientRect()
      return { next: heading.parentElement.nextElementSibling === el, top: rect.top,
        titleBottom: heading.getBoundingClientRect().bottom, visible: rect.bottom <= innerHeight }
    })
    assert.ok(position.next && position.top >= position.titleBottom && position.visible, JSON.stringify(position))
    const background = target => target.evaluate(el => getComputedStyle(el).backgroundColor)
    const green = await background(delegateButton)
    assert.notEqual(green, await background(button('닫기', detail)))
    await capture('pipeline', 'detail')
    await pause()
    seen.before = await api('/pipelines/research?project=' + slug)
    await button('고치기', detail).press('Enter')
    const text = '국내 브랜드 위주로 조사해 주세요.'
    await detail.getByLabel('내 지침').fill(text)
    await button('바뀌는 내용 확인', detail).press('Enter')
    await detail.getByText('다음에 시작하는 일부터 적용됩니다.', { exact: false }).waitFor()
    assert.equal(await background(button('저장', detail)), green)
    assert.notEqual(await background(delegateButton), green)
    assert.equal(await detail.locator('.hv-primary:enabled').count(), 1)
    const copy = button('복사해서 내 것 만들기', detail)
    assert.ok(await copy.isDisabled())
    await detail.getByText('다른 내용을 바꾸려면 열어 둔 작업을 먼저 마치거나 취소하세요.').waitFor()
    await capture('pipeline', 'confirm')
    await pause()
    await button('저장', detail).press('Enter')
    await detail.getByText('1판으로 저장했습니다. 다시 읽은 내용:').waitFor()
    const saved = (await api('/pipelines/research')).current
    assert.deepEqual(saved, { revision: 1, text })
    seen.saved = await api('/pipelines/research/instructions/1')
    seen.after = await api('/pipelines/research?project=' + slug)
    assert.equal(await detail.locator('[role=status] .hv-prose').innerText(), text)
    assert.equal(await background(delegateButton), green)
    assert.ok(await copy.isEnabled())
    await capture('pipeline', 'saved')
    await pause()
    await hold('scope')
    await delegate('리서치')
    const research = await send('research.run')
    seen.planning = await inLane(research, '리서치', '기획', 'planning')
    await capture('board', 'planning')
    await pause()
    await hold('extract')
    await inLane(research, '리서치', '진행중', 'working')
    await pause()
    await release()
    await inLane(research, '리서치', '완료', 'done')
    assert.equal((await api('/runs/' + research)).instruction_revision, 1)
    seen.list = await api('/pipelines?project=' + slug)
    console.log('브리프: 진행중 → 검수(CMO 검수 → 내 차례) → 승인 → 완료 · 리서치: 기획 → 진행중 → 완료 · 내 지침 1판 적용')
  } else {
    const failed = (await api('/projects/' + slug + '/runs')).runs.find(r => r.status === 'failed')
    assert.ok(failed, '실패한 실행이 없다')
    await button('작업 보드', side).press('Enter')
    const card = await inLane(failed.id, '브리프 만들기', '검수', 'review')
    assert.deepEqual([card.flag, card.turn], ['failed', false])
    await lane('검수').getByText('⚠ 실패', { exact: true }).waitFor()
    for (const name of ['준비', '기획', '진행중', '검수', '완료']) await lane(name).waitFor()
    await capture('board', 'failed')
    await pause(6000)
    await button('확인 필요 1건', side).press('Enter')
    const drawer = root.getByLabel('카드 상세')
    await drawer.getByText('실패한 실행입니다. 오류가 발생해 작업을 마치지 못했습니다.').waitFor()
    await button('같은 요청으로 다시 위임', drawer).waitFor()
    await capture('board', 'failed-detail')
    await pause(5000)
    await button('닫기', drawer).press('Enter')
    await lane('검수').locator('button', { hasText: '브리프 만들기' }).press('Enter')
    await button('같은 요청으로 다시 위임', drawer).press('Enter')
    await field.waitFor()
    assert.equal(await field.inputValue(), '판이 바뀌는 브리프')
    await button('작업 보드', side).press('Enter')
    seen.board = await api('/projects/' + slug + '/board')
    seen.broken = await api('/pipelines?project=' + slug)
    assert.equal(seen.broken.pipelines.find(p => p.id === 'media').instruction_error, '내 지침을 읽지 못했습니다.')
    await button('파이프라인', side.locator('.hv-switch')).press('Enter')
    await pipeCard('미디어믹스').press('Enter')
    await detail.getByText('고칠 수 없음', { exact: false }).waitFor()
    await capture('pipeline', 'broken')
    await pause(6000)
    // 두 화면이 같은 내 지침을 연달아 저장: 먼저 저장한 화면은 최신 판과 내용을 알리고 본문이 다르다고 하지 않는다.
    await pipeCard('리서치').press('Enter')
    await detail.getByText('작업 시작 안내').waitFor()
    const twice = '국내 브랜드와 해외 직구 브랜드를 함께 조사해 주세요.'
    const embedded = await openApp(true)
    const top = embedded.locator('.hv-app nav.hv-tabs')
    const other = embedded.locator('.hv-app').getByLabel('파이프라인 상세')
    await top.getByRole('button', { name: '파이프라인', exact: true }).waitFor()
    await top.getByRole('button', { name: '파이프라인', exact: true }).press('Enter')
    await embedded.locator('.hv-pipelines button').filter({ has: embedded.locator('strong', { hasText: /^리서치$/ }) }).press('Enter')
    // 두 화면 모두 저장 확인까지 간 뒤, 먼저 누른 화면의 응답만 늦게 받는다.
    for (const where of [detail, other]) {
      await button('고치기', where).press('Enter')
      await where.getByLabel('내 지침').fill(twice)
      await button('바뀌는 내용 확인', where).press('Enter')
    }
    let recorded, release
    held = { tab: page, recorded: () => recorded(), released: new Promise(r => { release = r }) }
    const first = new Promise(r => { recorded = r })
    await button('저장', detail).press('Enter')
    await first
    await button('저장', other).press('Enter')
    await other.getByText('3판으로 저장했습니다. 다시 읽은 내용:').waitFor()
    release()
    held = undefined
    const later = detail.locator('[role=status]')
    await later.getByText('2판으로 저장했습니다. 다시 읽어 보니 최신 판은 3판입니다. 지금 내용:').waitFor()
    assert.equal(await later.locator('.hv-prose').innerText(), twice)
    assert.equal(await detail.getByText('다릅니다', { exact: false }).count(), 0)
    const research = await api('/pipelines/research')
    assert.deepEqual(research.revisions, [3, 2, 1])
    for (const n of [2, 3]) assert.equal((await api('/pipelines/research/instructions/' + n)).text, twice)
    await capture('pipeline', 'concurrent')
    await pause(5000)
    await button('닫기', other).press('Enter')
    await top.getByRole('button', { name: '작업 보드', exact: true }).waitFor()
    await top.getByRole('button', { name: '작업 보드', exact: true }).press('Enter')
    await embedded.locator('.hv-board').waitFor()
    await capture('board', 'embedded', embedded)
    await top.getByRole('button', { name: '파이프라인', exact: true }).press('Enter')
    await embedded.locator('.hv-pipelines').first().waitFor()
    await capture('pipeline', 'embedded', embedded)
    console.log('실패한 브리프는 멈춘 검수 열에 "실패"로 남고 내 차례가 아니다 · 손상된 내 지침은 고칠 수 없음 · 두 화면 연달아 저장은 최신 판과 내용을 알림')
  }
  const saved = JSON.parse(await readFile(fixtures, 'utf8').catch(() => '{}'))
  await writeFile(fixtures, JSON.stringify({ ...saved, ...seen }, null, 2) + '\n')
} finally {
  await release()
  stop?.()
  const video = page.video()
  await context.close()
  if (videoDir && video) {
    await mkdir(videoDir, { recursive: true })
    await video.saveAs(resolve(videoDir, phase + '.webm'))
  }
  await browser.close()
}
