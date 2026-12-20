import assert from 'node:assert/strict'
import { readFile, mkdir, writeFile, unlink } from 'node:fs/promises'

export async function exerciseM2({ root, page, slug, api, scratch, button, waitFor, captureBoth }) {
  const dir = scratch + '/m2'
  await mkdir(dir)
  await page.setViewportSize({ width: 1660, height: 2100 })
  const capture = async (name) => {
    await root.evaluate((el) => el.scrollIntoView({ block: 'start' }))
    await captureBoth(dir, name)
  }
  const click = async (name, where) => button(name, where).click()
  const project = '/projects/' + slug
  assert.equal(await root.locator('.hv-tabs').count(), 1)
  const port = (await readFile(scratch + '/cdp.port', 'utf8')).trim()
  const connected = await api('/connectors/ego_browser/connect', 'POST', {
    endpoint: 'ws://127.0.0.1:' + port + '/devtools/browser/fake'
  })
  assert.equal(connected.status, 'connected')
  await click('관리·연동')
  await click('연동')
  const ego = root.locator('section[aria-label="ego 브라우저"]')
  await click('연결 시험', ego)
  await ego.locator('p[role=status]').filter({ hasText: '연결됨' }).waitFor()
  await root.getByLabel('이 프로젝트의 리서치 브라우저').selectOption('ego_browser')
  await click('브라우저 저장')
  await waitFor(async () => (await api(project)).settings.research_browser === 'ego_browser', '브라우저 지정')
  await click('권한', ego)
  const level = async (value) =>
    waitFor(
      async () =>
        (await api('/access')).grants.some(
          (g) => g.agent === 'cmo' && g.connector_id === 'ego_browser' && g.level === value
        ),
      'CMO 에이전트 읽기 권한 ' + value
    )
  await click('CMO 에이전트 읽기', ego)
  await capture('access')
  await click('권한 변경', ego)
  await level('read')
  await ego.locator('button[aria-label="CMO 에이전트 읽기"][aria-pressed=true]').waitFor()
  await click('CMO 에이전트 없음', ego)
  await click('권한 변경', ego)
  await level('none')
  console.log('연결 시험과 권한 부여·회수 확인')
  await click('홈')
  await click('리서치 시작')
  await root.getByLabel('리서치 제목').fill('Acme 시장 조사')
  await root.getByLabel('조사 질문').fill('Acme 의 시장 위치와 구매층을 조사해 줘')
  await click('실행 시작')
  await root.getByRole('button', { name: /● Acme 시장 조사/ }).waitFor()
  await click('산출물')
  await root.getByRole('button', { name: /Acme 시장 조사/ }).click()
  await root.getByText('사실 2건', { exact: true }).waitFor()
  assert.equal(await root.locator('tbody q').count(), 2)
  assert.match(await root.innerText(), /미확인 사유/)
  await capture('research')
  await button('이 버전을 만든 대화').press('Enter')
  await root.getByText(/위임 대화/).waitFor({ timeout: 15000 })
  const history = root.locator('[aria-label="대화 내용"]')
  await history.locator('.hv-bubble').first().waitFor({ timeout: 15000 })
  const open = button('옆에서 열기', history)
  await open.press('Enter')
  await root.locator('.hv-panel h2:focus').waitFor()
  await root.locator('.hv-panel').getByText('사실 2건', { exact: true }).waitFor()
  await page.keyboard.press('Escape')
  await waitFor(() => open.evaluate(el => el === document.activeElement), '산출물 카드로 초점 복귀')
  const chip = root.locator('button.hv-source').first()
  await chip.press('Enter')
  await root.locator('mark').waitFor()
  assert.doesNotMatch(await root.innerText(), /Kanban task|run_id|haven_submit|waiting_human|\/private\/tmp/)
  assert.match(await root.innerText(), /시장 위치와 구매층/)
  await capture('conversation')
  await click('확인함')
  await root.getByText('✓ 사람 확인', { exact: true }).waitFor()
  assert.ok((await api(project + '/evidence')).evidence.some((e) => e.level === 'L3'))
  await button('증거 닫기').press('Escape')
  await waitFor(() => chip.evaluate((el) => el === document.activeElement), '출처 버튼으로 초점 복귀')
  await click('에이전트별', root.locator('.hv-chat'))
  await root.getByLabel('대화 상대').selectOption('haven-researcher')
  await root.getByText(/위임 대화/).waitFor()
  await click('CMO 에이전트에게 지시하기')
  await root.getByLabel('메시지').fill('이번 주 캠페인 진행 상황을 알려 주세요.')
  await click('보내기')
  await root.getByText('확인.', { exact: true }).waitFor({ timeout: 30000 })
  console.log('리서치, 버전별 대화와 증거 확인, CMO 에이전트 직접 대화 확인')
  await click('작업 보드')
  await root
    .locator('.hv-board')
    .getByRole('button', { name: /리서치/ })
    .first()
    .click()
  assert.equal(await root.locator('.hv-board > section').count(), 5)
  await click('검사 결과')
  await root.getByText('인용구 대조', { exact: true }).waitFor()
  await capture('board')
  await click('닫기')
  // 임계치는 격리 설정에만 쓴다. 스크립트가 종료할 때 원래 값으로 되돌린다.
  const settings = process.env.HAVEN_HOME + '/config/settings.json'
  const saved = await readFile(settings, 'utf8').catch((err) => {
    if (err.code !== 'ENOENT') throw err
    return '{}'
  })
  const start = async () =>
    api('/runs', 'POST', { project: slug, playbook: 'research.run', args: { request: '경쟁사 가격 조사' } })
  await writeFile(settings, JSON.stringify({ ...JSON.parse(saved), stall_seconds: { judge: 15 } }))
  await writeFile(scratch + '/hang', '')
  const stalled = await start()
  // 정체(조사 질문 확정)와 입력 필요(대기 중 입력)는 둘 다 기획 열의 내 차례 카드다(부록 C.1 작업 보드의 열).
  const turn = root.locator('.hv-board section[aria-label="기획"]')
  await turn.getByRole('button', { name: /정체/ }).click({ timeout: 180000 })
  const drawer = root.locator('.hv-drawer')
  await button('재시도', drawer).waitFor()
  assert.equal(await button('건너뛰기', drawer).count(), 0)
  await capture('stalled')
  await click('취소', drawer)
  await waitFor(async () => (await api('/runs/' + stalled.run_id)).status === 'cancelled', '정체 취소')
  await unlink(scratch + '/hang')
  await writeFile(settings, saved)
  const setRead = (level) =>
    api('/access', 'PUT', { agent: 'researcher', connector_id: 'ego_browser', level })
  await setRead('none')
  const paused = await start()
  await turn.getByRole('button', { name: /입력 필요/ }).click()
  await button('건너뛰기', drawer).waitFor()
  await capture('input')
  await click('검사 결과', drawer)
  await drawer.locator('.hv-sheet').getByText(/리서치 에이전트에게는 .*읽기 권한/).waitFor()
  assert.doesNotMatch(await drawer.innerText(), /researcher/)
  await setRead('read')
  await click('재시도', drawer)
  await waitFor(
    async () => (await api('/runs/' + paused.run_id)).status === 'succeeded',
    '권한 복구 후 재시도'
  )
  console.log('정체 자동 감지·취소 및 리서치 권한 복구 후 재시도 확인')
  await click('관리·연동')
  const agent = (name) => root.locator('section[aria-label="' + name + '"]')
  async function add(id, name, original) {
    await click(original ? '복제' : '에이전트 추가', original && agent(original))
    await root.getByLabel('에이전트 이름').fill(name)
    await root.getByLabel('아이디').fill(id)
    await click(original ? '복제하기' : '추가하기')
    await button('끄기', agent(name)).waitFor({ timeout: 330000 })
    const found = (await api('/agents')).agents.find((a) => a.id === id)
    assert.equal(found.guard_pending, false)
    assert.ok(found.access.every((a) => a.level === 'none'))
  }
  await add('insights', '고객 분석가')
  await add('research-copy', '시장 분석가', '리서치 에이전트')
  await click('끄기', agent('고객 분석가'))
  await button('켜기', agent('고객 분석가')).waitFor()
  await capture('agents')
  await click('켜기', agent('고객 분석가'))
  await button('끄기', agent('고객 분석가')).waitFor({ timeout: 330000 })
  console.log('에이전트 추가·복제·끄기·켜기 확인')
}

// 고정 응답 모델로 실제 CMO가 브리프를 시작하게 해 프로젝트 연결과 실행 연결을 함께 검사한다.
export async function exerciseDirectChat({ root, api, button, waitFor }) {
  const project = 'chat-' + Date.now()
  await button('새 프로젝트').click()
  await root.getByLabel('프로젝트 이름').fill('직접 대화 이어 쓰기')
  await root.getByLabel('프로젝트 코드').fill(project)
  await button('프로젝트 만들기').click()
  const field = root.getByPlaceholder('CMO 에이전트에게 말하기…')
  const history = root.locator('[aria-label="대화 내용"]')
  const original = 'HAVEN_START brief.create ' + project + ' {"request":"가을 캠페인 브리프"}'
  await field.fill(original)
  await button('보내기').click()
  const approve = button('승인', history)
  await approve.waitFor()
  const links = async () => (await api('/projects/' + project + '/threads')).threads
  const rows = await links()
  const direct = rows.find(t => t.direct && t.agent === 'haven-cmo')
  assert.ok(direct)
  const run = rows.find(t => t.session_id === direct.session_id && t.run_id)
  assert.ok(run)
  await button('홈').click()
  await button('채팅').click()
  await approve.click()
  await waitFor(async () => (await api('/runs/' + run.run_id)).status === 'succeeded', '채팅 카드에서 브리프 승인')
  await field.fill('HAVEN_SAY 이어서 확인했습니다.')
  await button('보내기').click()
  await history.getByText('이어서 확인했습니다.', { exact: true }).waitFor()
  assert.deepEqual((await links()).filter(t => t.direct).map(t => t.session_id), [direct.session_id])
  assert.equal(await history.locator('.hv-request .hv-prose').first().textContent(), original)
  assert.equal(await history.locator('.hv-origin p').textContent(), original)
  const answers = await history.locator('.hv-reply').evaluateAll(rows => rows.map(row => {
    const copy = row.cloneNode(true)
    copy.querySelector('.hv-origin')?.remove()
    return copy.textContent
  }).join(' '))
  assert.match(answers, /이어서 확인했습니다/)
  assert.doesNotMatch(answers, /run_id|haven-cmo|brief\.create|Available tools:|haven_read/)
  console.log('CMO 에이전트 직접 대화에서 실행 시작 → 채팅 재진입 → 카드 승인 → 같은 세션 이어 보내기 확인')
}
