import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'

const internal = /플래너|프로듀서|담당 없음|\b(?:planner|producer|researcher|performance|content|team_mode|team|solo|cmo)\b/
const team = {
  'brief.create': 'cmo', 'research.run': 'researcher', 'strategy.build': 'cmo',
  'mix.plan': 'performance', 'content.plan': 'content'
}

export async function exerciseTeam({ root, page, slug, api, scratch, button, waitFor, captureBoth }) {
  const dir = scratch + '/team'
  await mkdir(dir)
  const press = (name, where) => button(name, where).press('Enter')
  const capture = async (name, region = root.locator('.hv-content')) => {
    assert.doesNotMatch(await region.innerText(), internal)
    await captureBoth(dir, name, region)
  }
  const runs = async project => (await api('/projects/' + project + '/runs')).runs
  assert.equal((await api('/settings')).team_mode, 'team')
  const previous = await runs(slug)
  for (const [id, agent] of Object.entries(team)) {
    const assigned = previous.filter(r => r.playbook_id === id && r.agent === agent)
    if (id === 'mix.plan') {
      // M3에서 사용자가 배분표를 편집하므로 첫 승인 카드를 기다리던 실행은 대체된다(부록 C.4).
      assert.ok(assigned.some(r => r.status === 'cancelled' && r.reason?.kind === 'card_superseded'), id)
      const plan = (await api('/projects/' + slug + '/artifacts')).artifacts.find(a => a.type === 'media_plan')
      assert.equal(plan.effective_version, 3)
    } else {
      assert.ok(assigned.some(r => r.status === 'succeeded'), id)
    }
  }
  await page.setViewportSize({ width: 1440, height: 2400 })
  await press('작업 보드')
  const board = root.locator('.hv-board')
  for (const name of ['CMO 에이전트', '리서치 에이전트', '퍼포먼스 에이전트', '콘텐츠 에이전트']) {
    await board.locator('.hv-owner').filter({ hasText: name }).first().waitFor()
  }
  await capture('roles', board)
  const project = 'single-' + Date.now()
  await press('새 프로젝트')
  await root.getByLabel('프로젝트 이름').fill('봄 신제품 캠페인')
  await root.getByLabel('프로젝트 코드').fill(project)
  await press('프로젝트 만들기')
  await root.getByRole('heading', { name: '봄 신제품 캠페인' }).waitFor()
  // 앞선 팀 검증에서 연결한 로컬 고정 페이지 공급자만 사용한다.
  await press('관리·연동')
  await press('연동')
  await root.getByLabel('이 프로젝트의 리서치 브라우저').selectOption('ego_browser')
  await press('브라우저 저장')
  await waitFor(async () => (await api('/projects/' + project)).settings.research_browser === 'ego_browser', '브라우저 지정')
  const settings = async () => {
    await press('설정')
    await press('운용 방식')
  }
  const save = async mode => {
    await press('운용 방식 저장')
    await waitFor(async () => (await api('/settings')).team_mode === mode, '운용 방식 저장')
  }
  const reads = async () => (await api('/access')).grants
    .filter(g => g.agent === 'cmo' && g.level === 'read').map(g => g.connector_id)
  await settings()
  const radio = root.getByRole('radio', { name: /^팀/ })
  await radio.waitFor()
  assert.ok(await radio.isChecked())
  await radio.press('ArrowDown')
  await button('웹 읽기 허용').waitFor()
  await capture('settings')
  await save('solo')
  assert.deepEqual(await reads(), [])
  await press('홈')
  const start = async name => {
    await press(name)
    await root.getByText('예정 담당 · CMO 에이전트', { exact: true }).waitFor()
    assert.doesNotMatch(await root.locator('.hv-content').innerText(), internal)
  }
  const approve = async () => {
    const card = root.getByRole('article').filter({ hasText: '승인 대기' })
    await press('승인', card)
    await card.waitFor({ state: 'hidden' })
  }
  await start('브리프 시작')
  await root.getByLabel('목표·기간·예산·제약').fill('봄 신제품 구매 전환을 늘리기')
  await press('실행 시작')
  await approve()
  await start('리서치 시작')
  await root.getByLabel('리서치 제목').fill('봄 시장 조사')
  await root.getByLabel('조사 질문').fill('Acme 의 시장 위치와 구매층을 조사해 줘')
  await press('실행 시작')
  await root.getByRole('alert').filter({ hasText: 'CMO 에이전트에게 웹 읽기 권한' }).waitFor()
  await root.locator('summary').filter({ hasText: '권한 주기' }).press('Enter')
  await button('웹 읽기 허용').waitFor()
  await capture('denied')
  assert.deepEqual(await reads(), [])
  assert.equal((await runs(project)).length, 1)
  await press('웹 읽기 허용')
  await root.getByText(/ego 브라우저 · 읽기 허용됨/).waitFor()
  assert.deepEqual(await reads(), ['ego_browser'])
  await press('실행 시작')
  await root.getByRole('button', { name: /● 봄 시장 조사/ }).waitFor()
  await start('전략 만들기')
  await press('실행 시작')
  await approve()
  await start('미디어 플랜 만들기')
  await press('실행 시작')
  await approve()
  await start('콘텐츠 기획')
  await press('실행 시작')
  await root.getByRole('button', { name: /● 콘텐츠 기획/ }).press('Enter')
  await root.getByRole('table', { name: '앵글 점수표' }).waitFor()
  await root.getByText('담당 · CMO 에이전트', { exact: true }).waitFor()
  await capture('content', root.getByRole('region', { name: '산출물 상세' }))
  // 게이트 없는 결과는 저장 직후 화면에 보이고, 실행은 CMO 검수(6단계)를 거친 뒤 끝난다.
  const all = await waitFor(async () => {
    const listed = await runs(project)
    return listed.every(r => r.status === 'succeeded') && listed
  }, '1인 모드 실행이 모두 끝나지 않았다')
  assert.deepEqual(all.map(r => r.playbook_id).sort(), Object.keys(team).sort())
  assert.ok(all.every(r => r.agent === 'cmo' && r.status === 'succeeded'))
  await settings()
  await root.getByRole('radio', { name: /^1인/ }).press('ArrowUp')
  await save('team')
  assert.deepEqual(await reads(), ['ego_browser'])
  await press('작업 보드')
  await waitFor(async () => (await board.locator('.hv-owner').filter({ hasText: 'CMO 에이전트' }).count()) === 5, '전환 전 담당 유지')
  await capture('board', board)
  console.log('팀 분담과 1인 실행 5건, 리서치 거부·동의·재시도, 팀 전환 후 권한과 기존 담당 유지 확인')
}
