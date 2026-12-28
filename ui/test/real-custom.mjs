// 실제 Hermes + 고정 응답 모델: 내 파이프라인 복사·고치기·내 지침 → 위임 → 보드의 이름 → 실행 중 보관 → 되살리기(응답 유실)
// → 작업 골라 만들기 → 두 화면 연달아 고치기(판 충돌) → 읽지 못한 정의.
// node test/real-custom.mjs <붙잡기 파일> <모델 요청 기록> [녹화 폴더]   (e2e-ui.sh --custom 이 부른다)
import assert from 'node:assert/strict'
import { mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, chat, watchEvents } from '../../desktop/src/ui-bridge.js'

const [hang, modelLog, videoDir] = process.argv.slice(2)
const home = process.env.HERMES_HOME
const slug = 'launch'
const NAME = '신제품 출시'
const INSTRUCTION = '신제품 이름은 영문 표기를 함께 적어 주세요.'
const raw = (path, method = 'GET', body) => apiRequest(home, { path: apiPath(path, method), method, body })
async function api(path, method = 'GET', body) {
  const response = await raw(path, method, body)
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
const customs = async () => (await api('/pipelines?include_archived=true')).pipelines.filter(p => p.custom)

await api('/projects', 'POST', { slug, name: '가을 출시 캠페인' })
assert.equal((await api('/settings')).team_mode, 'team')

const browser = await chromium.launch()
const viewport = { width: 1400, height: 940 }
const context = await browser.newContext({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const pause = (ms = 3800) => page.waitForTimeout(videoDir ? ms : 60)
// 두 화면의 녹화를 한 영상으로 이을 때 쓸 전환 시각(각 탭 녹화 시작부터의 초).
const started = new Map()
const marks = {}
const mark = name => { marks[name] = (Date.now() - started.get(page)) / 1000 }
// 데스크톱 셸과 같은 다리: 실패는 상태와 문구를 데이터로 넘긴다(desktop/src/main.js). drop에 맞는 쓰기는 서버에 기록한 뒤 응답만 잃는다
// (status를 주면 응답 대신 그 서버 오류를 넘긴다).
let drop, embeddedVideo
async function openApp(embedded) {
  const before = Date.now()
  const tab = await context.newPage()
  started.set(tab, before)
  await tab.exposeFunction('requestHaven', async (path, method = 'GET', body) => {
    const response = await raw(path, method, body)
    if (drop && drop.method === method && path.endsWith(drop.suffix)) {
      const status = drop.status
      drop = undefined
      if (status) return { havenFailure: { status, error: 'Bad Gateway' } }
      throw Error('응답을 받지 못했습니다')
    }
    if (response.status < 200 || response.status >= 300) return { havenFailure: { status: response.status, error: response.json?.error } }
    return response.json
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
const detail = root.getByLabel('파이프라인 상세')
// where 는 카드 묶음(.hv-pipelines)이다. 기본은 화면의 모든 묶음.
const card = (name, where = root.locator('.hv-pipelines'), tab = page) =>
  where.locator('button').filter({ has: tab.locator('strong', { hasText: new RegExp('^' + name.replace('+', '\\+') + '$') }) })
const pipelines = () => button('파이프라인', side.locator('.hv-switch')).press('Enter')
async function capture(name, where = page) {
  assert.doesNotMatch(await where.locator('.hv-app').innerText(),
    /팀원|리서처|에이전트 에이전트|\/Users\/|\/private\/|@\w+\.|api_key|haven-cmo|custom-[0-9a-f]{6}|run_[0-9a-f]{6}|art_[0-9a-f]{6}|brief\.create|research\.run|strategy\.build|lift\.design|tracking\.build/)
  const folder = resolve('../docs/captures/custom')
  await mkdir(folder, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await where.emulateMedia({ colorScheme: theme })
    await where.locator('.hv-app[data-theme=' + theme + ']').waitFor()
    await where.screenshot({ path: resolve(folder, name + '-' + theme + '.png') })
  }
  await where.emulateMedia({ colorScheme: 'light' })
}
async function pickTask(where, title) {
  const select = where.getByLabel('더할 작업')
  const value = await select.locator('option', { hasText: new RegExp('^' + title + ' · ') }).getAttribute('value')
  await select.selectOption(value)
  await button('작업 더하기', where).press('Enter')
}

try {
  await field.waitFor()
  await pipelines()

  // 1. 기획을 복사해 내 파이프라인 만들기: 확인 전에는 아무것도 만들지 않는다.
  await card('기획').press('Enter')
  await button('복사해서 내 것 만들기', detail).press('Enter')
  await detail.getByLabel('이름').fill(NAME)
  await button('만들기 전 확인', detail).press('Enter')
  await detail.getByText('내 지침은 새로 적습니다.', { exact: false }).waitFor()
  assert.equal((await customs()).length, 0)
  await capture('copy-confirm')
  await pause()
  await button('만들기', detail).press('Enter')
  await detail.getByText('만들었습니다. 다시 읽은 내용:').waitFor()
  const [made] = await customs()
  assert.equal(made.name, NAME)
  assert.equal(made.current, null, '원본의 내 지침을 가져오지 않는다')
  await pause()

  // 2. 작업 빼기·더하기·순서 바꾸기 → 확인 뒤 저장
  await button('이름·작업 고치기', detail).press('Enter')
  await detail.getByLabel('이 파이프라인이 하는 일 (한 줄 설명)').fill('신제품을 낼 때 조사부터 전략까지 한 번에 진행합니다.')
  await button('콘텐츠 기획 빼기', detail).press('Enter')
  await pickTask(detail, '리서치')
  await detail.getByText('전략 만들기는 리서치가 있으면 함께 씁니다(없어도 시작합니다). 이 파이프라인에서는 리서치가 뒤에 있습니다.').waitFor()
  await capture('edit')
  await pause()
  await button('리서치 위로', detail).press('Enter')
  await detail.getByText('이 파이프라인에서는 리서치가 뒤에 있습니다.', { exact: false }).waitFor({ state: 'detached' })
  await button('바뀌는 내용 확인', detail).press('Enter')
  await detail.getByText('지금 진행 중인 작업은 시작할 때의 것 그대로 끝납니다.', { exact: false }).waitFor()
  assert.equal((await api('/pipelines/' + made.id)).definition_revision, 1, '확인 전에는 저장하지 않는다')
  await capture('save-confirm')
  await pause()
  await button('저장', detail).press('Enter')
  await detail.getByText('저장했습니다. 다시 읽은 내용:').waitFor()
  const edited = await api('/pipelines/' + made.id)
  assert.deepEqual([edited.definition_revision, edited.playbooks.map(b => b.title)], [2, ['브리프 만들기', '리서치', '전략 만들기']])
  await capture('saved')
  await pause()

  // 3. 내 지침 저장(4단계 화면 그대로)
  await button('고치기', detail).press('Enter')
  await detail.getByLabel('내 지침').fill(INSTRUCTION)
  await button('바뀌는 내용 확인', detail).press('Enter')
  await button('저장', detail).press('Enter')
  await detail.getByText('1판으로 저장했습니다. 다시 읽은 내용:').waitFor()

  // 4. 위임하기는 입력 칸만 채운다 → 보내면 CMO 에이전트가 이름으로 위임 → 보드 카드에 이름
  await hold('draft')
  await button('CMO 에이전트에게 위임하기', detail).press('Enter')
  assert.equal(await field.inputValue(), edited.request)
  assert.equal((await api('/projects/' + slug + '/runs')).runs.length, 0)
  await pause()
  await button('보내기').press('Enter')
  await root.getByText('요청하신 일을 담당 에이전트에게 맡겼습니다.').first().waitFor({ timeout: 90000 })
  const run = await waitFor(async () => (await api('/projects/' + slug + '/runs')).runs[0], '실행 생성')
  assert.deepEqual([run.pipeline_name, run.instruction_revision], [NAME, 1])
  await waitFor(async () => (await readFile(modelLog, 'utf8')).includes(INSTRUCTION), '실제 모델 요청의 내 지침')
  await button('작업 보드', side).press('Enter')
  await root.locator('.hv-board').getByText('파이프라인: ' + NAME, { exact: true }).waitFor()
  await capture('board-name')
  await pause()

  // 5. 실행 중 보관: 목록에서 사라지고 실행은 끝까지 간다
  await pipelines()
  await card(NAME).press('Enter')
  await button('보관하기', detail).press('Enter')
  await detail.getByText('완전히 지우지는 않습니다.', { exact: false }).waitFor()
  await capture('archive-confirm')
  await pause()
  await button('보관하기 확인', detail).press('Enter')
  await detail.getByText('보관했습니다. 다시 읽은 내용:').waitFor()
  await card(NAME, root.getByLabel('내 파이프라인')).waitFor({ state: 'detached' })
  await release()
  await waitFor(async () => (await api('/runs/' + run.id)).status === 'waiting_human', '보관 뒤 승인 대기')
  await button('작업 보드', side).press('Enter')
  await root.locator('.hv-board').getByText('파이프라인: ' + NAME + ' (보관됨)', { exact: true }).waitFor()
  await root.locator('.hv-board button', { hasText: '브리프 만들기' }).first().press('Enter')
  await button('승인', root.getByLabel('카드 상세')).press('Enter')
  await waitFor(async () => (await api('/runs/' + run.id)).status === 'succeeded', '보관 중 실행 완료')
  await pause()

  // 6. 보관한 목록에서 되살리기: 쓰기 응답만 잃어도 다시 읽은 판으로 알린다
  await pipelines()
  await root.getByText('보관한 파이프라인 1개').click()
  await card(NAME, root.getByLabel('보관한 파이프라인')).waitFor()
  await capture('archived-list')
  await card(NAME, root.getByLabel('보관한 파이프라인')).press('Enter')
  await button('되살리기', detail).press('Enter')
  drop = { method: 'POST', suffix: '/restore' }
  await button('되살리기 확인', detail).press('Enter')
  await detail.getByText('응답을 받지 못했지만 다시 읽어 보니 보낸 내용대로 4판으로 바뀌어 있습니다.').waitFor()
  assert.equal((await api('/pipelines/' + made.id)).archived, false)
  await capture('lost-response')
  await pause()

  // 7. 작업을 골라 새로 만들기(지침이 쓰이는 작업이 없는 묶음)
  await card('+ 새 파이프라인').press('Enter')
  const fresh = root.getByLabel('새 파이프라인', { exact: true }).last()
  await fresh.getByLabel('이름').fill('실험 준비')
  await fresh.getByLabel('이 파이프라인이 하는 일 (한 줄 설명)').fill('홀드아웃 실험과 추적 표를 준비합니다.')
  await pickTask(fresh, '홀드아웃 설계')
  await pickTask(fresh, '네이밍·UTM 표 만들기')
  await fresh.getByText('홀드아웃 설계는 미디어 플랜이 먼저 필요합니다.', { exact: false }).waitFor()
  await capture('pick')
  await pause()
  await button('만들기 전 확인', fresh).press('Enter')
  await button('만들기', fresh).press('Enter')
  await detail.getByText('만들었습니다. 다시 읽은 내용:').waitFor()
  await detail.getByText('이 파이프라인에는 내 지침이 적용되는 작업이 없습니다.').waitFor()
  await capture('no-instructions')
  await button('닫기', detail).press('Enter')
  await capture('cards')
  await pause()

  // 8. 데스크톱과 embedded 두 화면이 같은 파이프라인을 연달아 고친다: 뒤의 화면은 덮어쓰지 않는다
  mark('embedded')
  const embedded = await openApp(true)
  embeddedVideo = embedded.video()
  const top = embedded.locator('.hv-app nav.hv-tabs')
  const other = embedded.locator('.hv-app').getByLabel('파이프라인 상세')
  await top.getByRole('button', { name: '파이프라인', exact: true }).press('Enter')
  await card(NAME, embedded.locator('.hv-app .hv-pipelines'), embedded).press('Enter')
  await button('이름·작업 고치기', other).press('Enter')
  await other.getByLabel('이 파이프라인이 하는 일 (한 줄 설명)').fill('embedded 화면에서 적던 설명')
  await pause()
  mark('desktop')
  await card(NAME).press('Enter')
  await button('이름·작업 고치기', detail).press('Enter')
  await detail.getByLabel('이름').fill('신제품 출시 A')
  await button('바뀌는 내용 확인', detail).press('Enter')
  await button('저장', detail).press('Enter')
  await detail.getByText('저장했습니다. 다시 읽은 내용:').waitFor()
  await pause()
  mark('back')
  await button('바뀌는 내용 확인', other).press('Enter')
  await button('저장', other).press('Enter')
  await other.getByText('다른 화면에서 5판으로 바뀌었습니다. 덮어쓰지 않았습니다. 적던 내용은 그대로 두었습니다.', { exact: false }).waitFor()
  assert.equal(await other.getByLabel('이 파이프라인이 하는 일 (한 줄 설명)').inputValue(), 'embedded 화면에서 적던 설명')
  const after = await api('/pipelines/' + made.id)
  assert.deepEqual([after.definition_revision, after.name], [5, '신제품 출시 A'])
  await card('신제품 출시 A', embedded.locator('.hv-app .hv-pipelines'), embedded).waitFor()
  await capture('conflict', embedded)
  await pause()
  await button('취소', other).press('Enter')
  // 내 지침도 같은 판을 본 두 화면이 다른 글을 저장하면 뒤의 화면은 덮어쓰지 않는다. 다시 확인해 저장할 때 서버 오류가 와도
  // 다시 읽은 판과 글로 알린다.
  const mine = 'embedded 화면에서 적던 지침'
  const theirs = '데스크톱 화면에서 먼저 저장한 지침'
  await button('고치기', other).press('Enter')
  await other.getByLabel('내 지침').fill(mine)
  await button('고치기', detail).press('Enter')
  await detail.getByLabel('내 지침').fill(theirs)
  await button('바뀌는 내용 확인', detail).press('Enter')
  await button('저장', detail).press('Enter')
  await detail.getByText('2판으로 저장했습니다. 다시 읽은 내용:').waitFor()
  await button('바뀌는 내용 확인', other).press('Enter')
  await button('저장', other).press('Enter')
  await other.getByText('다른 화면에서 2판으로 바뀌었습니다. 덮어쓰지 않았습니다. 적던 내용은 그대로 두었습니다. 지금 내용:').waitFor()
  assert.equal(await other.getByLabel('내 지침').inputValue(), mine)
  assert.deepEqual((await api('/pipelines/' + made.id)).revisions, [2, 1])
  assert.equal((await api('/pipelines/' + made.id + '/instructions/2')).text, theirs)
  await capture('instruction-conflict', embedded)
  await pause()
  await button('바뀌는 내용 확인', other).press('Enter')
  assert.equal(await other.locator('del').innerText(), theirs)
  drop = { method: 'PUT', suffix: '/instructions', status: 502 }
  await button('저장', other).press('Enter')
  await other.getByText('서버가 오류를 알렸지만 다시 읽어 보니 보낸 내용대로 3판으로 저장돼 있습니다. 다시 읽은 내용:').waitFor()
  assert.equal(await other.getByText('저장하지 못했습니다', { exact: false }).count(), 0)
  assert.deepEqual((await api('/pipelines/' + made.id)).current, { revision: 3, text: mine })
  await capture('instruction-502', embedded)
  await pause()
  await button('닫기', other).press('Enter')
  await capture('embedded', embedded)
  await pause()
  mark('closed')
  await embedded.close()

  // 9. 새 대화 빈 화면의 시작 버튼: 내 파이프라인이 따로 보이고 보관한 것은 없다
  await button('＋ 새 대화', side).press('Enter')
  const starters = root.locator('.hv-starters').getByRole('group', { name: '내 파이프라인' })
  await starters.getByText('신제품 출시 A').waitFor()
  await capture('new-chat')
  await pause()

  // 10. 정의 파일이 망가진 파이프라인은 그 카드만 오류로 보인다
  const broken = (await customs()).find(p => p.name === '실험 준비')
  await writeFile(resolve(process.env.HAVEN_HOME, 'config/custom-pipelines', broken.id + '.json'), '[')
  await pipelines()
  await root.getByLabel('내 파이프라인').getByText('파이프라인 정의를 읽지 못했습니다.').waitFor()
  await card('신제품 출시 A').waitFor()
  await capture('unreadable')
  await pause()
  // 11. 아직 내 작업을 만드는 화면이 없는 번들도 새 구성원이 든 정의를 열 수 있다.
  await button('＋ 새 대화', side).press('Enter')
  const task = { agent: 'performance', instruction: '주요 소식을 정리한다.', sections: ['요약'], reads: [] }
  await api('/custom-tasks', 'POST', { ...task, request_key: 'weekly', name: '주간 소식' })
  const monthly = await api('/custom-tasks', 'POST', { ...task, request_key: 'monthly', name: '월간 소식' })
  const members = (await api('/custom-tasks')).tasks.map(t => t.member)
  await api('/pipelines', 'POST', { request_key: 'news', name: '소식 정리', description: '', playbooks: members })
  await api('/custom-tasks/' + monthly.id + '/archive', 'POST', { base_revision: 1 })
  await pipelines()
  await card('소식 정리').press('Enter')
  for (const title of ['주간 소식', '월간 소식']) await detail.getByText(title, { exact: true }).waitFor()
  await button('이름·작업 고치기', detail).press('Enter')
  await detail.getByText('Haven에 있는 작업 13개', { exact: false }).waitFor()
  assert.equal(await detail.getByLabel('더할 작업').locator('option:not([value=""])').count(), 13)
  assert.doesNotMatch(await detail.innerText(), /custom\.run|task-[0-9a-f]{6}/)
  console.log('내 작업·보관한 작업이 담긴 상세와 편집 열림 · 기본 작업 13개 확인')
  console.log('복사·고치기·확인 뒤 저장 · 내 지침이 실제 모델 요청에 · 보드에 파이프라인 이름 · 실행 중 보관 뒤 완료 · 되살리기 응답 유실 · 작업 골라 만들기 · 두 화면 판 충돌 · 읽지 못한 정의')
} finally {
  await release()
  stop?.()
  const video = page.video()
  await context.close()
  if (videoDir && video) {
    await mkdir(videoDir, { recursive: true })
    await video.saveAs(resolve(videoDir, 'custom.webm'))
    if (embeddedVideo) await embeddedVideo.saveAs(resolve(videoDir, 'custom-embedded.webm'))
    await writeFile(resolve(videoDir, 'marks.json'), JSON.stringify(marks) + '\n')
  }
  await browser.close()
}
