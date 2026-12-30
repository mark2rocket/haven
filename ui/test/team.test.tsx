import { act } from 'react'
import { expect, it } from 'vitest'
import statusStates from './status-states.json'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'
import catalog from '../../plugin/haven_marketing/playbooks/catalog.json'
import { workspace } from './workspace'
import pipelines from './pipelines.json'
import { card } from './workspace'
import states from './board-states.json'

async function choose(el: Element, name: string) {
  const radio = [...el.querySelectorAll<HTMLInputElement>('input[type=radio]')]
    .find(input => input.labels?.[0].textContent?.startsWith(name))!
  await act(async () => radio.click())
}

it('첫 준비는 팀이 기본이고 저장 실패 뒤에도 샘플 화면을 열지 않는다', async () => {
  const { el, click, db, request } = await workspace({
    '/settings': { team_mode: 'team' },
    'PUT /settings': Error('설정을 저장할 수 없습니다.')
  }, { embedded: false, teamPending: async () => true })
  expect(el.querySelector(':checked')?.closest('label')?.textContent).toMatch(/^팀 · 에이전트 4개/)
  expect(el.querySelector('header')).toBeNull()
  await click('계속')
  expect(el.querySelector('[role=alert]')?.textContent).toContain('저장할 수 없습니다')
  expect(el.querySelector('header')).toBeNull()
  db['PUT /settings'] = { team_mode: 'team' }
  await click('계속')
  expect(request).toHaveBeenCalledWith('/settings', 'PUT', { team_mode: 'team' })
  expect(el.querySelector('header')).toBeTruthy()
})

it('대시보드 설정에서 1인을 저장할 때 답변 형식과 권한은 건드리지 않는다', async () => {
  const { el, click, request } = await workspace({
    '/settings': { team_mode: 'team' }, 'PUT /settings': { team_mode: 'solo' }
  })
  await click('설정')
  await click('운용 방식')
  await choose(el, '1인')
  await click('운용 방식 저장')
  expect(request.mock.calls.filter(([, method]) => method === 'PUT')).toEqual([
    ['/settings', 'PUT', { team_mode: 'solo' }]
  ])
  expect(el.textContent).not.toMatch(/\b(team|solo)\b|team_mode/)
})

function accessData(connected: boolean) {
  const access = ['ego_browser', 'builtin_chromium'].map(connector_id => ({ connector_id, level: 'none' }))
  const settings = { team_mode: 'team' }
  return {
    '/projects': { projects: [{ id: 'p', name: '가을', settings: { research_browser: 'ego_browser' } }] },
    '/settings': settings,
    'PUT /settings': (body: object) => Object.assign(settings, body),
    '/agents': { agents: [{ id: 'cmo', name: 'CMO 에이전트', access }] },
    '/connectors': { connectors: [
      { id: 'ego_browser', title: 'ego 브라우저', login_session: true, status: connected ? 'connected' : 'error', readers: [] },
      { id: 'builtin_chromium', title: '내장 브라우저', login_session: false, readers: [] }
    ] },
    'PUT /access': (body: { connector_id: string }) => Object.assign(access.find(g => g.connector_id === body.connector_id)!, body)
  }
}

it.each([true, false])('선택한 브라우저 연결 상태(%s)에 맞춰 동의한 연동 하나만 허용한다', async connected => {
  const { el, click, request } = await workspace(accessData(connected))
  await click('설정')
  await click('운용 방식')
  await choose(el, '1인')
  expect(el.textContent?.includes('로그인 세션')).toBe(connected)
  expect(el.textContent).toContain('허용하지 않아도')
  expect(request.mock.calls.some(([path]) => path === '/access')).toBe(false)
  await click('웹 읽기 허용')
  expect(el.textContent).toContain('읽기 허용됨')
  expect(el.textContent).not.toContain('웹 읽기 허용')
  await click('운용 방식 저장')
  await choose(el, '팀')
  expect(el.textContent).toContain('권한은 유지됩니다. 관리·연동 → 연동 → 권한')
  await click('운용 방식 저장')
  expect(request.mock.calls.filter(([path]) => path === '/access')).toEqual([
    ['/access', 'PUT', { agent: 'cmo', connector_id: connected ? 'ego_browser' : 'builtin_chromium', level: 'read' }]
  ])
  await click('연동 센터 열기')
  expect(el.textContent).toContain('연동 센터 · 확인 필요')
})

it('첫 준비에서 허용에 실패해도 1인으로 저장한다', async () => {
  const { el, click, request } = await workspace({
    ...accessData(true), 'PUT /access': Error('권한 변경을 거부했습니다.')
  }, { embedded: false, teamPending: async () => true })
  await choose(el, '1인 · CMO 에이전트')
  expect(el.textContent).toContain('내장 브라우저')
  expect(el.textContent).toContain('권한은 유지됩니다. 에이전트 → 관리 → 연동 → 권한')
  await click('웹 읽기 허용')
  expect(el.textContent).toContain('권한 변경을 거부했습니다.')
  await click('계속')
  expect(request).toHaveBeenCalledWith('/settings', 'PUT', { team_mode: 'solo' })
  expect(el.querySelector('header')).toBeTruthy()
})

it('리서치 시작 거부 사유를 표시하고 같은 폼에서 허용 후 재시도한다', async () => {
  const { el, click, change, db, request } = await workspace({
    ...accessData(true),
    '/projects/p/artifacts': { artifacts: [{ artifact_id: 'b', type: 'brief', effective_version: 1, versions: [] }] },
    'POST /runs': Error('1인 모드에서는 CMO 에이전트에게 웹 읽기 권한이 필요하다. cmo 에게는 ego 브라우저 읽기 권한이 없다.')
  })
  await click('홈')
  await click('리서치 시작')
  await change(el.querySelector('textarea[name=request]')!, '시장 조사')
  await click('실행 시작')
  expect(el.textContent).toContain('CMO 에이전트에게는 ego 브라우저 읽기 권한이 없다.')
  expect(el.textContent).not.toContain('cmo')
  await act(async () => el.querySelector('summary')!.click())
  expect(request.mock.calls.some(([path]) => path === '/access')).toBe(false)
  await click('웹 읽기 허용')
  db['POST /runs'] = {}
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', expect.objectContaining({
    args: expect.objectContaining({ request: '시장 조사' })
  }))
  expect(el.querySelector('textarea[name=request]')).toBeNull()
})

it.each(['team', 'solo'])('%s의 새 실행 담당과 이미 시작한 일의 담당을 구분한다', async team_mode => {
  const roster = [
    { id: 'cmo', name: 'CMO 에이전트' }, { id: 'researcher', name: '리서치 에이전트' },
    { id: 'performance', name: '퍼포먼스 에이전트' }, { id: 'content', name: '콘텐츠 에이전트' }
  ]
  const artifacts: object[] = []
  const version = { status: 'approved', version: 1, created_at: '2026-12-01' }
  const books = [
    ['브리프 시작', 'brief.create', 'CMO 에이전트'], ['리서치 시작', 'research.run', '리서치 에이전트'],
    ['전략 만들기', 'strategy.build', 'CMO 에이전트'], ['미디어 플랜 만들기', 'mix.plan', '퍼포먼스 에이전트'],
    ['콘텐츠 기획', 'content.plan', '콘텐츠 에이전트']
  ]
  const { el, click, request, change } = await workspace({
    '/settings': { team_mode }, '/agents': { agents: roster },
    '/playbooks': catalog, '/content/catalog': catalog.fixed,
    '/contracts/channel_vocab?project=p': { effective: vocab },
    '/projects/p/imports': { imports: [] },
    '/projects/p/artifacts': { artifacts },
    'POST /runs': ({ playbook }: { playbook: string }) => {
      // 다음 폼이 볼 승인 결과를 고정한다. 실제 승인 절차는 대시보드에서 검사한다.
      if (playbook === 'brief.create' || playbook === 'strategy.build') {
        const type = playbook.split('.')[0]
        artifacts.push({ artifact_id: type, type, title: '봄 캠페인', versions: [version], effective_version: 1 })
      }
      return { status: 'queued', run_id: 'r' }
    },
    // 플러그인이 실제로 낸 작업 보드 응답에서 CMO 에이전트의 카드 하나(plugin/tests/test_board_lanes.py).
    '/projects/p/board': { cards: states.board.cards.filter((card) => card.run_id === 'r-cancelled') }
  })
  await click('홈')
  for (const [button, playbook, name] of books) {
    await click(button)
    expect(el.textContent).toContain('예정 담당 · ' + (team_mode === 'solo' ? 'CMO 에이전트' : name))
    const field = el.querySelector<HTMLTextAreaElement>('textarea[name=request]')
    if (field) await change(field, '봄 캠페인')
    await click('실행 시작')
    expect(request).toHaveBeenCalledWith('/runs', 'POST', { project: 'p', playbook, args: expect.any(Object) })
  }
  await click('작업 보드')
  expect(el.querySelector('.hv-board button')?.textContent).toContain('CMO 에이전트')
})

it('관리·권한표·스킬·대화 세 축에서 로스터 이름만 표시한다', async () => {
  const agents = [
    ['cmo', 'CMO 에이전트'], ['researcher', '리서치 에이전트'], ['performance', '퍼포먼스 에이전트'], ['content', '콘텐츠 에이전트']
  ].map(([id, name]) => ({ id, name, profile: 'haven-' + id, installed: true, access: [], builtin: true,
    description: id === 'researcher' ? 'Haven 리서처. 시장 조사' : '' }))
  const thread = { project_id: 'p', session_id: 's', run_id: 'r', agent: 'haven-performance', created_at: '2026-12-01' }
  const links = { threads: [thread] }
  const { click, el, change } = await workspace({
    '/agents': { agents },
    '/access': { grants: [], grantable: ['read', 'none'] },
    '/projects/p/artifacts': { artifacts: [{
      artifact_id: 'a', type: 'media_plan', title: '봄 예산', versions: [{ version: 1, run_id: 'r' }]
    }] },
    '/threads?project=p': links,
    '/threads?agent=haven-performance&project=p': links,
    '/threads?artifact_id=a': { threads: [] },
    '/api/sessions/s/messages?profile=haven-performance&inline_images=false': { messages: [] },
    '/pipelines?project=p&include_archived=true': pipelines.list, '/settings': { team_mode: 'team' }
  })
  const check = () => expect(el.textContent).not.toMatch(/플래너|프로듀서|\b(?:planner|producer|researcher|content|performance|team_mode|team|solo|cmo)\b/)
  await click('관리·연동')
  for (const a of agents) expect(el.textContent).toContain(a.name)
  expect(el.textContent).toContain('에이전트 4개')
  expect(el.textContent).not.toMatch(/리서처|팀원|에이전트 에이전트/)
  check()
  await click('연동')
  await click('권한')
  for (const a of agents) expect(el.querySelector('table')?.textContent).toContain(a.name)
  check()
  await click('파이프라인')
  for (const pipe of pipelines.list.pipelines.filter(p => p.playbooks.length)) {
    await act(async () => card(el, pipe.name).click())
    check()
  }
  await click('채팅')
  const chat = el.querySelector('.hv-chat')!
  for (const axis of ['프로젝트별', '에이전트별', '산출물별']) {
    await click(axis, chat)
    if (axis === '에이전트별') await change(chat.querySelector('select')!, 'haven-performance')
    expect(chat.querySelector('h2')?.textContent).toContain('퍼포먼스 에이전트')
    check()
  }
})

it('운용 방식을 불러오지 못하면 임의의 값을 저장하지 않고 재시도한다', async () => {
  const { el, db, click } = await workspace({
    '/settings': Error('설정을 불러오지 못했습니다.')
  }, { embedded: false, teamPending: async () => true })
  expect(el.textContent).toContain('설정을 불러오지 못했습니다.')
  expect(el.textContent).not.toContain('계속')
  db['/settings'] = { team_mode: 'solo' }
  await click('다시 시도')
  expect(el.querySelector(':checked')?.closest('label')?.textContent).toMatch(/^1인 · CMO 에이전트/)
  expect(el.textContent).toContain('CMO 에이전트의 웹 읽기 권한을 확인할 수 없습니다.')
})

it.each([true, false])('완료에서 실제 계정과 샘플을 요약하고 선택한 자동 시작만 저장한다 (%s)', async ready => {
  const starts: boolean[] = []
  const { el, click, request } = await workspace(accessData(false), {
    embedded: false, teamPending: async () => true,
    setupSummary: async () => ({ account: ready ? 'ChatGPT' : null, sample: ready, autostart: false }),
    begin: async on => {
      starts.push(on)
      if (starts.length === 1) throw Error()
    }
  })
  expect(el.textContent).toContain('3 / 4 운용 방식')
  await click('계속')
  expect(el.textContent).toContain('4 / 4 완료')
  expect(el.textContent).toContain(ready ? 'ChatGPT · 연결됨' : '연결 안 됨 · 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 연결')
  expect(el.textContent).toContain(ready ? '준비됨' : '준비되지 않음')
  expect(el.textContent).toContain('승인 없이 밖으로 나가는 일없음')
  expect(request.mock.calls.some(([path]) => path === '/access')).toBe(false)
  const check = el.querySelector<HTMLInputElement>('input[type=checkbox]')!
  expect(check.checked).toBe(false)
  await act(async () => check.click())
  expect(starts).toEqual([])
  await click('Haven 시작')
  expect(el.querySelector('[role=alert]')?.textContent).toContain('저장하지 못했습니다')
  await click('Haven 시작')
  expect(starts).toEqual([true, true])
  expect(el.querySelector('header')).toBeTruthy()
})

it('로그인 확인이 안 돼도 완료에서 채팅으로 들어가고 재확인하면 경고가 사라진다', async () => {
  let notify!: (unknown: boolean) => void
  const { el, click } = await workspace(accessData(false), {
    embedded: false, teamPending: async () => true,
    setupSummary: async () => ({ account: 'ChatGPT', unconfirmed: true, sample: false, autostart: null }),
    subscribe: (_, __, account) => {
      notify = account!
      notify(true)
      return () => {}
    }
  })
  await click('계속')
  expect(el.textContent).toContain('ChatGPT · 로그인 확인 불가')
  expect(el.textContent).not.toContain('연결됨')
  await click('Haven 시작')
  const status = el.querySelector('.hv-status')!
  expect(getComputedStyle(status).display).not.toBe('none')
  expect(status.textContent).toContain('로그인 확인 불가')
  expect(status.textContent).toContain('화면 맨 위 메뉴 막대의 ‘AI 계정’')
  expect(status.textContent).not.toContain('연결됨')
  expect(status.getAttribute('data-state')).toBe('error')
  await act(async () => notify(false))
  expect(status.getAttribute('data-state')).toBe('ok')
  expect(status.textContent).toBe('')
  expect(status.matches('[role=status]:not([hidden])')).toBe(true)
  expect(el.querySelector('.hv-status')).toBe(status)
  expect(el.textContent).not.toMatch(/이벤트 수신 중|주기적 새로고침|연동 오류 0건|Hermes 1.0.2/)
})

it.each(['Managed', 'Attached'])('앱 연결 방식 %s는 기존 Hermes에 붙었을 때만 한국어로 알린다', async mode => {
  const { el } = await workspace({ '/health': statusStates.healthy }, {
    embedded: false, mode, subscribe: (_, __, account) => { account?.(false); return () => {} }
  })
  const header = el.querySelector('header')!
  expect(header.textContent).not.toMatch(/Managed|Attached/)
  expect(header.textContent?.includes('기존 Hermes에 연결')).toBe(mode === 'Attached')
})

it('정상 버전은 숨기고 연결 문제와 연동 오류는 그대로 알린다', async () => {
  const { el, click } = await workspace({
    '/health': statusStates.problem, '/connectors': statusStates.connectors
  }, { embedded: false })
  expect(el.querySelector('.hv-status[data-state="error"]')?.textContent).toBe(statusStates.problem.problems.join(' · '))
  expect(el.textContent).toContain('연동 오류 1건')
  await click('설정 · AI 모델')
  expect(el.querySelector('[aria-label="설정 항목"]')?.textContent).toContain('채널·추적 규칙')
  const ready = await workspace({ '/health': statusStates.healthy }, { embedded: false })
  expect(ready.el.querySelector('.hv-status[data-state="ok"]')?.textContent).toBe('')
})
