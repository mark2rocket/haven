import { displayFolders } from './folder-display.mjs'
import { exerciseTeam } from './real-team.mjs'
import { exerciseM4 } from './real-content.mjs'
import { exerciseM3 } from './real-planning.mjs'
import { exerciseDirectChat, exerciseM2 } from './real-workspace.mjs'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
import { cp, mkdir, readFile, writeFile } from 'node:fs/promises'
import { execFileSync } from 'node:child_process'
import { apiRequest } from '../../desktop/src/gateway-attach.js'

const [port, scratch, hermes] = process.argv.slice(2)
const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({
  viewport: { width: 1440, height: 960 },
  locale: 'ko-KR',
  colorScheme: 'light'
})
page.setDefaultTimeout(90000)
// Hermes가 선택한 프로필을 쿼리에 붙여도 폴더 응답만 가린다.
await page.route(url => url.pathname === '/api/plugins/haven-marketing/folders', async route => {
  const response = await route.fetch()
  assert.equal(response.status(), 200)
  await route.fulfill({ response, json: displayFolders(await response.json()) })
})
const slug = 'ui-' + Date.now()
const root = page.locator('.hv-app')
let receivedEvents = 0
page.on('websocket', (socket) => {
  if (new URL(socket.url()).pathname === '/api/plugins/haven-marketing/events') {
    socket.on('framereceived', () => {
      receivedEvents++
    })
  }
})
const button = (name, where = root) => where.getByRole('button', { name, exact: true })
const heading = (name) => root.getByRole('heading', { name, exact: true })
const captureDir = scratch + '/captures'
await mkdir(captureDir, { recursive: true })
async function captureBoth(dir, name, region = root, clip) {
  assert.doesNotMatch(await root.innerText(), /팀원|리서처|에이전트 에이전트|\/Users\/|\/private\/|api_key|[\w.-]+@[\w.-]+\./)
  const shot = suffix => region.screenshot({ path: dir + '/' + name + suffix + '.png', clip })
  await shot('')
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.locator('.hv-app[data-theme=dark]').waitFor()
  await shot('-dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await page.locator('.hv-app[data-theme=light]').waitFor()
}
async function capture(name, region = root) {
  if (name === 'home' || name === 'tracking') return captureBoth(captureDir, name)
  await region.screenshot({ path: captureDir + '/' + name + '.png' })
}
const api = async (path, method = 'GET', body) => {
  const response = await apiRequest(process.env.HERMES_HOME, {
    path: '/api/plugins/haven-marketing' + path,
    method,
    body
  })
  assert.ok(response.status < 300, response.json?.error || String(response.status))
  return response.json
}
async function waitFor(read, description) {
  const end = Date.now() + 90000
  while (Date.now() < end) {
    const value = await read()
    if (value) return value
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  throw new Error(description)
}
const cards = () => root.getByRole('article')
try {
  // Hermes CLI는 일회용 로그인 링크를 터미널에만 발행한다. 격리 프로필의 링크를
  // 메모리에서 브라우저로 전달한다. 링크를 파일, 오류 메시지, 명령 인자에 남기지 않는다.
  const link = execFileSync(
    'python3',
    [
      '-c',
      `
import os, pty, re, subprocess, sys
master, slave = pty.openpty()
child = subprocess.Popen([sys.argv[1], "dashboard", "--no-open", "--port", sys.argv[2]],
                         stdout=slave, stderr=slave, stdin=subprocess.DEVNULL)
os.close(slave)
output = bytearray()
try:
    while True:
        chunk = os.read(master, 4096)
        if not chunk: break
        output.extend(chunk)
except OSError:
    pass
finally:
    os.close(master)
if child.wait() or not (url := re.search(rb"http://127[.]0[.]0[.]1:" + sys.argv[2].encode()
                                         + rb"/webapp/launch#[^\\s]+", output)):
    sys.exit("격리 Hermes 로그인 링크를 받지 못했습니다.")
sys.stdout.buffer.write(url.group())
`,
      hermes,
      port
    ],
    { timeout: 15000, encoding: 'utf8' }
  ).trim()
  await page.goto(link).catch(() => {
    throw new Error('격리 Hermes 로그인 페이지 연결 실패')
  })
  await page
    .waitForURL((url) => url.pathname !== '/webapp/launch' && !url.hash, { timeout: 15000 })
    .catch(() => {
      throw new Error('Hermes가 일회용 로그인 링크를 확인하지 못했습니다.')
    })
  await page.goto('http://127.0.0.1:' + port + '/haven')
  await root.getByRole('status').and(root.locator('[data-gateway="running"]')).waitFor({ state: 'attached' })
  await button('새 프로젝트').click()
  await root.getByLabel('프로젝트 이름').fill('가을 신제품 캠페인')
  await root.getByLabel('프로젝트 코드').fill(slug)
  await button('프로젝트 만들기').click()
  await heading('가을 신제품 캠페인').waitFor()
  const firstTab = root.locator('.hv-tabs button').first()
  assert.equal(await firstTab.innerText(), '채팅')
  assert.equal(await firstTab.getAttribute('aria-current'), 'page')
  await root.getByPlaceholder('CMO 에이전트에게 말하기…').waitFor()
  await button('브리프 만들기').click()
  await root.getByLabel('브리프 제목').fill('가을 신제품 출시')
  await root.getByLabel('목표·기간·예산·제약').fill('구매 전환, 12월 15일~1월 15일, 3천만 원, 할인 문구 금지')
  await button('실행 시작').click()
  const brief = cards().filter({ hasText: '가을 신제품 출시' }).first()
  await button('승인', brief).waitFor()
  await root.getByText('/home/example/Haven/가을 신제품 캠페인', { exact: true }).waitFor()
  assert.equal(await button('폴더 열기').count(), 0)
  await capture('home')
  await capture('approval-pending', brief)
  await brief.focus()
  await page.keyboard.press('r')
  assert.equal(await button('수정 요청 보내기').isDisabled(), true)
  await root.getByLabel('수정할 내용').fill('경쟁사 언급 금지')
  await capture('approval-revision', brief)
  await button('수정 요청 보내기').click()
  await brief.getByText('가을 신제품 출시 · v2', { exact: true }).waitFor()
  await button('승인', brief).waitFor()
  await brief.focus()
  await page.keyboard.press('a')
  await button('추적 표 만들기').waitFor()
  const list = async () => (await api('/projects/' + slug + '/artifacts')).artifacts
  const base = (await list()).find((x) => x.type === 'brief')
  assert.equal(base.effective_version, 2)

  const item = {
    level: 'campaign',
    tokens: { brand: 'haven', channel: 'naver', objective: 'conv', date: '261215' },
    landing_url: 'https://haven.example/launch',
    utm_source: 'naver',
    utm_medium: 'cpc'
  }
  execFileSync(
    hermes,
    ['haven', 'run', 'tracking.build', '--project', slug, '--args', JSON.stringify({ items: [item] })],
    { stdio: 'pipe' }
  )
  const naming = cards().filter({ hasText: '네이밍 표' }).first()
  await button('승인', naming).waitFor()
  await naming.getByText('루틴', { exact: true }).waitFor()
  // 실행 중인 고정 응답 공급자의 격리 사본에서 브리프 목표만 바꾼다.
  const fixtureFile = scratch + '/evals/judge-fixtures.json'
  const fixtures = JSON.parse(await readFile(fixtureFile, 'utf8'))
  fixtures['brief.create/draft'].goal.statement = '신제품 재구매를 늘린다'
  await writeFile(fixtureFile, JSON.stringify(fixtures))
  await api('/runs', 'POST', {
    project: slug,
    playbook: 'brief.create',
    args: { request: '재구매 목표로 수정', title: '가을 신제품 출시', artifact_id: base.artifact_id }
  })
  const revision = cards().filter({ has: page.getByText('가을 신제품 출시 · v3', { exact: true }) })
  await button('승인', revision).click()
  await waitFor(
    async () => (await list()).find((x) => x.type === 'brief')?.effective_version === 3,
    '브리프 v3 승인'
  )
  const normal = button('승인', naming)
  if (await normal.isVisible()) await normal.click()
  await button('그대로 승인', naming).waitFor()
  await naming.getByText(/현재 v3.*재구매/).waitFor()
  await capture('approval-drifted', naming)
  await button('그대로 승인', naming).click()
  const utm = cards().filter({ hasText: 'UTM 표' }).first()
  if (await button('승인', utm).isVisible()) await button('승인', utm).click()
  await button('다시 만들기', utm).click()
  await utm.getByRole('heading', { name: /v2$/ }).waitFor()
  await button('승인', utm).click()
  await waitFor(
    async () =>
      (await list()).filter((x) => ['naming_table', 'utm_table'].includes(x.type) && x.effective_version)
        .length === 2,
    '추적 표 두 장 승인'
  )

  // 이번에는 폼에서 값을 바꿔 새 표를 보낸다. 사람이 고른 브리프와 등록된 채널을 쓴다.
  await button('추적 표 만들기').click()
  await root.getByLabel('브랜드', { exact: true }).fill('haven')
  await root.getByLabel('채널', { exact: true }).fill('naver')
  await root.getByLabel('목표 코드', { exact: true }).fill('conv')
  await root.getByLabel('날짜', { exact: true }).fill('261217')
  await root.getByLabel('랜딩 URL', { exact: true }).fill('https://haven.example/launch')
  await root.getByLabel('UTM 소스', { exact: true }).fill('naver')
  await root.getByLabel('UTM 매체', { exact: true }).fill('cpc')
  await button('실행 시작').click()
  await naming.getByText('직접 요청', { exact: true }).waitFor()
  assert.equal(await button('묶음 전체 승인').count(), 0)
  // UTM 재생성에서 네이밍 표도 새로 저장될 수 있다. 직접 요청한 카드의 직전 버전과 대조한다.
  const latest = (await list()).find(x => x.type === 'naming_table').versions.at(-1)
  assert.equal(latest.status, 'in_review')
  assert.ok(latest.version > 1)
  await naming.getByRole('heading', { name: new RegExp('v' + latest.version + '$') }).waitFor()
  await button('v' + (latest.version - 1) + '와 비교', naming).click()
  await naming.getByText('표 행', { exact: true }).waitFor()
  assert.match(await naming.innerText(), /단계 캠페인/)
  assert.doesNotMatch(await naming.innerText(), /\brows\b|단계 campaign/)
  await button('승인', naming).click()
  await button('승인', utm).click()
  await waitFor(
    async () => (await list()).find((x) => x.type === 'utm_table')?.effective_version === 3,
    '입력 폼에서 만든 표 v3 승인'
  )

  await button('산출물').click()
  await root.getByRole('button', { name: /UTM 표 · 가을/ }).click()
  await root.getByRole('table').waitFor()
  await page.setViewportSize({ width: 1024, height: 960 })
  const widths = await root.getByRole('table').evaluate((table) => {
    const index = [...table.tHead.rows[0].cells].findIndex((cell) => cell.textContent === '최종 URL')
    return {
      urlWidth: table.tBodies[0].rows[0].cells[index].clientWidth,
      documentWidth: document.documentElement.scrollWidth
    }
  })
  assert.ok(widths.urlWidth >= 160, '최종 URL 열 최소 너비')
  assert.ok(widths.documentWidth <= 1024, '표 안에서만 가로 스크롤')
  await page.setViewportSize({ width: 1440, height: 960 })
  await capture('tracking')
  const pending = page.waitForEvent('download')
  await button('CSV 내보내기').click()
  const download = await pending
  const bytes = await readFile(await download.path())
  assert.equal(bytes.subarray(0, 3).toString('hex'), 'efbbbf')
  assert.match(bytes.toString(), /utm_source/)
  assert.match(bytes.toString(), /https:\/\/haven.example\/launch/)
  await button('닫기').click()
  await button('설정').click()
  await root.getByLabel('추가할 코드').fill('organic')
  await root.getByLabel('표시 이름', { exact: true }).last().fill('자연 유입')
  await button('어휘에 추가').click()
  await waitFor(
    async () => (await api('/contracts/channel_vocab?project=' + slug)).effective.channels.organic,
    '채널 어휘 저장'
  )
  await root.getByLabel('규칙 종류', { exact: true }).selectOption('naming_rules')
  await root.getByLabel('캠페인 이름 예시 (한 줄에 하나)').fill('haven-meta-conv-261215\nhaven-naver-conv-261216')
  await button('규칙 추론').click()
  await heading('제안한 규칙').waitFor()
  const proposal = root
    .locator('section')
    .filter({ has: page.getByRole('heading', { name: '제안한 규칙', exact: true }) })
    .last()
  assert.match(await proposal.innerText(), /브랜드 · 채널 · 목표 코드 · 날짜/)
  assert.doesNotMatch(await proposal.innerText(), /separator|brand|channel|objective|date/)
  assert.equal((await api('/contracts/naming_rules?project=' + slug)).effective.separator, '_')
  await capture(
    'contracts',
    root
      .locator('section.hv-sheet')
      .filter({ has: page.getByRole('heading', { name: '기존 이름에서 규칙 찾기', exact: true }) })
      .last()
  )
  await button('제안 적용').click()
  await waitFor(
    async () => (await api('/contracts/naming_rules?project=' + slug)).effective.separator === '-',
    '사람이 제안을 적용'
  )
  await button('답변 형식').click()
  await root.getByLabel('적용 범위').selectOption('project')
  await root.getByLabel('결론 먼저').selectOption('false')
  await button('답변 형식 저장').click()
  await root.getByText('저장했습니다. 새 세션부터 적용됩니다.').waitFor()
  assert.equal((await api('/projects/' + slug)).settings.response_format.conclusion_first, false)
  await capture('settings')
  await button('다크 모드').click()
  await capture('dark')
  await button('라이트 모드').click()
  await exerciseM2({ root, page, slug, api, scratch, button, waitFor, captureBoth })
  await exerciseM3({ root, page, slug, api, scratch, button, waitFor, captureBoth })
  await exerciseM4({ root, page, slug, api, scratch, button, waitFor, captureBoth })
  await exerciseTeam({ root, page, slug, api, scratch, button, waitFor, captureBoth })
  await exerciseDirectChat({ root, api, button, waitFor })
  // 이 검사가 시작한 격리 게이트웨이만 종료하고 대시보드의 상태 갱신을 기다린다.
  const { pid } = JSON.parse(await readFile(process.env.HERMES_HOME + '/gateway.pid', 'utf8'))
  assert.ok(Number.isSafeInteger(pid) && pid > 1)
  process.kill(pid, 'SIGTERM')
  await root.getByText('에이전트 실행 서비스 중단', { exact: true }).waitFor({ timeout: 30000 })
  assert.equal(await root.locator('.hv-toolbar [role=status]').getAttribute('data-gateway'), 'stopped')
  assert.equal(await root.locator('.hv-toolbar [data-state="ok"]').count(), 0)
  assert.doesNotMatch(await root.locator('.hv-toolbar').innerText(), /연결됨/)
  for (const name of ['home', 'home-dark', 'settings', 'dark', 'tracking', 'tracking-dark']) {
    await cp(captureDir + '/' + name + '.png', new URL('../../docs/captures/m1/' + name + '.png', import.meta.url))
  }
  for (const dir of ['m2', 'm3', 'm4', 'team']) {
    await cp(scratch + '/' + dir, new URL('../../docs/captures/' + dir + '/', import.meta.url), { recursive: true })
  }
  console.log(receivedEvents ? '대시보드 이벤트 수신 ' + receivedEvents + '건' : '대시보드 주기적 재조회')
  console.log(
    '실제 대시보드 · 브리프 수정·승인 · 루틴 표 두 장 근거 변경·승인 · CSV 바이트 · 계약 추론·적용 · 설정 저장 확인'
  )
} catch (error) {
  console.error(
    'Haven 화면 상태:',
    (await root.innerText({ timeout: 1000 }).catch(() => '화면 없음')).slice(-1800)
  )
  throw error
} finally {
  await browser.close()
}
