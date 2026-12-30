import { act } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { handoffs, type Page } from '../src/TeamEvents'
import { ReviewNotes, type ReviewSummary } from '../src/Review'
import { formatMetric } from '../src/performance'
import { Table } from '../src/Viewer'
import type { Detail } from '../src/model'
import { workspace } from './workspace'
import states from './review-states.json'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'
import plan from './plan-review-states.json'

const { content, runs, board, team_flow, inbox } = states
const redo = states['approval-redo']
const lapsed = states['approval-lapsed']
const approvals = {
  '/inbox?project=p': inbox,
  '/approvals/approval-redo': redo,
  '/approvals/approval-lapsed': lapsed,
  '/artifacts/art-0/versions/2': states.review_read.results[0],
}
const progress = { '/projects/p/runs': { runs: Object.values(runs) } }

it.each([content.reviewing, content.returning])('$card.status 실행의 판은 완료·안 읽음과 모두 읽음 대상에서 빠진다', async state => {
  const { click, el } = await workspace({
    '/inbox?project=p': { items: [], unread: state.unread },
    '/projects/p/artifacts': { artifacts: [state.artifact] }
  })
  await click('홈')
  expect(el.textContent).toContain('완료·안 읽음 0')
  expect(el.textContent).not.toContain('모두 읽음')
})

it('프로젝트 진행에 검수 중 상태를 표시한다', async () => {
  const { el, click } = await workspace(progress)
  await click('홈')
  expect(el.textContent).toContain('CMO 검수 중')
  expect(el.textContent).not.toContain('reviewing')
})

it('실행 건수에 진행 중과 검수 중을 함께 센다', async () => {
  const { el, click } = await workspace({
    ...progress, '/agents': states.agents, '/inbox?project=p': inbox, '/projects/p/board': board
  })
  await click('관리·연동')
  expect.soft(el.textContent).toContain('이 프로젝트 진행 중 2건')
  expect.soft(el.querySelector('[aria-label="CMO 에이전트"]')?.textContent).toContain('전체 프로젝트에서 맡은 미완료 작업 4건')
  expect.soft(el.querySelector('[aria-label="퍼포먼스 에이전트"]')?.textContent).toContain('미완료 작업 1건')
  expect.soft(el.textContent).not.toContain('플레이북')
  expect(el.textContent).toContain('내 차례 4건 · 승인할 결과 4개')
  await click('작업 보드')
  const cards = [...el.querySelectorAll('.hv-board .hv-card')]
  expect.soft(cards.filter(c => c.textContent?.includes('승인할 결과 2개'))).toHaveLength(1)
  expect(cards.filter(c => c.textContent?.includes('승인할 결과 1개'))).toHaveLength(0)
})

it('팀 흐름에 검수 시작과 두 의견을 기록 시각과 순번대로 보인다', async () => {
  const { el, click } = await workspace({
    '/threads?project=p': { threads: [] },
    '/projects/p/team-flow': team_flow
  })
  await click('에이전트')
  const flow = el.querySelector('.hv-flow')!
  expect(flow.textContent).toMatch(/검수 시작.*다시 요청.*검수 시작.*그대로 올림/s)
  const times = [...flow.querySelectorAll('time')].map(t => t.dateTime)
  expect(times).toEqual(team_flow.items.filter(e => e.kind === 'review').reverse().map(e => e.ts))
  expect(flow.textContent).toContain('이전 판의 의견')
  expect(flow.textContent).toContain(redo.review.redo.comment)
  expect(flow.textContent).toContain(redo.review.current.comment)
  await click('산출물만')
  expect(flow.textContent).not.toContain('검수 시작')
})

it('상세 요청이 느릴 때 승인 카드를 미리 포커스하거나 승인을 예약하지 않는다', async () => {
  let resolve!: (v: typeof redo) => void
  const delayed = new Promise<typeof redo>(done => { resolve = done })
  const { el, click, request } = await workspace({ ...approvals, '/approvals/approval-redo': () => delayed })
  await click('홈')
  const selector = 'article[aria-label="' + redo.artifact.title + ' 승인 카드"]'
  const first = () => [...el.querySelectorAll<HTMLElement>(selector)].find(card => card.textContent?.includes('v2'))
  first()?.focus()
  await act(async () => document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true })))
  expect.soft(first()).toBeUndefined()
  await act(async () => resolve(redo))
  expect(request).not.toHaveBeenCalledWith('/approvals/approval-redo/approve', 'POST', undefined)
  first()!.focus()
  await act(async () => document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true })))
  expect(request).toHaveBeenCalledWith('/approvals/approval-redo/approve', 'POST', undefined)
})

it('승인 전에 판별 의견과 시각·자기 검수·사용 횟수·시간 초과를 보이고 사람의 승인을 보낸다', async () => {
  const { click, request, el } = await workspace(approvals)
  await click('홈')
  const [first, second] = el.querySelectorAll('article')
  expect(first.textContent).toMatch(/다시 요청.*이전 판의 의견.*그대로 올림/s)
  expect(first.textContent).toContain('다시 요청 1회 사용')
  expect(first.textContent).toContain('CMO 에이전트가 자기 결과를 다시 읽었습니다')
  expect(first.textContent).toContain('30,000,000원')
  expect(first.textContent).toContain(redo.review.redo.comment)
  expect(first.textContent).toContain(redo.review.current.comment)
  expect([...first.querySelectorAll('time')].map(t => t.dateTime)).toEqual(runs.redo.reviews.map(r => r.closed_at))
  expect(second.textContent).toMatch(/검수 의견 없음.*시간 초과/s)
  expect(second.textContent).not.toContain('다시 읽었습니다')
  expect(first.querySelector('.hv-review')?.hasAttribute('data-undecided')).toBe(false)
  expect(first.textContent).not.toContain('직접 확인한 뒤 승인하세요.')
  expect(second.textContent).toContain('직접 확인한 뒤 승인하세요.')
  await click('승인', first)
  expect(request).toHaveBeenCalledWith('/approvals/approval-redo/approve', 'POST', undefined)
  await click('수정 요청', second)
  expect(second.querySelector('textarea')).toBeTruthy()
})

it('검수 열에서 승인 대기만 내 차례이며 다시 만들기는 진행중 열에 있다', async () => {
  const { el, click } = await workspace({
    '/projects/p/board': { cards: [...board.cards, content.returning.card] }
  })
  await click('작업 보드')
  const review = el.querySelector('.hv-board [aria-label="검수"]')!
  expect(review.querySelector('.hv-sheet')?.textContent).toContain('CMO 검수 중')
  expect(review.querySelector('.hv-sheet .hv-attention')).toBeNull()
  expect(review.querySelector('.hv-card')?.textContent).toContain('내 차례 · 승인 대기')
  expect(el.querySelector('.hv-board [aria-label="진행중"]')?.textContent).toContain('다시 만드는 중')
})

const reasons = {
  timeout: '시간 초과', worker_gave_up: '판정을 마치지 못했습니다', card_closed: '검수 카드가 닫혔습니다',
  no_reviewer: '검수자 없음', unattended: '무인 실행', error: '검수 카드를 만들지 못했습니다', run_cancelled: '작업이 취소됐습니다'
}
it.each(states.closed)('채팅에 $close_reason.kind 사유와 시각만 표시한다', event => {
  const events = handoffs([event] as Page['items'], [], [])
  expect(events).toHaveLength(1)
  const html = renderToStaticMarkup(events[0].card)
  expect(html).toContain('검수 의견 없음')
  expect(html).toContain('data-undecided')
  expect(html).toContain(reasons[event.close_reason.kind as keyof typeof reasons])
  expect(html).toContain(event.ts)
  expect(html).not.toMatch(/그대로 올림|다시 읽었습니다|haven-cmo|art-/)
})

it('완료한 기획의 거절된 두 번째 요청도 보이고 v1에는 v2 의견을 붙이지 않는다', async () => {
  const { click, change, el } = await workspace({
    '/inbox?project=p': { items: [], unread: content.done.unread },
    '/projects/p/artifacts': { artifacts: [content.done.artifact] },
    '/runs/r-plan': content,
    '/artifacts/plan/versions/1': content.versions[0],
    '/artifacts/plan/versions/2': content.versions[1]
  })
  await click('홈')
  await click('● 콘텐츠 기획 · v2')
  expect(el.textContent).toMatch(/다시 요청 1회 사용.*이전 판의 의견.*다시 요청 거절/s)
  expect(el.textContent).toContain(content.review.current.comment)
  expect(el.textContent).toContain(content.review.current.refusal)
  await change(el.querySelector('.hv-work select')!, '1')
  expect(el.textContent).not.toContain('이전 판의 의견')
  expect(el.textContent).toContain(content.review.redo.comment)
  expect(el.textContent).not.toContain(content.review.current.comment)
})

it('옛 실행은 의견을 지어내지 않는다', () => {
  const html = renderToStaticMarkup(<ReviewNotes summary={runs.before.review} id={redo.artifact_id} version={1} />)
  expect(html).toContain('검수 기록 없음')
  expect(html).not.toContain('의견 없음')
})

it('판단 단계가 없어 거절한 요청은 사용 횟수에 넣지 않는다', () => {
  const summary = runs.tables.review as ReviewSummary
  const html = renderToStaticMarkup(<ReviewNotes summary={summary} id={summary.current!.versions[0].artifact_id} version={1} />)
  expect(html).toContain('다시 요청 거절')
  expect(html).toContain(states.review_submit_refused.review.refusal)
  expect(html).not.toContain('1회 사용')
})

it('판정 없이 올라온 미디어 플랜은 경고와 추정을 펼치고 승인 여부를 사람이 정한다', async () => {
  const { el, click, button } = await workspace({
    '/inbox?project=p': plan.inbox,
    '/approvals/approval-plan': plan.approval
  })
  await click('홈')
  const card = el.querySelector('article')!
  const warnings = [...card.querySelectorAll('details')].find(d => d.textContent?.includes('경고 12건 · 추정 10건'))
  expect.soft(warnings?.open).toBe(true)
  expect.soft(card.textContent).toContain('CMO 에이전트 검수 없이 올라온 결과입니다. 직접 확인한 뒤 승인하세요.')
  expect(button('승인', card).disabled).toBe(false)
})

it('추적 표는 이름이 있는 스크롤 영역으로 열고 키보드로 접근할 수 있다', () => {
  const el = document.createElement('div')
  el.innerHTML = renderToStaticMarkup(<Table detail={states.table as Detail} />)
  const scroll = el.querySelector<HTMLElement>('[aria-label="추적 표 스크롤"]')!
  expect(scroll.tabIndex).toBe(0)
  expect(scroll.textContent).toContain(states.table.data.rows[0].name)
  expect(scroll.getAttribute('role')).toBe('region')
})

it('승인 카드와 배분·계산 보기에서 같은 단위를 쓰고 편집 값은 그대로 둔다', async () => {
  const { el, click, button } = await workspace({
    '/inbox?project=p': plan.inbox, '/approvals/approval-plan': plan.approval,
    '/artifacts/plan/versions/1': plan.detail,
    '/artifacts/plan/versions/1?project=p': plan.detail,
    '/contracts/channel_vocab?project=acme': { effective: vocab }
  })
  await click('홈')
  const card = el.querySelector('article')!
  expect.soft(card.textContent).toContain('총예산 30,000,000원')
  expect.soft(card.textContent).toContain('예상 전환 약 1,763건 · 통합 CPA 17,021원')
  expect(card.textContent).not.toMatch(/숫자·출처는 직접|요청의 대상·범위·예산/)
  await click('열기', card)
  expect(el.querySelector<HTMLInputElement>('input[aria-label="총예산"]')?.value).toBe('30000000')
  const mix = el.querySelector('.hv-mix')!
  const { currency, forecast } = plan.detail.data
  expect(forecast.total.conversions).toBe(1762.5)
  expect(formatMetric('conversions', forecast.total.conversions, currency)).toBe('1,762.5건')
  expect.soft(mix.textContent).toContain('예상 전환 약 1,763건')
  expect.soft(mix.textContent).toContain('약 563건')
  expect.soft(mix.textContent).toContain('약 281건')
  expect.soft(mix.textContent).toContain('18,000,000원')
  expect.soft(mix.textContent).toContain('2.54배')
  expect.soft(mix.textContent).toContain('51,613원')
  expect(button('통합 CPA 17,021원 계산 보기', mix).textContent).toBe('17,021원')
  await click('통합 CPA 17,021원 계산 보기', mix)
  expect(el.textContent).toContain('저장된 계산 · 총예산 30,000,000원')
  expect(el.textContent).toContain('CPM · 8,000원')
  expect(el.textContent).toContain('CTR · 1.25%')
})
