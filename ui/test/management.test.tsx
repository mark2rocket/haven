import { act } from 'react'
import { expect, it } from 'vitest'
import { workspace, connector, agent } from './workspace'

it('연결 시험 후 확인 줄을 거쳐 읽기를 부여하고 즉시 회수한다. 쓰기는 잠긴다', async () => {
  const grant = { agent: 'researcher', connector_id: 'ego_browser', level: 'none' }
  const { el, click, request, button } = await workspace({
    '/access': { grants: [grant], grantable: ['none', 'read'] },
    'PUT /access': (body: object) => Object.assign(grant, body),
    'POST /connectors/ego_browser/test': { ...connector, status: 'connected', hint: '연결 시험 통과' }
  })
  await click('관리·연동')
  await click('연동')
  await click('연결 시험')
  expect(el.textContent).toContain('연결 시험 통과')
  await click('권한')
  expect(button('리서치 에이전트 쓰기').disabled).toBe(true)
  await click('리서치 에이전트 읽기')
  expect(el.textContent).toContain('ego 브라우저 · 리서치 에이전트 · 읽기')
  expect(el.textContent).toMatch(/회수.*즉시.*부여.*새 세션/)
  expect(grant.level).toBe('none')
  await click('권한 변경')
  expect(request).toHaveBeenCalledWith('/access', 'PUT', { ...grant, level: 'read' })
  await click('리서치 에이전트 없음')
  await click('권한 변경')
  expect(grant.level).toBe('none')
})

it('추가 확인 중에는 중복 제출을 막고, 확인 실패 후 켜기와 일반 꺼짐을 구분한다', async () => {
  const agents: (typeof agent)[] = []
  let fail!: (e: Error) => void
  const pending = new Promise((_, reject) => {
    fail = reject
  })
  const { el, click, button, request } = await workspace({
    '/agents': { agents },
    'POST /agents': () => pending,
    'POST /agents/scout/enable': () => Object.assign(agents[0], { disabled: false, guard_pending: false }),
    'POST /agents/scout/disable': () => Object.assign(agents[0], { disabled: true }),
    'POST /agents/scout/clone': () => ({})
  })
  await click('관리·연동')
  await click('에이전트 추가')
  function fill(id: string) {
    el.querySelector<HTMLInputElement>('[name=id]')!.value = id
    el.querySelector<HTMLInputElement>('[name=name]')!.value = '조사 담당'
  }
  fill('scout')
  await click('추가하기')
  expect(request).toHaveBeenCalledWith('/agents', 'POST', { id: 'scout', name: '조사 담당' })
  expect(el.textContent).toContain('300초')
  expect(button('추가하기').disabled).toBe(true)
  agents.push({
    ...agent,
    id: 'scout',
    name: '조사 담당',
    access: [],
    installed: true,
    disabled: true,
    guard_pending: true,
    active_runs: 0
  })
  await act(async () => fail(Error('차단 훅 확인 실패')))
  expect(el.textContent).toContain('차단 훅 확인 실패')
  await click('다시 켜기')
  expect(el.textContent).toContain('켜짐')
  await click('끄기')
  expect(el.textContent).toContain('꺼짐')
  await click('켜기')
  await click('복제')
  fill('clone')
  await click('복제하기')
  expect(request).toHaveBeenCalledWith('/agents/scout/clone', 'POST', { id: 'clone', name: '조사 담당' })
})

it('복제할 때 기본 설명의 옛 이름은 숨기고 편집하지 않은 원문은 보존한다', async () => {
  const description = 'Haven 리서처. 시장을 조사한다.'
  const { el, click, request } = await workspace({
    '/agents': { agents: [{ ...agent, description }] },
    'POST /agents/researcher/clone': {}
  })
  await click('관리·연동')
  await click('복제')
  expect(el.querySelector('textarea')?.value).toBe('시장을 조사한다.')
  el.querySelector<HTMLInputElement>('[name=id]')!.value = 'scout'
  el.querySelector<HTMLInputElement>('[name=name]')!.value = '시장 분석가'
  await click('복제하기')
  expect(request).toHaveBeenCalledWith('/agents/researcher/clone', 'POST', { id: 'scout', name: '시장 분석가', description })
})

it('권한 화면의 반대 방향과 도메인 목록도 저장하며, 미완료 실행이 있으면 끄지 못한다', async () => {
  const { click, button, change, request, el } = await workspace({
    '/agents': { agents: [{ ...agent, active_runs: 1 }] },
    '/agents/researcher/settings': { response_format: {} },
    '/access': {
      grants: [{ agent: 'researcher', connector_id: 'ego_browser', level: 'read' }],
      grantable: ['none', 'read']
    },
    'PUT /access': Error('권한을 바꿀 수 없습니다.'),
    '/connectors/ego_browser/domains': { allow: [], block: [], default_block: ['mail.example'] },
    'PUT /connectors/ego_browser/domains': {}
  })
  await click('관리·연동')
  expect(button('끄기').disabled).toBe(true)
  await click('상세 설정')
  await click('ego 브라우저 없음')
  await click('권한 변경')
  expect(el.textContent).toContain('권한을 바꿀 수 없습니다.')
  expect(button('ego 브라우저 읽기').getAttribute('aria-pressed')).toBe('true')
  await click('연동')
  await click('도메인')
  await change(el.querySelector('[name=allow]')!, 'news.example\nblog.example')
  await click('도메인 저장')
  expect(request).toHaveBeenCalledWith('/connectors/ego_browser/domains', 'PUT', {
    allow: ['news.example', 'blog.example'],
    block: []
  })
})
it('연결과 해제를 요청한 연동의 상태만 바꾸고 준비 중인 매체는 잠근다', async () => {
  const ego = { ...connector, status: 'error', last_error: '응답이 없습니다.' }
  const { el, click, request } = await workspace({
    '/connectors': { connectors: [{ id: 'meta_ads', title: 'Meta 광고', planned: true }, ego] },
    'POST /connectors/ego_browser/connect': () =>
      Object.assign(ego, { status: 'connected', last_error: null }),
    'POST /connectors/ego_browser/disconnect': () => Object.assign(ego, { status: 'disconnected' })
  })
  await click('관리·연동')
  await click('연동')
  expect(el.textContent).toContain('확인 필요 1건')
  expect(el.textContent).toContain('Meta 광고 🔒 준비 중')
  await click('다시 연결')
  await click('연결 해제')
  expect(request).toHaveBeenCalledWith('/connectors/ego_browser/disconnect', 'POST')
  expect(el.textContent).toContain('연결 안 됨')
})
