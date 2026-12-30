import { act } from 'react'
import { expect, it, vi } from 'vitest'
import pipes from './custom-pipelines.json'
import plan from './plan-review-states.json'
import { agent, workspace } from './workspace'

const cmo = { ...agent, id: 'cmo', name: 'CMO 에이전트', profile: 'haven-cmo' }
const at = '2026-12-01T10:00:00Z'
const direct = { direct: true, version: null, project_id: 'p', agent: cmo.profile, session_id: 'latest', created_at: at, run_id: null, artifact_id: null }
const worker = { ...direct, direct: false, agent: agent.profile, session_id: 'worker', run_id: 'run', created_at: '2026-12-02' }
const path = '/api/sessions/latest/messages?profile=haven-cmo&inline_images=false'
const base = {
  '/agents': { agents: [agent, cmo] },
  '/projects/p/evidence': { evidence: [] },
  '/threads?project=p': { threads: [] }
}
const desktop = { embedded: false }
const version = { version: 1, run_id: 'run', status: 'in_review', created_at: at, read_at: at }
const brief = { artifact_id: 'brief', type: 'brief', title: '출시 준비', versions: [version] }
const approval = {
  ...brief, ...version, ref: { id: 'pending' }, tag: 'approval', project_id: 'p',
  since: at, origin: 'user', status: 'pending'
}
const conversation = {
  ...base,
  '/threads?project=p': { threads: [
    worker,
    { ...direct, direct: false, run_id: 'run', created_at: '2026-12-01T10:00:01Z' },
    direct,
    { ...direct, session_id: 'older', created_at: '2026-11-30' }
  ] },
  [path]: { messages: [
    { role: 'user', content: '출시 목표', timestamp: Date.parse(at) / 1000 - 1 },
    { role: 'assistant', content: '다음 질문', timestamp: Date.parse(at) / 1000 + 1 }
  ] },
  '/projects/p/artifacts': { artifacts: [brief] },
  '/inbox?project=p': { items: [approval] },
  '/approvals/pending': { status: 'pending' },
  '/artifacts/brief/versions/1': { ...brief, ...version, data: { goal: '구매 전환' } }
}

it('앱은 빈 CMO 에이전트 대화로 열리고 세 전환과 내 차례로 기존 화면을 모두 연다', async () => {
  const { el, click, button } = await workspace({ '/agents': pipes.agents, '/pipelines': pipes.starters,
    '/threads?project=p': base['/threads?project=p'] }, desktop)
  const side = el.querySelector('.hv-sidebar')!
  expect(side.textContent).toMatch(/● 내 차례 0작업 보드준비.*기획.*진행중.*검수.*완료.*최근 대화.*＋ 새 대화.*설정 · AI 모델.*채팅프로젝트에이전트파이프라인/)
  expect(button('채팅', side).getAttribute('aria-current')).toBe('page')
  expect(el.querySelector('textarea')?.placeholder).toContain('CMO 에이전트에게 말하기')
  expect.soft([...el.querySelectorAll('.hv-starters .hv-primary')].map(b => b.textContent)).toEqual(['브리프 만들기'])
  expect.soft(el.querySelector('.hv-composer')?.textContent).not.toContain('브리프 시작')
  await click('브리프 만들기')
  expect(el.textContent).toContain('브리프 제목')
  await click('에이전트', side)
  expect(el.querySelector('h1')?.textContent).toBe('팀 전체')
  await click('관리', side)
  expect(el.querySelector('h1')?.textContent).toBe('관리·연동')
  await click('설정 · AI 모델', side)
  expect(el.querySelector('[aria-label="설정 항목"]')).toBeTruthy()
  await click('프로젝트', side)
  for (const tab of ['홈', '작업 보드', '산출물']) {
    await click(tab, el.querySelector('main nav')!)
    expect(button(tab, el.querySelector('main nav')!).getAttribute('aria-current')).toBe('page')
  }
  await click('● 내 차례 0', side)
  expect(el.textContent).toContain('완료·안 읽음')
  await click('채팅', side)
  expect(el.querySelector('textarea')?.placeholder).toContain('CMO 에이전트에게 말하기')
})

it('Hermes 상단은 채팅이 첫 탭이자 기본 탭이다', async () => {
  const { el } = await workspace(base)
  const tabs = el.querySelector('.hv-tabs')!
  expect([...tabs.querySelectorAll('button')].map(b => b.textContent)).toEqual(['채팅','홈','작업 보드','산출물','에이전트','파이프라인','관리·연동','설정'])
  expect(tabs.firstElementChild?.getAttribute('aria-current')).toBe('page')
  expect(el.querySelector('.hv-sidebar')).toBeNull()
})

it('최근 연결 순서로 세션을 한 번씩 보이고 최신 직접 CMO 에이전트 대화로 시작한다', async () => {
  const chat = vi.fn(async () => 'new')
  const { el, request, click, change } = await workspace({
    ...conversation,
    '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': { messages: [] }
  }, { ...desktop, chat })
  const recent = el.querySelectorAll<HTMLButtonElement>('[aria-label="최근 대화"] button')
  expect(el.querySelector('.hv-composer')?.textContent).toContain('브리프 시작')
  expect(el.querySelector('.hv-starters')).toBeNull()
  expect(recent).toHaveLength(3)
  expect(recent[0].textContent).toContain('리서치 에이전트')
  expect(recent[1].getAttribute('aria-current')).toBe('page')
  expect(el.textContent).toContain('출시 목표')
  expect(request.mock.calls.flat().join()).not.toMatch(/sessions\/(worker|older)/)
  await act(async () => recent[0].click())
  expect(el.textContent).toContain('위임 대화 · 읽기 전용')
  expect(el.querySelector('textarea')).toBeNull()
  await click('＋ 새 대화')
  await change(el.querySelector('textarea')!, '새 질문')
  await click('보내기')
  expect(chat).toHaveBeenCalledWith({ project: 'p', profile: cmo.profile, session: undefined, text: '새 질문' })
})

it.each(['승인', '수정 요청'])('시각에 맞춘 대화 안 카드에서 기존 %s 경로를 쓴다', async action => {
  const { el, click, change, request } = await workspace(conversation, desktop)
  const history = el.querySelector('[aria-label="대화 내용"]')!
  expect(history.textContent).toMatch(/출시 목표.*승인 대기.*출시 준비 · v1.*구매 전환.*다음 질문/)
  expect(history.querySelectorAll('article')).toHaveLength(1)
  await click(action, history)
  if (action === '승인') expect(request).toHaveBeenCalledWith('/approvals/pending/approve', 'POST', undefined)
  else {
    await change(history.querySelector('textarea')!, '  기간 수정 ')
    await click('수정 요청 보내기', history)
    expect(request).toHaveBeenCalledWith('/approvals/pending/request-changes', 'POST', { comment: '기간 수정' })
  }
})

it('승인된 미디어 플랜은 채팅에서도 승인 카드와 같은 금액과 예상 전환을 보인다', async () => {
  const { el } = await workspace({
    ...conversation,
    '/inbox?project=p': plan.approved_inbox,
    '/projects/p/artifacts': { artifacts: [plan.approved] },
    '/artifacts/plan/versions/1': plan.approved_detail
  }, desktop)
  const history = el.querySelector('[aria-label="대화 내용"]')!
  expect(history.textContent).toContain(plan.approved.title)
  expect(history.textContent).toContain('총예산 30,000,000원 · 예상 전환 약 1,763건 · 통합 CPA 17,021원')
  expect(history.querySelector('article')).toBeNull()
})

it('시각 없는 산출물은 마지막 메시지 뒤에 열고 닫으면 초점을 돌려준다', async () => {
  const { el, button, click } = await workspace({
    ...conversation,
    '/inbox?project=p': { items: [] },
    '/projects/p/artifacts': { artifacts: [{ ...brief, versions: [{ ...version, status: 'approved', created_at: null }] }] },
    '/projects/p/runs': { runs: [{ id: 'run', agent: 'researcher', playbook_id: 'research.run', status: 'running' }] }
  }, desktop)
  const history = el.querySelector('[aria-label="대화 내용"]')!
  expect(history.textContent).toMatch(/다음 질문.*출시 준비 · v1/)
  expect(history.textContent).toContain('리서치 에이전트에게 리서치 위임 · 진행 중')
  expect(el.textContent).not.toMatch(/haven-cmo|research.run|latest|Invalid Date/)
  const opener = button('옆에서 열기', history)
  opener.focus()
  await click('옆에서 열기', history)
  expect(document.activeElement?.textContent).toBe('산출물 상세')
  await click('닫기', el.querySelector('.hv-panel')!)
  expect(document.activeElement).toBe(opener)
  await click('옆에서 열기', history)
  await click('넓게 보기')
  expect(el.querySelector('main [aria-label="산출물 상세"]')).toBeTruthy()
})

it('빈 대화의 예시는 초안만 채우고 브리프 만들기는 기존 폼을 연다', async () => {
  const chat = vi.fn()
  const { el, click } = await workspace(base, { ...desktop, chat })
  await click('목표 정리하기')
  expect(el.querySelector('textarea')?.value).toContain('목표')
  expect(document.activeElement).toBe(el.querySelector('textarea'))
  expect(chat).not.toHaveBeenCalled()
  expect(el.textContent).not.toContain('경쟁사 조사')
  await click('브리프 만들기')
  expect(el.textContent).toContain('브리프 제목')
})

it('최근 대화는 산출물을 우선하고 첫 요청을 제목으로 쓰며 자동 지시문은 숨긴다', async () => {
  const { el, request } = await workspace({
    ...conversation,
    '/threads?project=p': { threads: [worker, direct, { ...direct, session_id: 'older', created_at: '2026-11-30' }] },
    [path]: { messages: [
      { role: 'assistant', content: '도움말' },
      { role: 'user', content: '지난달 캠페인의 성과 요약을 부탁해' },
      { role: 'user', content: '반복 질문' }
    ] }
  }, desktop)
  const recent = el.querySelectorAll('[aria-label="최근 대화"] button')
  expect(recent[0].textContent).toMatch(/출시 준비.*리서치 에이전트/)
  expect(recent[1].textContent).toMatch(/지난달 캠페인의 성과 요약을 부탁해.*CMO 에이전트/)
  expect(recent[1].textContent).not.toMatch(/도움말|반복 질문/)
  expect(request.mock.calls.filter(([url]) => url === path)).toHaveLength(1)
  expect(request.mock.calls.flat().join()).not.toContain('/sessions/worker')
})

it('긴 대화는 최근 기록을 제목으로 오인하지 않고 첫 페이지의 사용자 요청을 읽는다', async () => {
  const first = path + '&order=oldest&limit=8'
  vi.stubGlobal('IntersectionObserver', class {
    constructor(private notify: (entries: object[]) => void) {}
    observe(target: Element) {
      queueMicrotask(() => this.notify([{ target, isIntersecting: true }]))
    }
    disconnect() {}
  })
  try {
    const { el, request } = await workspace({
      ...base,
      '/threads?project=p': { threads: [direct] },
      [path]: { pagination: { has_more: true }, messages: [{ role: 'user', content: '다음 질문' }] },
      [first]: { messages: [{ role: 'user', content: '예산 정리해 줘' }] }
    }, desktop)
    const recent = el.querySelector('.hv-recent')!
    expect(recent.textContent).toContain('예산 정리해 줘')
    expect(recent.textContent).not.toContain('다음 질문')
    expect(request.mock.calls.filter(([url]) => url === first)).toHaveLength(1)
  } finally {
    vi.unstubAllGlobals()
  }
})

it('대화 중 새 연결 이벤트가 와도 작성 중인 입력과 수신 세션을 유지한다', async () => {
  let notify!: () => void
  const chat = vi.fn(async () => 'latest')
  const { el, db, change, click } = await workspace(conversation, {
    ...desktop, chat, subscribe(listener) { notify = listener; return () => {} }
  })
  await change(el.querySelector('textarea')!, '기간 바꿔 줘')
  db['/threads?project=p'] = { threads: [{ ...direct, session_id: 'next', created_at: '2026-12-04' }, direct] }
  await act(async () => {
    notify()
    await new Promise(resolve => setTimeout(resolve, 200))
  })
  expect(el.querySelector('textarea')?.value).toBe('기간 바꿔 줘')
  await click('보내기')
  expect(chat).toHaveBeenCalledWith({ project: 'p', session: 'latest', profile: cmo.profile, text: '기간 바꿔 줘' })
})

it('위임만 있는 프로젝트에서는 빈 CMO 에이전트 입력을 열고 실제 연결 없는 승인이나 진행을 끼워 넣지 않는다', async () => {
  const { el, click } = await workspace({
    ...conversation,
    '/threads?project=p': { threads: [worker] },
    '/projects/p/runs': { runs: [{ id: 'unlinked', agent: 'researcher', playbook_id: 'research.run', status: 'running' }] }
  }, desktop)
  expect(el.querySelector('textarea')?.placeholder).toContain('CMO 에이전트에게')
  expect(el.querySelector('article')).toBeNull()
  expect(el.textContent).not.toContain('위임 · 진행 중')
  await click('핵심 고객 찾기')
  expect(el.querySelector('textarea')?.value).toContain('핵심 고객')
})

it.each([false, true])('직접 등록한 대화는 두 실행의 카드를 보존하고 조회만 한 세션은 읽기 전용이다 (embedded=%s)', async embedded => {
  const chat = vi.fn(async () => 'latest')
  const read = { ...direct, session_id: 'read', created_at: '2026-12-05', direct: false }
  const second = { ...version, run_id: 'another', status: 'approved' }
  const campaign = { ...brief, artifact_id: 'campaign', title: '봄 기획', versions: [second] }
  const { el, click, change } = await workspace({
    ...conversation,
    '/threads?project=p': { threads: [
      read,
      { ...read, session_id: 'latest', agent: agent.profile, created_at: '2026-12-04' },
      { ...read, session_id: 'latest', run_id: 'another', created_at: '2026-12-03' },
      ...conversation['/threads?project=p'].threads
    ] },
    '/api/sessions/read/messages?profile=haven-cmo&inline_images=false': { messages: [] },
    '/api/sessions/latest/messages?profile=haven-researcher&inline_images=false': { messages: [] },
    '/projects/p/artifacts': { artifacts: [brief, campaign] },
    '/artifacts/campaign/versions/1': { ...campaign, ...second, data: { goal: '구매 전환' } }
  }, { embedded, chat })
  const history = () => el.querySelector('[aria-label="대화 내용"]')?.textContent
  expect(history()).toContain('출시 준비 · v1')
  expect(history()).toContain('봄 기획 · v1')
  const threads = el.querySelectorAll<HTMLButtonElement>('.hv-find button[aria-pressed]')
  for (const item of [threads[0], threads[1]]) {
    await act(async () => item.click())
    expect(el.textContent).toContain('읽기 전용')
    expect(el.querySelector('textarea')).toBeNull()
  }
  await click('채팅', el.querySelector(embedded ? '.hv-tabs' : '.hv-switch')!)
  expect(history()).toContain('출시 준비 · v1')
  await change(el.querySelector('textarea')!, '이어서 알려 줘')
  await click('보내기')
  expect(chat).toHaveBeenCalledWith({ project: 'p', profile: cmo.profile, session: 'latest', text: '이어서 알려 줘' })
})

it('에이전트 화면에서 채팅으로 돌아와도 최근 대화 선택 표시는 한 번도 이전 대화에 남지 않는다', async () => {
  const { el, click } = await workspace({
    ...conversation,
    '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': { messages: [] }
  }, desktop)
  const side = el.querySelector('.hv-sidebar')!
  await act(async () => el.querySelector<HTMLButtonElement>('[aria-label="최근 대화"] button')!.click())
  expect(el.textContent).toContain('위임 대화 · 읽기 전용')
  await click('에이전트', side)
  // 잠깐 붙었다 사라진 표시는 최종 DOM에 없으므로 이전 값이 'page'였던 변경을 모두 모은다.
  const seen: Element[] = []
  const collect = (records: MutationRecord[]) =>
    records.forEach(r => r.oldValue === 'page' && seen.push(r.target as Element))
  const observer = new MutationObserver(collect)
  observer.observe(side, { subtree: true, attributeFilter: ['aria-current'], attributeOldValue: true })
  await click('채팅', side)
  collect(observer.takeRecords())
  observer.disconnect()
  const selected = side.querySelector('.hv-recent [aria-current="page"]')
  expect(selected?.textContent).toContain('CMO 에이전트')
  expect(el.querySelector('textarea')?.placeholder).toContain('CMO 에이전트에게 말하기')
  expect(seen.filter(e => e.closest('.hv-recent') && e !== selected)).toEqual([])
})
