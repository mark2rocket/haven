// 실제 플러그인·채팅·프로젝트 폴더를 거친다. 두 번째 실행만 작성 전에 시작 판을 손상시킨다.
import assert from 'node:assert/strict'
import { mkdir, readFile, realpath, rm, writeFile } from 'node:fs/promises'
import { join, resolve, sep } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, chat, watchEvents } from '../../desktop/src/ui-bridge.js'
import { displayFolders } from './folder-display.mjs'

const [hold, videoDir] = process.argv.slice(2)
const { HOME: home, HERMES_HOME: hermes, HAVEN_HOME: haven, E2E_TASK_PROJECT: project } = process.env
assert.match(home, /^\/(private\/)?tmp\/hv-[\w-]{6}$/)
assert.equal(await realpath(home), home)
assert.equal(await realpath(haven), join(home, '.haven'))
assert.equal(project, 'weekly')
assert.ok(hold.startsWith(home + sep))
const title = '주간 보고'
const pipeline = '주간 정리'
const release = () => rm(hold, { force: true })
const captures = resolve('../docs/captures/task')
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
await api('/projects', 'POST', { slug: project, name: '가을 출시 캠페인' })
await mkdir(captures, { recursive: true })
const browser = await chromium.launch()
const viewport = { width: 1480, height: 1080 }
const page = await browser.newPage({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const root = page.locator('.hv-app')
const side = root.locator('.hv-sidebar')
const task = root.getByLabel('작업 칸', { exact: true })
const detail = root.getByLabel('파이프라인 상세', { exact: true })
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
  assert.ok(!/\/Users\/|\/private\/|\/tmp\/|@\w+\.|api_key|haven-cmo|custom\.run|custom_result|(?:task-|art_|run_|custom-)[a-f0-9]{6}/.test(
    await root.innerText()), '캡처에 내부 정보가 있습니다.')
  await page.screenshot({ path: join(captures, name + '.png') })
  await pause()
}

async function send(damaged = false) {
  const before = (await runs()).length
  await writeFile(hold, damaged ? '' : 'draft')
  await press('CMO 에이전트에게 요청', task)
  const message = root.getByLabel('메시지', { exact: true })
  assert.equal(await message.inputValue(), '「주간 보고」 작업을 시작해 주세요.')
  assert.equal((await runs()).length, before)
  await pause()
  await press('보내기')
  const run = await until(async () => (await active()).find(r => r.task_name === title), '채팅 위임')
  assert.ok(run.basic_checks_only && run.task_revision === 1)
  return run.id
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
  await root.getByText('주간 보고처럼', { exact: false }).waitFor()
  await capture('empty')
  await press('+ 새 작업 만들기')
  await task.getByLabel('이름', { exact: true }).fill(title)
  await task.getByLabel('맡을 에이전트').selectOption('performance')
  await task.getByLabel('무엇을 하는 작업인가').fill('이번 주 캠페인 진행 상황을 요약하고 다음 주에 할 일을 정리합니다.')
  await task.getByLabel('결과물 틀').fill('요약\n다음 주')
  await capture('editor')
  await press('저장', task)
  await task.getByText('1판으로 저장했습니다.').waitFor()
  await press('닫기', task)
  // 저장 응답에는 member가 없다. 목록을 다시 읽어 작업 카드가 나타난 뒤에 고른다.
  await card(title).waitFor()
  await card('+ 새 파이프라인').press('Enter')
  const form = root.locator('form[aria-label="새 파이프라인"]')
  await form.getByLabel('이름').fill(pipeline)
  const pick = form.getByLabel('더할 작업')
  assert.deepEqual(await pick.locator('optgroup').evaluateAll(groups => groups.map(g => [g.label, g.children.length])),
    [['Haven에 있는 작업 13개', 13], ['내 작업 1개', 1]])
  const member = (await api('/custom-tasks')).tasks[0].member
  await pick.selectOption(member)
  await press('작업 더하기', form)
  await press('만들기 전 확인', form)
  await press('만들기', root.getByLabel('저장 전 확인'))
  await detail.getByText(title, { exact: true }).waitFor()
  await press('이름·작업 고치기', detail)
  await detail.getByText('Haven에 있는 작업 13개 · 내 작업 1개', { exact: false }).waitFor()
  await capture('groups')
  await press('취소', detail.locator('form[aria-label="파이프라인 고치기"]'))
  await press('닫기', detail)
  await card(title).press('Enter')
  const id = await send()
  await press('작업 보드', side)
  const tile = root.locator('.hv-board button').filter({ hasText: title })
  await tile.getByText('지금: 작성', { exact: false }).waitFor({ timeout: 180000 })
  await tile.getByText('기본 검사만').waitFor()
  await capture('board', 'dark')
  await release()
  await until(async () => (await api('/runs/' + id)).reason?.kind === 'approval', 'CMO 검수와 승인')
  await press('프로젝트', side)
  const approval = root.getByRole('article', { name: title + ' 승인 카드' })
  await button('승인', approval).waitFor({ timeout: 180000 })
  await approval.locator('.hv-review').getByText('기본 검사만').waitFor()
  await approval.getByText('숫자·출처는 직접 확인하세요.').waitFor()
  await capture('approval')
  await capture('approval-dark', 'dark')
  await press('열기', approval)
  await press('넓게 보기')
  const viewer = root.getByLabel('산출물 상세', { exact: true })
  await viewer.getByText(title + ' v1').waitFor()
  await viewer.getByText('기본 검사만', { exact: true }).first().waitFor()
  await viewer.getByText('다음 주', { exact: true }).waitFor()
  await viewer.locator('.hv-review').waitFor()
  await viewer.getByText('내 승인 대기', { exact: true }).waitFor()
  await viewer.locator('select').filter({ has: page.locator('option:checked', { hasText: '내 승인 대기' }) }).waitFor()
  await capture('result')
  await capture('result-dark', 'dark')
  const download = page.waitForEvent('download')
  await press('HTML 내보내기', viewer)
  const file = await download
  assert.equal(file.suggestedFilename(), title + ' v1.html')
  assert.ok((await readFile(await file.path(), 'utf8')).includes('기본 검사만'))
  await press('승인 카드로 이동', viewer)
  await approval.and(page.locator(':focus')).waitFor()
  await button('수정 요청', approval).waitFor()
  await press('승인', approval)
  await until(async () => (await api('/runs/' + id)).status === 'succeeded', '사람 승인')
  const folder = await until(async () => (await api('/folders')).projects.find(p =>
    p.project === project && p.filled_at && !p.pending && !p.last_error && p.file_count > 0), '폴더 갱신')
  const copy = await realpath(join(folder.path, '7 내 작업', title + ' v1.md'))
  assert.ok(copy.startsWith(home + sep))
  assert.ok((await readFile(copy, 'utf8')).includes('기본 검사만'))
  await press('설정 · AI 모델', side)
  await press('프로젝트 폴더')
  await root.getByRole('article', { name: folder.name }).getByText('파일 ' + folder.file_count + '개', { exact: false }).waitFor()
  await capture('folder')

  await pipelines()
  await card(title).press('Enter')
  const damaged = await send(true)
  const snapshot = join(haven, 'workspaces', project, 'runs', damaged, 'custom-task.json')
  assert.equal(await realpath(snapshot), snapshot)
  await writeFile(snapshot, '{')
  await release()
  const stopped = await until(async () => {
    const run = await api('/runs/' + damaged)
    return run.reason?.cancel_only && run
  }, '손상 사유')
  await press('프로젝트', side)
  const cancel = root.locator('article.hv-card').filter({ hasText: stopped.reason.message })
  await button('취소', cancel).waitFor({ timeout: 180000 })
  assert.deepEqual(await cancel.getByRole('button').allTextContents(), ['취소'])
  await capture('cancel-only')
  await press('취소', cancel)
  await until(async () => (await api('/runs/' + damaged)).status === 'cancelled', '손상된 실행 취소')

  await pipelines()
  await card(title).press('Enter')
  await task.getByLabel('무엇을 하는 작업인가').fill('이번 주 성과와 다음 주 우선순위를 정리합니다.')
  await press('저장', task)
  await task.getByText('2판으로 저장했습니다.').waitFor()
  await press('판 기록', task)
  await press('1판 보기', task)
  await button('이 판으로 되돌리기', task).scrollIntoViewIfNeeded()
  await pause()
  await press('보관하기', task)
  await press('보관하기 확인', task)
  await task.getByText('3판으로 보관했습니다.').waitFor()
  await press('닫기', task)
  await card(pipeline).press('Enter')
  await detail.getByText('보관된 내 작업', { exact: false }).waitFor()
  await capture('archived')
  assert.equal((await active()).length, 0)
  if (videoDir) {
    await mkdir(videoDir, { recursive: true })
    const video = page.video()
    await page.close()
    await video.saveAs(resolve(videoDir, 'task.webm'))
  }
} finally {
  stop?.()
  await release()
  try {
    for (const run of await active()) await api('/runs/' + run.id + '/cancel', 'POST')
    assert.equal((await active()).length, 0, '끝나지 않은 실행이 있습니다.')
  } finally {
    await browser.close()
  }
}
console.log('내 작업 만들기·파이프라인 구성·채팅 위임·승인·HTML과 폴더 사본·취소·판 기록·보관 확인')
