import { act } from 'react'
import { expect, it, vi } from 'vitest'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'
import cases from './performance-format.json'
import states from './performance-states.json'
import saved from './performance-summary-states.json'
import pipes from './custom-pipelines.json'
import { card, workspace } from './workspace'

const path = '/projects/p/performance'
const imports = '/projects/p/imports'
const internal = /perf\.|performance_summary|ev_|art_|run_|\/projects\/|\/private\/|undefined|\[object Object\]/
const base = {
  '/pipelines?project=p&include_archived=true': pipes.list, '/agents': pipes.agents, '/settings': pipes.settings,
  '/contracts/channel_vocab?project=p': { effective: vocab }, '/threads?project=p': { threads: [] },
  '/projects/p/evidence': saved.evidence
}
async function dashboard(data: unknown, extra = {}) {
  const chat = vi.fn()
  let refresh!: () => void
  const app = await workspace({ ...base, [path]: data, ...extra }, {
    chat, subscribe: event => { refresh = event; return () => {} }
  })
  await app.click('파이프라인')
  const trigger = card(app.el, '대시보드')
  expect(trigger.textContent).toContain('화면 열기')
  await act(async () => trigger.click())
  expect(app.el.textContent).not.toMatch(internal)
  async function signal() {
    const reads = () => app.request.mock.calls.filter(c => c[0] === '/projects/p/runs').length
    const before = reads()
    await act(async () => { refresh(); await new Promise(resolve => setTimeout(resolve, 180)) })
    expect(reads()).toBeGreaterThan(before)
  }
  return { ...app, chat, signal }
}

it('자료가 없으면 성과 CSV 가져오기를 연다', async () => {
  const { el, click } = await dashboard(states.empty, { [imports]: states.overlap_imports })
  expect(el.textContent).toContain('아직 가져온 성과 자료가 없습니다')
  expect(el.querySelector('table')).toBeNull()
  await click('성과 CSV 가져오기')
  expect(el.querySelector('input[type=file]')).toBeTruthy()
})

it.each([
  [states.single, '350원', '6건', '58원', '2.8배'],
  [states.merged, '460원', '11건', '42원', '3.33배']
] as const)('파일 합계와 매체별 표에는 표시 자릿수만 적용한다 %#', async (data, ...expected) => {
  const { el, click, chat, request, signal } = await dashboard(data)
  await signal()
  expect(request.mock.calls.filter(c => c[0] === path)).toHaveLength(1)
  expect([...el.querySelectorAll('dl dd')].map(c => c.textContent)).toEqual(expected)
  expect(el.querySelector('[aria-label="매체별"]')!.textContent).toContain(expected[3])
  expect(el.textContent).toContain('쓰인 파일 ' + data.files.length + '개')
  expect(el.textContent).toContain('매체가 보고한 수치이며 증분 효과가 아닙니다')
  await click('CMO 에이전트에게 성과 요약 요청')
  expect(el.querySelector('textarea')?.value).toBe('2026-12-06부터 2026-12-07까지 성과 요약을 부탁합니다.')
  expect(chat).not.toHaveBeenCalled()
  expect(request.mock.calls.filter(c => c[1] === 'POST')).toEqual([])
})

it('기간을 좁히면 쓰인 파일·점 하나·표·주별 전환이 함께 바뀐다', async () => {
  const query = path + '?date_from=2026-12-07&date_to=2026-12-07'
  const { el, change, click, request } = await dashboard(states.merged, { [query]: states.narrowed })
  const start = el.querySelector<HTMLInputElement>('input[type=date]')!
  expect(start.min).toBe('2026-12-06')
  expect(start.max).toBe('2026-12-07')
  await change(start, '2026-12-07')
  await click('기간 적용')
  expect(el.textContent).not.toContain('검색.csv')
  expect(el.querySelectorAll('svg circle')).toHaveLength(1)
  await click('주')
  await click('전환')
  const graph = el.querySelector('svg[aria-label="주별 전환 추이"]')!
  expect(graph.querySelector('desc')!.textContent).toContain('잇지')
  const point = graph.querySelector<SVGCircleElement>('circle')!
  await act(async () => point.focus())
  expect(el.querySelector('output')?.textContent).toContain('2026-12-07 · 3건')
  const table = el.querySelector('table[aria-label="주별 전환 추이"]')!
  expect(table.closest('details')!.open).toBe(false)
  expect(table.textContent).toContain('3건')
  expect(request.mock.calls.filter(c => c[0].startsWith(path)).map(c => c[0])).toEqual([path, query])
})

it('빈 날짜 앞에서 선이 끊기고 빈 기간은 전체 기간으로 돌아갈 수 있다', async () => {
  const { el, click, change } = await dashboard(states.gap, {
    [path + '?date_from=2026-12-10&date_to=2026-12-10']: states.empty_period
  })
  expect(el.querySelectorAll('svg circle')).toHaveLength(3)
  expect(el.querySelectorAll('svg line')).toHaveLength(1)
  for (const field of el.querySelectorAll<HTMLInputElement>('input[type=date]')) await change(field, '2026-12-10')
  await click('기간 적용')
  expect(el.textContent).toContain('선택한 기간에 성과 자료가 없습니다')
  expect(el.querySelector('svg')).toBeNull()
  await click('전체 기간')
  expect(el.querySelectorAll('svg circle')).toHaveLength(3)
})

it('다른 통화·캠페인 없음·빈 칸은 각각 까닭이나 해당 표만 보인다', async () => {
  const mismatch = await dashboard(states.currency_mismatch)
  expect(mismatch.el.textContent).toMatch(/겨울.csv.*프로젝트와 통화가 달라 쓰지 않습니다/)
  expect(mismatch.el.querySelector('table')).toBeNull()
  const one = await dashboard(states.no_campaign)
  expect(one.el.textContent).not.toContain('캠페인별')
  const { el } = await dashboard(states.missing_values)
  expect(el.textContent).toContain('55 USD')
  expect(el.querySelector('[aria-label="매체별"]')?.textContent).toContain('—')
  expect(el.textContent).toContain('노출 1줄')
})

it.each([false, true])('겹침에서는 확인 후 빼고 거절돼도 최신 파일을 읽는다 %#', async refused => {
  const post = 'POST ' + imports + '/' + states.exclude.evidence_id + '/exclude'
  const { el, db, click, request } = await dashboard(states.overlap, {
    [post]: refused ? Object.assign(Error(states.refused.error), { status: 409 }) : states.exclude
  })
  expect(el.querySelector('table, svg, dl')).toBeNull()
  expect(el.textContent).toContain('Meta · 2026-12-07')
  await click('추가.csv 빼기')
  expect(request.mock.calls.some(c => c[1] === 'POST')).toBe(false)
  db[path] = refused ? states.single : states.excluded
  await click('빼기 확인')
  expect(el.textContent).not.toContain('추가.csv 빼기')
  expect(el.textContent).toContain(refused ? states.refused.error : '460원')
  expect(el.textContent).toContain(refused ? '350원' : '추가.csv')
  expect(request.mock.calls.filter(c => c[1] === 'POST').map(c => c[0])).toEqual([post.slice(5)])
})

it('파일 관리에서 뺀 파일을 다시 넣고 겹침을 다시 읽는다', async () => {
  const post = 'POST ' + imports + '/' + states.restore.evidence_id + '/restore'
  const { el, click, db, request, signal } = await dashboard(states.excluded, {
    [imports]: states.excluded_imports, [post]: states.restore
  })
  await click('파일 관리')
  expect(el.textContent).toContain('2026-12-06 ~ 2026-12-07 · Meta')
  expect(el.querySelector('[aria-label="추가.csv 다시 넣기"]')?.closest('details')?.open).toBe(false)
  await signal()
  db[imports] = states.overlap_imports
  db[path] = states.overlap
  expect(request.mock.calls.filter(c => c[0] === path)).toHaveLength(2)
  await click('추가.csv 다시 넣기')
  expect(request.mock.calls.filter(c => c[0] === path)).toHaveLength(3)
  expect(el.textContent).not.toContain('뺀 파일 1개')
  await click('대시보드로 돌아가기')
  expect(el.textContent).toContain('추가.csv 빼기')
})

it('파일 관리에서 손상 파일과 다른 통화 파일을 구분한다', async () => {
  const { el, click } = await dashboard(states.damaged, { [imports]: states.damaged_imports })
  await click('파일 관리')
  expect(el.textContent).toMatch(/마지막.csv.*손상/)
  expect(el.textContent).toMatch(/겨울.csv.*프로젝트와 통화가 달라 쓰지 않습니다/)
  expect(el.textContent).not.toMatch(internal)
})

it('읽는 동안 상태를 보이고 422 문장을 지우지 않는다', async () => {
  let reject!: (e: Error) => void
  const { el } = await dashboard(() => new Promise((_, fail) => { reject = fail }))
  expect(el.textContent).toContain('불러오는 중')
  await act(async () => reject(Object.assign(Error(states.too_large.error), { status: 422 })))
  const reason = [...el.querySelectorAll('details')].find(d => d.textContent?.includes(states.too_large.error))
  expect(reason?.open).toBe(false)
  expect(reason?.querySelector('summary')?.textContent).toBe('자세히')
  expect(el.textContent).toContain('값이 너무 커서 계산하지 못했습니다.')
  expect(el.textContent).toContain('파일 관리')
  expect(el.textContent).not.toContain('아직 가져온')
})

it('완료 목록에서 해당 판의 표와 검수 의견, 원래 파일, 계산 기록과 HTML 내보내기를 연다', async () => {
  const { detail, done } = saved
  const { el, click } = await workspace({
    ...base, '/projects/p/artifacts': saved.artifacts, '/inbox?project=p': done.inbox,
    '/runs/run_summary': done.run, '/contracts/channel_vocab?project=acme': { effective: vocab },
    'POST /artifacts/art_summary/versions/2/read': vi.fn(), '/artifacts/art_summary/versions/2': detail, '/evidence/ev_calc': saved.calculation
  })
  await click('홈')
  await click('● ' + detail.title + ' · v2')
  const viewer = el.querySelector('[aria-label="산출물 상세"]')!
  for (const word of [detail.title + ' · v2', '겨울.csv', '보류.csv', '매체별', '주별', '캠페인별', '58원',
    '2.8배', '주의할 점', '매체가 보고한 수치이며 광고의 증분 효과를 뜻하지 않습니다.', detail.data.interpretation.summary, done.run.reviews[1].comment, 'HTML 내보내기']) {
    expect(viewer.textContent).toContain(word)
  }
  await click('계산 기록 보기')
  expect(el.querySelector('[aria-label="증거 상세"]')?.textContent).toContain('350원')
  expect(el.textContent).not.toMatch(internal)
})

it('통화와 비율, 건수는 절반에서 올리고 빈 값과 영을 구분한다', async () => {
  const { formatMetric } = await import('../src/performance')
  for (const [key, value, currency, expected] of cases) {
    expect(formatMetric(key as Parameters<typeof formatMetric>[0], value as number | null, String(currency))).toBe(expected)
  }
})

it.each([
  ['queued', '준비'], ['writing', '진행중'], ['reviewing_1', '검수'], ['redo', '진행중'],
  ['reviewing_2', '검수'], ['done', '완료']
] as const)('성과 요약 보드가 실제 단계에 있고 사람이 승인할 카드를 만들지 않는다 %s', async (phase, lane) => {
  const state = saved[phase]
  const { el, click } = await workspace({
    ...base, '/projects/p/board': state.board, '/inbox?project=p': state.inbox, '/playbooks': pipes.catalog
  })
  await click('작업 보드')
  const tile = el.querySelector<HTMLButtonElement>('.hv-board [aria-label="' + lane + '"] button')!
  expect(tile.textContent).toContain('성과 요약')
  expect(tile.classList.contains('hv-card')).toBe(false)
  await act(async () => tile.click())
  const panel = el.querySelector('[aria-label="카드 상세"]')!
  expect(panel.textContent).toContain('성과 요약')
  expect(panel.textContent).not.toMatch(internal)
  if (phase === 'done') expect(panel.textContent).toContain(saved.detail.title + ' · v2')
})

it('기간 밖과 역순은 조회하지 않으며 확인을 취소하면 겹침이 그대로다', async () => {
  const { el, button, change, request } = await dashboard(states.merged)
  const [from, to] = el.querySelectorAll<HTMLInputElement>('input[type=date]')
  await change(from, '2026-12-05')
  expect(button('기간 적용').disabled).toBe(true)
  await change(from, '2026-12-07')
  await change(to, '2026-12-06')
  expect(button('기간 적용').disabled).toBe(true)
  expect(request.mock.calls.filter(c => c[0].startsWith(path))).toHaveLength(1)
  const duplicate = await dashboard(states.overlap)
  await duplicate.click('겨울.csv 빼기')
  await duplicate.click('취소')
  expect(duplicate.button('추가.csv 빼기').disabled).toBe(false)
  expect(duplicate.request.mock.calls.some(c => c[1] === 'POST')).toBe(false)
})

it('같은 초에 가져온 동명 파일은 겹침 단추와 빼기 확인, 파일 관리에서 시각으로 구분한다', async () => {
  const files = states.same_name_imports.imports.filter(f => f.file_name === '겨울.csv')
  const post = imports + '/' + files[1].evidence_id + '/exclude'
  const app = await dashboard(states.same_name, {
    [imports]: states.same_name_imports, ['POST ' + post]: states.same_name_exclude
  })
  const times = files.map(f => new Date(f.captured_at).toLocaleString('ko-KR'))
  const labels = ['725', '730'].map((ms, i) => times[i] + '.' + ms)
  const buttons = () => [...app.el.querySelectorAll<HTMLButtonElement>('button[aria-label^="겨울.csv 빼기"]')]
  for (const [i, stamp] of labels.entries()) {
    const b = buttons()[i]
    expect(b.textContent).toContain(stamp)
    expect(b.ariaLabel).toContain(stamp)
    await act(async () => b.click())
    expect(app.el.querySelector('[aria-label="파일 빼기 확인"]')?.textContent).toContain(stamp)
    await app.click('취소')
  }
  await app.signal()
  expect(app.request.mock.calls.filter(c => c[0] === imports)).toHaveLength(1)
  await app.click('파일 관리')
  for (const [i, stamp] of labels.entries()) {
    expect(buttons()[i].closest('.hv-file-row')?.textContent).toContain(stamp)
    expect(buttons()[i].ariaLabel).toContain(stamp)
  }
  await act(async () => buttons()[1].click())
  expect(app.el.querySelector('[aria-label="파일 빼기 확인"]')?.textContent).toContain(labels[1])
  await app.click('빼기 확인')
  expect(app.request.mock.calls.filter(c => c[1] === 'POST').map(c => c[0])).toEqual([post])
  expect(app.el.textContent).not.toMatch(internal)
})

it('추이는 탭 한 곳에서 들어와 좌우 화살표와 Home·End로 실제 점만 이동한다', async () => {
  const { el, click } = await dashboard(states.gap)
  const dots = [...el.querySelectorAll<SVGCircleElement>('svg circle')]
  const stops = () => [...el.querySelectorAll('svg circle[tabindex="0"]')]
  expect(stops()).toEqual([dots[0]])
  await act(async () => dots[0].focus())
  for (const [key, i] of [['ArrowRight', 1], ['End', 2], ['ArrowRight', 2], ['ArrowLeft', 1],
    ['Home', 0], ['ArrowLeft', 0], ['End', 2]] as const) {
    await act(async () => {
      document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
    })
    expect(document.activeElement).toBe(dots[i])
    expect(stops()).toEqual([dots[i]])
    expect(el.querySelector('output')?.textContent).toBe(dots[i].getAttribute('aria-label'))
  }
  await click('주')
  expect(stops()).toEqual([el.querySelector('svg circle')])
})

it('분모만 영이면 표에 있는 지표의 경고만 보이고 빈 줄 설명을 생략한다', async () => {
  const { el } = await dashboard(states.zero_denominator)
  expect(el.textContent).toContain('CPA 계산 불가 (분모가 0)')
  expect(el.textContent).not.toMatch(/객단가|CVR|빈 줄이 있는 열/)
  expect(el.textContent).toContain('날짜·주·캠페인별 계산 경고 3개')
  const missing = await dashboard(states.missing_values)
  expect(missing.el.textContent).toContain('빈 줄이 있는 열은 일부만 더하지 않습니다.')
})
