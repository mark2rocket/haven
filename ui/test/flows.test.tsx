import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { Service } from '../src/state'
import { Inbox } from '../src/Inbox'
import type { Approval, Host, Project } from '../src/model'
import contract from '../../plugin/haven_marketing/enums.json'
import folders from './folder-states.json'
import fixture from '../../evals/judge-fixtures.json'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} }) as MediaQueryList
const project = { id: 'fall', slug: 'fall', name: '가을', settings: {}, market: 'KR', currency: 'KRW' } as Project
const item: Approval = {
  tag: 'approval',
  ref: { id: 'ap1' },
  origin: 'user',
  project_id: 'fall',
  status: 'pending',
  artifact_id: 'brief-1',
  version: 1,
  type: 'brief',
  title: '가을 브리프',
  batch_id: null,
  run_id: 'run-1',
  since: '2026-12-01T10:00:00Z'
}
const version = {
  artifact_id: item.artifact_id,
  title: item.title,
  type: item.type,
  version: 1,
  status: 'in_review',
  read_at: null,
  effective: false,
  stale: false,
  stale_reason: [],
  created_at: item.since,
  project_id: 'fall',
  data: fixture['brief.create/draft']
}
const approval = { id: 'ap1', version: 1, artifact: version, status: 'pending', origin: 'user', changes: [] }
const responses: Record<string, unknown> = {
  '/health': { ok: true, version: '0.1.0', hermes: { version: '1.0.2' }, problems: [] },
  '/folders': folders.initial,
  '/projects': { projects: [project] },
  '/enums': contract,
  '/projects/fall/runs': { runs: [] },
  '/projects/fall/artifacts': { artifacts: [] },
  '/inbox?project=fall': { items: [item] },
  '/approvals/ap1': approval,
  '/artifacts/brief-1/versions/1': version,
  'POST /approvals/ap1/approve': { id: 'ap1', status: 'approved', changed: [], events: [], run: null }
}
let db: Record<string, unknown>, container: HTMLElement, root: ReturnType<typeof createRoot>, host: Host
const request = vi.fn(async (path: string, method = 'GET') => {
  const key = (method === 'GET' ? '' : method + ' ') + path
  if (!(key in db)) throw new Error('없는 고정 응답 ' + key)
  if (db[key] instanceof Error) throw db[key]
  return structuredClone(db[key])
})
beforeEach(() => {
  db = { ...responses }
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
  host = { request: request as Host['request'], embedded: true, subscribe: () => () => {} }
})
afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  request.mockClear()
})
async function draw(element: React.ReactNode) {
  await act(async () => root.render(element))
}
function button(label: string) {
  const b = [...container.querySelectorAll('button')].find((b) => b.textContent === label)
  expect(b, label).toBeDefined()
  return b!
}
async function click(label: string) {
  await act(async () => button(label).click())
}
function inbox(items: Approval[]) {
  return (
    <Service.Provider value={{ host, labels: contract.labels, tick: 0, refresh() {} }}>
      <Inbox project={project} items={items} open={() => {}} />
    </Service.Provider>
  )
}
it('브리프 검토 중 R은 필수 코멘트를 열고, 취소 후 A로 승인한다', async () => {
  await draw(<App host={host} />)
  await click('홈')
  const card = container.querySelector('article')!
  await act(async () => card.dispatchEvent(new KeyboardEvent('keydown', { key: 'r', bubbles: true })))
  expect(button('수정 요청 보내기').disabled).toBe(true)
  await click('취소')
  await act(async () => card.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true })))
  expect(request).toHaveBeenCalledWith('/approvals/ap1/approve', 'POST', undefined)
})
it('누르는 순간 근거가 바뀌면 이전·현재 값을 보이고 명시적인 결정을 기다린다', async () => {
  db['POST /approvals/ap1/approve'] = {
    id: 'ap1',
    status: 'drifted',
    changed: ['base#/goal'],
    events: [],
    run: null
  }
  await draw(<App host={host} />)
  await click('홈')
  db['/approvals/ap1'] = {
    ...approval,
    status: 'drifted',
    changes: [
      { key: 'base#/goal', pointer: '/goal', before_version: 1, before: '유입', after_version: 2, after: '재구매' }
    ]
  }
  await click('승인')
  expect(container.textContent).toContain('이전 v1 · 유입')
  expect(container.textContent).toContain('현재 v2 · 재구매')
  expect(request).not.toHaveBeenCalledWith('/approvals/ap1/approve-drifted', 'POST', undefined)
  await click('그대로 승인')
  expect(request).toHaveBeenCalledWith('/approvals/ap1/approve-drifted', 'POST', undefined)
  await click('다시 만들기')
  expect(request).toHaveBeenCalledWith('/runs/run-1/retry-step', 'POST')
})
it('입력 필요 카드는 서버가 허용한 동작과 등록되지 않은 어휘를 제시한다', async () => {
  db['/inbox?project=fall'] = {
    items: [
      {
        tag: 'input_needed',
        ref: { kind: 'run', id: 'r2' },
        origin: 'routine',
        status: 'waiting_human',
        playbook_id: 'tracking.build',
        title: '입력 확인',
        reason: {
          message: '채널을 등록하세요',
          violations: [
            {
              field: '/rows/0/tokens/channel',
              kind: 'vocab',
              value: 'video',
              contract: 'naming_rules',
              vocab: '/codes/channel',
              message: 'naming_rules 계약의 /codes/channel 에 없는 값이다'
            }
          ]
        },
        actions: ['resume']
      }
    ]
  }
  await draw(<App host={host} />)
  await click('홈')
  expect(container.textContent).not.toContain('건너뛰기')
  expect(container.textContent).toContain('1행 · 토큰 · 채널')
  expect(container.textContent).toContain('네이밍 규칙')
  expect(container.textContent).not.toMatch(/naming_rules|\/codes\/|\/rows\//)
  await click('어휘에 추가')
  expect(request).toHaveBeenCalledWith('/contracts/naming_rules/vocab?project=fall', 'POST', {
    table: '/codes/channel',
    code: 'video'
  })
  await click('재개')
  expect(request).toHaveBeenCalledWith('/runs/r2/resume', 'POST')
})
it('완료·안 읽음은 비게이트의 검사 통과 버전만 열고 읽음 처리한다', async () => {
  const done = {
    ...version,
    artifact_id: 'r1',
    type: 'research',
    status: 'checked',
    title: '시장 검토',
    data: { questions: ['시장 검토'], facts: [], inferences: [], open_questions: [] }
  }
  db['/projects/fall/artifacts'] = {
    artifacts: [
      { ...done, archived: false, versions: [done] },
      { ...version, versions: [{ ...version, status: 'approved' }] }
    ]
  }
  db['/inbox?project=fall'] = { items: [item], unread: [done] }
  db['/artifacts/r1/versions/1'] = done
  db['POST /artifacts/r1/versions/1/read'] = { artifact_id: 'r1', version: 1, read_at: '2026-12-01', events: [] }
  await draw(<App host={host} />)
  await click('홈')
  await click('● 시장 검토 · v1')
  expect(request).toHaveBeenCalledWith('/artifacts/r1/versions/1/read', 'POST')
  expect(request).not.toHaveBeenCalledWith('/artifacts/brief-1/versions/1/read', 'POST')
})
it('API 오류 문장과 다시 시도 후 빈 상태를 표시한다', async () => {
  db['/inbox?project=fall'] = new Error('프로젝트를 읽을 수 없습니다')
  await draw(<App host={host} />)
  await click('홈')
  expect(container.querySelector('[role=alert]')?.textContent).toContain('프로젝트를 읽을 수 없습니다')
  db['/inbox?project=fall'] = { items: [] }
  await click('다시 시도')
  expect(container.textContent).toContain('지금 결정할 일이 없습니다.')
})

it('추적 실행은 승인된 브리프와 단계의 토큰·UTM 입력을 보낸다', async () => {
  db['/projects/fall/artifacts'] = {
    artifacts: [{ ...version, versions: [version], effective_version: 1, archived: false }]
  }
  db['/contracts/naming_rules?project=fall'] = { effective: { levels: { ad_set: ['brand', 'channel'] } } }
  db['POST /runs'] = { run_id: 'run2', status: 'queued', project: 'fall', step: null, reason: null }
  await draw(<App host={host} />)
  await click('홈')
  await click('추적 표 만들기')
  for (const [name, value] of Object.entries({
    '0-token-brand': 'haven',
    '0-token-channel': 'naver',
    '0-landing_url': 'https://haven.example/',
    '0-utm_source': 'naver',
    '0-utm_medium': 'cpc'
  })) {
    container.querySelector<HTMLInputElement>('[name="' + name + '"]')!.value = value
  }
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', {
    project: 'fall',
    playbook: 'tracking.build',
    args: {
      brief_id: 'brief-1',
      items: [
        {
          level: 'ad_set',
          tokens: { brand: 'haven', channel: 'naver' },
          landing_url: 'https://haven.example/',
          utm_source: 'naver',
          utm_medium: 'cpc'
        }
      ]
    }
  })
})
it('추적 표 과거 버전·근거 낡음과 그 버전의 CSV 다운로드', async () => {
  const v = {
    ...version,
    artifact_id: 'ut1',
    type: 'utm_table',
    title: '추적 표',
    status: 'approved',
    approved_by: 'user',
    effective: true,
    stale: true,
    stale_reason: ['upstream:brief-1#/goal', 'contract:naming_rules#/codes/channel/naver'],
    read_at: '2026-12-01',
    data: {
      rows: [
        {
          landing_url: 'https://example.org',
          utm_source: 'naver',
          utm_medium: 'cpc',
          final_url: 'https://example.org/?utm_source=naver'
        }
      ]
    }
  }
  db['/projects/fall/artifacts'] = {
    artifacts: [
      { ...v, versions: [v, { ...v, version: 2, status: 'in_review', effective: false }], effective_version: 1 }
    ]
  }
  db['/artifacts/ut1/versions/1'] = v
  db['/artifacts/ut1/versions/2'] = { ...v, version: 2, status: 'in_review', effective: false }
  db['POST /projects/fall/exports'] = { file: 'utm_table-ut1-v1.csv', format: 'csv', version: 1, events: [] }
  db['/projects/fall/exports/utm_table-ut1-v1.csv'] = new ArrayBuffer(3)
  URL.createObjectURL = vi.fn(() => 'blob:test')
  URL.revokeObjectURL = vi.fn()
  const save = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  await draw(<App host={host} />)
  await click('산출물')
  await act(async () => container.querySelector<HTMLButtonElement>('.hv-section button.hv-between')!.click())
  const select = container.querySelector<HTMLSelectElement>('[aria-label="산출물 상세"] select')!
  await act(async () => {
    select.value = '1'
    select.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(container.querySelector('table')?.textContent).toContain('https://example.org/?utm_source=naver')
  expect(container.textContent).toContain('유효 버전')
  expect(container.textContent).toContain(
    '⚠ 근거 낡음 · 상위 산출물 · 목표 / 네이밍 규칙 · 허용 코드 · 채널 · naver'
  )
  expect(container.textContent).not.toContain('샘플(설치가 넣음)') // 사람이 승인한 버전
  await click('CSV 내보내기')
  expect(request).toHaveBeenCalledWith('/projects/fall/exports', 'POST', {
    artifact_id: 'ut1',
    version: 1,
    format: 'csv'
  })
  expect(request).toHaveBeenCalledWith('/projects/fall/exports/utm_table-ut1-v1.csv', 'GET', undefined, true)
  expect(save).toHaveBeenCalledOnce()
  save.mockRestore()
})

it('설치가 샘플에 넣은 승인은 사람의 승인과 다르게 보인다', async () => {
  const seeded = { ...version, status: 'approved', approved_by: 'system', effective: true }
  const mine = { ...seeded, version: 2, approved_by: 'user', effective: false }
  db['/projects/fall/artifacts'] = { artifacts: [{ ...seeded, versions: [seeded, mine], effective_version: 1 }] }
  db['/artifacts/' + version.artifact_id + '/versions/2'] = mine
  db['/artifacts/' + version.artifact_id + '/versions/1'] = seeded
  await draw(<App host={host} />)
  await click('산출물')
  await act(async () => container.querySelector<HTMLButtonElement>('.hv-section button.hv-between')!.click())
  const select = container.querySelector<HTMLSelectElement>('[aria-label="산출물 상세"] select')!
  const options = Array.from(select.options, (o) => o.textContent)
  expect(options[0]).toContain('v1 · 승인 · 샘플(설치가 넣음)')
  expect(options[1]).toContain('v2 · 승인')
  expect(options[1]).not.toContain('샘플')
})

it('이벤트가 오면 즉시 다시 읽고 연결이 끊기면 5초마다 조회한다', async () => {
  vi.useFakeTimers()
  let received: () => void, connection: (ok: boolean) => void
  const dispose = vi.fn()
  host.subscribe = (event, connected) => {
    received = event
    connection = connected
    connected(true)
    return dispose
  }
  try {
    await draw(<App host={host} />)
    await act(async () => vi.advanceTimersByTime(150))
    request.mockClear()
    await act(async () => vi.advanceTimersByTime(5000))
    expect(request).not.toHaveBeenCalled()
    await act(async () => {
      received()
      vi.advanceTimersByTime(150)
    })
    expect(request).toHaveBeenCalledWith('/inbox?project=fall')
    await act(async () => connection(false))
    request.mockClear()
    await act(async () => vi.advanceTimersByTime(5000))
    expect(request).toHaveBeenCalledWith('/inbox?project=fall')
    await draw(<div />)
    expect(dispose).toHaveBeenCalledOnce()
  } finally {
    vi.useRealTimers()
  }
})

it('서버가 제공한 근거 등급과 검사 요약만 승인 카드에 표시한다', async () => {
  db['/approvals/ap1'] = { ...approval, checks: null, evidence_counts: null }
  await draw(inbox([item]))
  expect(container.textContent).not.toContain('검사 통과')
  expect(container.textContent).not.toContain('근거 ·')
  db['/approvals/ap2'] = {
    ...approval,
    id: 'ap2',
    evidence_counts: { L2: 3, L0: 1 },
    checks: {
      passed: 2,
      failed: 1,
      items: [{ rule: 'landing_url', field: '/rows/0/landing_url', message: '주소를 확인하세요' }]
    }
  }
  await draw(inbox([{ ...item, ref: { id: 'ap2' } }]))
  expect(container.textContent).toContain('원문 대조 3건')
  expect(container.textContent).toContain('출처 없음 1건')
  expect(container.textContent).toContain('검사 통과 2건 · 실패 1건')
  expect(container.textContent).toContain('주소를 확인하세요')
  expect(container.textContent).not.toMatch(/landing_url|\/rows\//)
})

it('네이밍 버전 비교는 단계와 필드를 번역하고 입력한 코드는 보존한다', async () => {
  const row = { level: 'campaign', tokens: { brand: 'campaign' }, name: '봄' }
  for (const n of [1, 2]) {
    db['/artifacts/table/versions/' + n] = {
      ...version,
      type: 'naming_table',
      version: n,
      data: { rows: [{ ...row, name: n === 1 ? '봄' : '여름' }] }
    }
  }
  await draw(inbox([{ ...item, artifact_id: 'table', type: 'naming_table', version: 2 }]))
  await click('v1와 비교')
  expect(container.textContent).toContain('표 행')
  expect(container.textContent).toContain('단계 캠페인')
  expect(container.textContent).toContain('브랜드 campaign')
  expect(container.textContent).not.toMatch(/rows|단계 campaign/)
})

it('대시보드 이벤트가 연결된 동안에도 게이트웨이 중단과 복구를 구분한다', async () => {
  vi.useFakeTimers()
  const status = vi.fn().mockResolvedValueOnce(false).mockRejectedValueOnce(new Error()).mockResolvedValue(true)
  host.gatewayRunning = status
  host.subscribe = (_, connected) => {
    connected(true)
    return () => {}
  }
  try {
    await draw(<App host={host} />)
    expect(container.querySelector('[data-events="live"]')).toBeTruthy()
    expect(container.textContent).not.toContain('이벤트 수신 중')
    expect(container.textContent).toContain('에이전트 실행 서비스 중단')
    expect(container.textContent).not.toContain('연결됨')
    expect(container.querySelector('[data-gateway="stopped"]')).toBeTruthy()
    expect(container.querySelector('.hv-status[data-state="ok"]')).toBeNull()
    await act(async () => vi.advanceTimersByTime(5000))
    expect(container.textContent).toContain('에이전트 실행 서비스 상태 확인 불가')
    await act(async () => vi.advanceTimersByTime(5000))
    const running = container.querySelector('[role=status][data-gateway="running"]')
    expect(running).toBeTruthy()
    expect(running?.hasAttribute('hidden')).toBe(false)
    expect(running?.textContent).toBe('')
    expect(container.textContent).not.toMatch(/에이전트 실행 서비스|게이트웨이/)
    await draw(<div />)
    expect(status.mock.calls.at(-1)?.[0].aborted).toBe(true)
  } finally {
    vi.useRealTimers()
  }
})

it('연결 중 실행 목록이 먼저 비고 승인 알림을 놓쳐도 인박스가 갱신된다', async () => {
  vi.useFakeTimers()
  host.subscribe = (_, connected) => {
    connected(true)
    return () => {}
  }
  try {
    db['/inbox?project=fall'] = { items: [] }
    await draw(<App host={host} />)
    await act(async () => vi.advanceTimersByTime(150))
    await click('홈')
    expect(container.textContent).not.toContain(item.title)
    db['/inbox?project=fall'] = responses['/inbox?project=fall']
    await act(async () => vi.advanceTimersByTime(30000))
    expect(container.textContent).toContain(item.title)
  } finally {
    vi.useRealTimers()
  }
})
