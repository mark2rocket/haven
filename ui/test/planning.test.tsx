import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { workspace } from './workspace'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'
import fixture from '../../evals/judge-fixtures.json'

const version = { version: 1, status: 'approved', effective: true, stale: false, read_at: '2026-11-01' }
const item = (type: string) => ({ artifact_id: type, type, title: type + ' 예시', versions: [version], effective_version: 1 })
const plan = item('media_plan')
const strategy = item('strategy')
const lift = item('incrementality')
const allocation = { rows: [{ channel: 'meta', share: 1, budget: 100 }], allocated: 100, unallocated: 0, share_total: 1, warnings: [] }
const forecast = { rows: [{ channel: 'meta', conversions: 10, cpa: 10 }], total: { conversions: 10, cpa: 10 }, warnings: [] }
const data = {
  currency: 'KRW', total_budget: 100, period: null,
  channels: [{
    channel: 'meta', share: 1, min_share: null, max_share: null, assumptions: {
      cpm: { value: 100, source: 'imported', evidence_id: 'csv' },
      ctr: { value: 0.1, source: 'benchmark' }, cvr: { value: 0.1, source: 'llm_guess' }, aov: null,
      incrementality: { value: 0.166667, source: 'measured', evidence_id: 'calc' }
    }
  }],
  allocation, forecast,
  calculators: { allocation: { id: 'mix.allocate', version: '1.0.0' }, forecast: { id: 'mix.forecast', version: '1.0.0' } },
  rationale: { summary: '배분 근거', channels: [] }
}
const local = {
  source_type: 'local_file', via: null, text: null, intact: true, level: 'L2', project_id: 'p',
  meta: { import: { file_name: '<script>파일', rows: 10, currency: 'KRW' } }
}
const record = {
  calculator_id: 'lift.two_group', calculator_version: '1.0.0', channel: 'meta',
  input_evidence_id: 'csv', params: { observed_days: 3 }, output: {
    incrementality_factor: 0.166667,
    warnings: [{ kind: 'small_sample', field: '/conversions', message: '표본 부족' }]
  }
}
const calc = { source_type: 'calc', meta: {}, project_id: 'p', via: null, text: null, intact: true, level: 'L2', calc: record }
const revise = 'POST /artifacts/media_plan/revisions'
const refreshed = { rows: [{ channel: 'meta', conversions: 12.35, cpa: 8.1 }], total: { conversions: 12.35, cpa: 8.1 }, warnings: [] }
const base = {
  '/contracts/channel_vocab?project=p': { effective: vocab },
  '/projects/p/evidence': { evidence: [] },
  '/projects/p/artifacts': { artifacts: [strategy, plan, lift] },
  '/projects/p/trust': { unmeasured: { count: 3, llm_guess: 2, not_measured: 1, plans: 1 } },
  '/projects/p/imports': { imports: [] },
  '/artifacts/media_plan/versions/1': { ...plan, ...version, project_id: 'p', data },
  '/evidence/csv': local,
  '/evidence/calc': calc,
  'POST /calc/mix.allocate': { calculator: 'mix.allocate', output: allocation },
  'POST /calc/mix.forecast': { calculator: 'mix.forecast', output: refreshed },
  [revise]: { artifact_id: 'media_plan', version: 2, status: 'drifted', approval_id: 'card', warnings: [], events: [] }
}
async function view(extra = {}, type = 'media_plan') {
  const w = await workspace({ ...base, ...extra })
  await w.click('산출물')
  await act(async () => [...w.el.querySelectorAll('button')].find(b => b.textContent?.startsWith(type + ' 예시'))!.click())
  const input = (name: string) => w.el.querySelector<HTMLInputElement>('input[aria-label="' + name + '"]')!
  return { ...w, input }
}
const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 220)) })

it('출처와 입력 파일을 보고 가정치를 고치면 계산기만 호출하고 달라진 칸만 저장한다', async () => {
  const { el, click, input, change, request, button } = await view()
  expect(el.textContent).toContain('벤치마크')
  expect(el.textContent).toContain('⚠ 추정')
  await click('Meta CPM 가져옴 근거')
  expect(el.textContent).toContain('가져온 파일 · <script>파일')
  expect(el.querySelector('script')).toBeNull()
  await click('증거 닫기')
  await click('Meta 증분 계수 측정값 근거')
  expect(el.textContent).toContain('관측 기간(일) · 3')
  expect(el.textContent).toContain('입력 파일 · <script>파일')
  expect(el.textContent).not.toContain('외부 페이지')
  expect(el.querySelector('.hv-panel')?.textContent).toContain('표본 부족')
  expect(el.textContent).not.toMatch(/undefined|\[object Object\]/)
  await click('증거 닫기')
  await change(input('Meta CTR'), '0.123456')
  expect(el.textContent).toContain('계산 중')
  expect(button('새 버전 저장').disabled).toBe(true)
  await settle()
  const posts = request.mock.calls.filter(([, m]) => m === 'POST')
  expect(posts.map(([p]) => p)).toEqual(['/calc/mix.allocate', '/calc/mix.forecast'])
  expect(posts[1][2]).toEqual({
    input: {
      currency: 'KRW', channels: [{
        channel: 'meta', budget: 100, assumptions: {
          cpm: { value: 100, source: 'imported' }, ctr: { value: 0.123456, source: 'user_input' }, cvr: { value: 0.1, source: 'llm_guess' },
          aov: null, incrementality: { value: 0.166667, source: 'measured' }
        }
      }]
    }
  })
  await click('예상 전환 12.35건 계산 보기')
  expect(el.textContent).toContain('성과 예측 · v1.0.0')
  await click('증거 닫기')
  await click('새 버전 저장')
  expect(request).toHaveBeenCalledWith('/artifacts/media_plan/revisions', 'POST', {
    base_version: 1, channels: [{ channel: 'meta', assumptions: { ctr: 0.123456 } }]
  })
  expect(el.textContent).toContain('근거 변경')
})

it('계산 오류와 오래된 응답은 저장할 수 없고 고치면 다시 계산한다', async () => {
  let resolve: (v: unknown) => void
  const delayed = new Promise(r => { resolve = r })
  const post = vi.fn().mockReturnValueOnce(delayed).mockRejectedValueOnce(Object.assign(Error('범위 오류'), {
    status: 422, problems: ['/channels/0/share: 비중 소수 4자리 초과']
  })).mockResolvedValue({ output: allocation })
  const { el, input, button, click, change, request } = await view({
    'POST /calc/mix.allocate': post,
    [revise]: Object.assign(Error('이미 수정되었습니다.'), { status: 409 })
  })
  await change(input('총예산'), '200')
  await settle()
  await change(input('Meta 비중'), '0.12345')
  await settle()
  await act(async () => resolve({ output: allocation }))
  expect(el.textContent).toContain('비중 소수 4자리 초과')
  expect(el.textContent).not.toContain('/channels')
  expect(button('새 버전 저장').disabled).toBe(true)
  expect(request.mock.calls.some(([p]) => p.includes('forecast'))).toBe(false)
  await change(input('Meta 비중'), '1')
  await change(input('Meta 하한'), '0.2')
  await change(input('Meta 상한'), '1')
  await change(input('Meta 증분 계수'), '')
  await settle()
  await click('새 버전 저장')
  expect(request).toHaveBeenCalledWith('/artifacts/media_plan/revisions', 'POST', {
    base_version: 1, total_budget: 200, channels: [{ channel: 'meta', min_share: 0.2, max_share: 1, assumptions: { incrementality: null } }]
  })
  expect(el.textContent).toContain('다른 곳에서 먼저')
  expect(el.textContent).toContain('이미 수정되었습니다.')
})

it('전략 경고와 메시지·가설·참고 리서치 출처를 확인하고 승인한다', async () => {
  const warning = { field: '/kpis/0/baseline', message: '기준선이 없습니다.', kind: 'no_baseline' }
  const detail = {
    ...strategy, ...version, project_id: 'p', data: {
      ...fixture['strategy.build/draft#no-baseline'],
      research_id: 'research', warnings: [warning]
    }
  }
  const w = await workspace({
    ...base,
    '/projects/p/artifacts': { artifacts: [strategy, item('research')] },
    '/inbox?project=p': { items: [{ ...strategy, version: 1, tag: 'approval', origin: 'user', ref: { id: 'a' } }] },
    '/approvals/a': { status: 'pending', warnings: [warning] }, 'POST /approvals/a/approve': { status: 'approved' },
    '/artifacts/strategy/versions/1': detail,
    '/artifacts/research/versions/1': { type: 'research', data: { facts: [{ evidence_ids: ['src'] }], open_questions: [] } },
    '/projects/p/evidence': { evidence: [{ id: 'src', level: 'L2' }] }
  })
  await w.click('홈')
  await w.click('열기')
  for (const phrase of ['계산기로 검증하지', '출처 1 · 원문 대조', '메시지 매트릭스', '가설', '최저 비용', '기준선이 없습니다.'])
    expect(w.el.textContent).toContain(phrase)
  expect(w.el.querySelector('table[aria-label="가설"]')?.textContent).toContain('측정')
  await w.click('홈')
  await w.click('승인')
  expect(w.request).toHaveBeenCalledWith('/approvals/a/approve', 'POST', undefined)
})

it('지역 증분 구간과 미측정 건수를 보고 경고 확인 후에만 반영한다', async () => {
  const warning = { field: '/conversions', message: '표본 부족', kind: 'small_sample' }
  const post = vi.fn().mockRejectedValueOnce(Object.assign(Error('경고 확인 필요'), {
    status: 422,
    violations: [{ kind: 'needs_acknowledgement', message: '표본 부족을 확인하세요.', allowed: ['small_sample'] }]
  }))
    .mockResolvedValue({ artifact_id: 'media_plan', version: 2, status: 'pending' })
  const { el, click } = await view({
    '/evidence/geo': {
      ...calc, calc: { ...record, calculator_id: 'lift.geo_did', params: { alpha: 0.05 },
        output: { estimate: 4, geos: { test: 4, control: 4 }, days: { pre: 3, post: 3 }, warnings: [warning] } }
    },
    [revise]: post, '/artifacts/incrementality/versions/1': {
      ...lift, ...version, project_id: 'p', data: {
        kind: 'geo_did', channel: 'meta', calc_evidence_id: 'geo', params: { alpha: 0.05 }, media_plan_id: 'media_plan',
        calculator: { id: 'lift.geo_did', version: '1.0.0' }, geo_did: {
          estimate: 4, ci_low: -1.23, ci_high: 9.23, alpha: 0.05,
          geos: { test: 4, control: 4 }, days: { pre: 3, post: 3 }, incrementality_factor: 0.2, warnings: [warning]
        }
      }
    }
  }, 'incrementality')
  expect(el.textContent).toContain('-1.23 ~ 9.23')
  expect(el.textContent).toContain('미측정·추정 3건')
  await click('추정치(지역·일당 전환) 4 계산 보기')
  expect(el.querySelector('.hv-panel')?.textContent).toContain('계산 기록 · 지역 전후 비교')
  expect(el.querySelector('.hv-panel')?.textContent).toContain('실험 4 · 대조 4')
  await click('증거 닫기')
  await click('배분표에 반영')
  expect(post).toHaveBeenCalledTimes(1)
  expect(post.mock.calls[0][0]).toEqual({ base_version: 1, apply_lift: { artifact_id: 'incrementality' } })
  await click('경고를 확인하고 반영')
  expect(post.mock.calls[1][0]).toEqual({ base_version: 1, apply_lift: { artifact_id: 'incrementality', acknowledge_warnings: true } })
  expect(el.textContent).toContain('홈에 승인 카드')
})

it('설계 화면에서 표본 기준을 바꾸면 이전 입력은 제외하고 직접 넣은 수만 보낸다', async () => {
  const { el, click, change, request } = await workspace({ ...base, 'POST /runs': { run_id: 'd' } })
  await click('홈')
  await click('홀드아웃 설계')
  const fill = (name: string, text: string) => change(el.querySelector('[name="' + name + '"]')!, text)
  await fill('media_plan_id', 'media_plan')
  await fill('channel', 'meta')
  await fill('title', '가을 설계')
  await fill('baseline_rate', '0.05')
  await fill('daily_users', '2000')
  await fill('mde_relative', '0.2')
  await change(el.querySelector('form select:not([name])')!, 'sample_per_group')
  await fill('sample_per_group', '8155')
  await fill('power', '0.8')
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', {
    project: 'p', playbook: 'lift.design', args: {
      title: '가을 설계', media_plan_id: 'media_plan', channel: 'meta', baseline_rate: 0.05,
      daily_users: 2000, sample_per_group: 8155, power: 0.8
    }
  })
})

it('플랜 시작에 직접 입력한 비중·제약·벤치마크만 싣고 비운 가정은 보내지 않는다', async () => {
  const { el, click, change, request } = await workspace({ ...base, 'POST /runs': { run_id: 'm' } })
  await click('홈')
  await click('미디어 플랜 만들기')
  const fill = (name: string, text: string) => change(el.querySelector('[name="' + name + '"]')!, text)
  await fill('total_budget', '1500.75')
  await fill('meta:share', '0.6')
  await fill('google:share', '0.4')
  await fill('meta:min_share', '0.3')
  await fill('meta:max_share', '0.7')
  await fill('meta:ctr', '0.123456')
  await fill('meta:ctr:source', 'benchmark')
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', {
    project: 'p', playbook: 'mix.plan', args: {
      total_budget: 1500.75, strategy_id: 'strategy',
      channels: [{ channel: 'meta', share: 0.6, min_share: 0.3, max_share: 0.7 }, { channel: 'google', share: 0.4 }],
      assumptions: [{ channel: 'meta', key: 'ctr', value: 0.123456, source: 'benchmark' }]
    }
  })
})

it('증분 실행에는 성과 파일을 고를 수 없고 잘못된 선택에 대한 서버 문장을 표시한다', async () => {
  const { el, click, change, request } = await workspace({
    ...base, 'POST /runs': Error('증분 CSV를 확인하세요.'),
    '/projects/p/imports': {
      imports: [{ kind: 'performance', file_name: '성과.csv', evidence_id: 'a' },
      { kind: 'lift_two_group', file_name: '실험.csv', evidence_id: 'b' }]
    }
  })
  await click('홈')
  await click('증분 분석 시작')
  expect(el.textContent).not.toContain('성과.csv')
  const fill = (name: string, text: string) => change(el.querySelector('[name="' + name + '"]')!, text)
  await fill('channel', 'google')
  await fill('import_evidence_id', 'b')
  await fill('alpha', '0.01')
  await fill('design_days', '14')
  await fill('observed_days', '7')
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', {
    project: 'p', playbook: 'lift.analyze', args: {
      channel: 'google', import_evidence_id: 'b', alpha: 0.01, design_days: 14, observed_days: 7
    }
  })
  expect(el.textContent).toContain('증분 CSV를 확인하세요.')
})

it('비중 합이나 상하한 경고가 있으면 결과는 표시하되 저장을 막는다', async () => {
  const warning = { kind: 'below_min', field: '/channels/0/share', message: '하한보다 작습니다.' }
  const { el, button, change, input, click } = await view({
    'POST /calc/mix.allocate': { output: { ...allocation, warnings: [warning] } }
  })
  await change(input('Meta 비중'), '0.4')
  await settle()
  expect(el.textContent).toContain('1행 · 비중 · 하한보다 작습니다.')
  expect(button('새 버전 저장').disabled).toBe(true)
  expect(button('예상 전환 12.35건 계산 보기')).toBeDefined()
  await click('편집 취소')
  expect(input('Meta 비중').value).toBe('1')
  expect(el.textContent).not.toContain('하한보다 작습니다.')
})

it('깨진 파일을 계산 입력으로 신뢰하지 않고 파일 글과 확인 버튼을 노출하지 않는다', async () => {
  const { el, click } = await view({ '/evidence/csv': { ...local, intact: false } })
  await click('Meta 증분 계수 측정값 근거')
  expect(el.textContent).toContain('입력 파일을 확인할 수 없습니다.')
  await click('증거 닫기')
  await click('Meta CPM 가져옴 근거')
  expect(el.textContent).toContain('저장한 뒤 파일이 바뀌어')
  expect(el.textContent).not.toContain('<script>파일')
  expect(el.textContent).not.toContain('확인함')
})

it('계산기 재시도와 저장 위반을 구분하고 편집 값을 보존한다', async () => {
  const calculate = vi.fn().mockRejectedValueOnce(Error('연결 끊김')).mockResolvedValue({ output: refreshed })
  const { click, change, input, el, button } = await view({
    'POST /calc/mix.forecast': calculate,
    [revise]: Object.assign(Error('저장할 수 없습니다.'), { status: 422,
      violations: [{ field: '/channels/0/assumptions/cpm/value', message: '허용 범위를 초과했습니다.' }] })
  })
  await change(input('Meta CPM'), '8500.75')
  await settle()
  expect(el.textContent).toContain('연결 끊김')
  expect(button('새 버전 저장').disabled).toBe(true)
  await click('다시 계산')
  await settle()
  await click('새 버전 저장')
  expect(el.textContent).toContain('1행 · 가정치 · CPM · 값 · 허용 범위를 초과했습니다.')
  expect(input('Meta CPM').value).toBe('8500.75')
})

it('파일 근거를 키보드로 닫으면 원래 근거 버튼으로 돌아간다', async () => {
  const { button, click, el } = await view()
  const origin = button('Meta CPM 가져옴 근거')
  origin.focus()
  await click('Meta CPM 가져옴 근거')
  expect(document.activeElement).toBe(el.querySelector('.hv-panel h2'))
  await act(async () => {
    document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  })
  expect(document.activeElement).toBe(origin)
})

it('미디어 플랜의 승인 카드에서 추정 경고와 이전 버전의 정확한 비율을 확인한다', async () => {
  const row = data.channels[0]
  const changed = { ...row, assumptions: { ...row.assumptions, ctr: { value: 0.123456, source: 'user_input' } } }
  const w = await workspace({
    ...base, '/artifacts/media_plan/versions/2': {
      ...plan, ...version, version: 2, project_id: 'p', data: { ...data, channels: [changed] }
    },
    '/inbox?project=p': { items: [{ ...plan, version: 2, tag: 'approval', origin: 'user', ref: { id: 'a' } }] },
    '/approvals/a': {
      status: 'pending', warnings: [
        { kind: 'llm_guess', field: '/channels/0/assumptions/cvr', message: '모델이 추정한 가정치입니다.' }
      ]
    }
  })
  await w.click('홈')
  await w.click('v1와 비교')
  expect(w.el.textContent).toContain('추정 1건')
  expect(w.el.textContent).toContain('CTR 12.35%')
  expect(w.el.textContent).toContain('CTR 0.123456 (직접 입력)')
  expect(w.el.textContent).toContain('CTR 0.1 (벤치마크)')
  expect(w.el.textContent).toContain('Meta · 비중')
  expect(w.el.textContent).not.toMatch(/meta ·|llm_guess|user_input|evidence_id|assumptions/)
})

it('모델 추정값을 바꾸었다가 원래 값으로 복귀하면 출처가 보존되고 저장되지 않는다', async () => {
  const { el, click, change, input, button, request } = await view()
  await change(input('Meta CVR'), '0.111111')
  await change(input('Meta CVR'), '0.100000')
  await settle()
  expect(el.textContent).toContain('⚠ 추정')
  expect(button('새 버전 저장').disabled).toBe(true)
  expect(request.mock.calls.filter(([, m]) => m === 'POST')).toEqual([])
  await change(input('Meta CVR'), '0.10000000000000000001')
  expect(el.textContent).toContain('소수 자릿수')
  await click('편집 취소')
  expect(input('Meta CVR').value).toBe('0.1')
})

it('채팅에서 플랜 상세와 근거를 차례로 열고 닫으면 포커스가 역순으로 돌아온다', async () => {
  const direct = { direct: true, session_id: 's', project_id: 'p', agent: 'haven-cmo', run_id: null, artifact_id: null }
  const { click, el, button } = await workspace({
    ...base,
    '/agents': { agents: [{ id: 'cmo', name: 'CMO 에이전트', profile: direct.agent, installed: true }] },
    '/threads?project=p': { threads: [direct, { ...direct, direct: false, artifact_id: 'media_plan', version: 1 }] },
    '/api/sessions/s/messages?profile=haven-cmo&inline_images=false': { messages: [] }
  }, { embedded: false })
  const open = button('옆에서 열기')
  open.focus()
  await click('옆에서 열기')
  const viewer = el.querySelector('.hv-detail-host')!
  const chip = button('Meta CPM 가져옴 근거', viewer)
  chip.focus()
  await click('Meta CPM 가져옴 근거', viewer)
  expect(viewer.hasAttribute('hidden')).toBe(true)
  expect(document.activeElement?.textContent).toBe('증거 상세')
  await click('증거 닫기')
  expect(viewer.hasAttribute('hidden')).toBe(false)
  expect(document.activeElement).toBe(chip)
  await click('닫기', viewer)
  expect(document.activeElement).toBe(open)
})
