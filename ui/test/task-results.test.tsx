import { renderToStaticMarkup } from 'react-dom/server'
import { handoffs, type Page } from '../src/TeamEvents'
import type { Artifact } from '../src/model'
import { act } from 'react'
import { expect, it } from 'vitest'
import { ReviewNotes, type ReviewSummary } from '../src/Review'
import states from './review-states.json'
import t from './custom-task-states.json'
import progress from './custom-task-progress.json'
import pipes from './custom-pipelines.json'
import { card, workspace } from './workspace'

const path = '/artifacts/' + t.approved.artifact_id + '/versions/'
const internal = /custom\.run|custom_result|task-[0-9a-f]{6}|e-weekly|검사 통과|검증됨/
async function result(extra = {}) {
  return workspace({
    '/projects/p/board': t.board, '/projects/p/artifacts': t.artifacts,
    '/inbox?project=p': t.inbox, '/agents': pipes.agents, '/settings': pipes.settings,
    '/playbooks': pipes.catalog, '/projects/p/evidence': t.evidence,
    '/approvals/a-weekly': t.approval, '/runs/r-weekly': t.run, '/folders': t.folders,
    [path + '1']: t.pending, [path + '2']: t.sourced,
    '/pipelines?project=p&include_archived=true': { ...pipes.list, pipelines: [t.recent] },
    '/custom-tasks?include_archived=true': t.list,
    ...extra
  })
}
function marked(element: Element) {
  expect(element.textContent).toContain(t.created.name)
  expect(element.textContent).toContain('기본 검사만')
  expect(element.textContent).not.toMatch(internal)
}

it('보드와 상세에 실행 시작 이름과 서버 단계 이름을 쓰고 승인 카드와 검수 의견에도 검사 범위를 붙인다', async () => {
  const { el, click } = await result()
  await click('작업 보드')
  const board = el.querySelector<HTMLButtonElement>('.hv-board button')!
  marked(board)
  expect(board.textContent).toContain('지금: 내 승인')
  await act(async () => board.click())
  const drawer = el.querySelector('[aria-label="카드 상세"]')!
  expect(drawer.querySelector('h2')?.textContent).toBe(t.created.name)
  const approval = drawer.querySelector('article')!
  marked(approval)
  expect.soft(approval.textContent).toContain('숫자·출처는 직접 확인하세요.')
  expect.soft(approval.textContent).toContain(t.pending.data.sections[0].title)
  expect.soft(approval.textContent).toContain(t.pending.data.sections[0].body)
  expect.soft(approval.querySelector('.hv-review')?.textContent).toContain('요청의 대상·범위·예산·기간·금지 사항')
  expect(approval.textContent).toContain(t.approval.review.current.comment)
  expect(approval.textContent).not.toContain(t.pending.data.sections[1].body)
  marked(approval.querySelector('.hv-review')!)
  expect(approval.textContent).toContain('수정 요청')
  await click('검사 결과')
  for (const step of t.run.steps) expect(drawer.textContent).toContain(step.title)
  expect(drawer.textContent).not.toMatch(/1단계|custom\.run/)
})

it.each([states['approval-lapsed'].review, states.runs.before.review])('판정이 없으면 검수 범위를 말하지 않는다', review => {
  const html = renderToStaticMarkup(<ReviewNotes task={t.pending} summary={review as ReviewSummary}
    id={t.pending.artifact_id} version={t.pending.version} />)
  expect(html).not.toContain('요청의 대상·범위·예산')
})

it.each([
  ['취소됨', '취소', progress.ended],
  ['실패', '실패', progress.ended],
  ['중단됨', '중단', progress.interrupted]
] as const)('%s 상태를 진행 중인 작성으로 알리지 않는다', async (label, status, state) => {
  const { el, click } = await result({ '/projects/p/board': state.board, '/projects/p/runs': state.runs })
  await click('홈')
  const row = [...el.querySelectorAll('.hv-between.hv-sheet')].find(n => n.querySelector('.hv-chip')?.textContent === status)!
  expect.soft(row.textContent).not.toContain(' · 작성')
  await click('작업 보드')
  const tile = [...el.querySelectorAll<HTMLButtonElement>('.hv-board button')].find(n => n.textContent?.includes(label))!
  expect(tile.textContent).not.toContain('지금:')
  await act(async () => tile.click())
  const drawer = el.querySelector('[aria-label="카드 상세"]')!
  expect.soft(drawer.textContent).toContain(label)
  expect(drawer.textContent).not.toMatch(/지금:|custom\.run/)
})

it('CMO 검수 중에는 보드와 상세, 홈에 다음 단계인 내 승인을 내보이지 않는다', async () => {
  const { el, click } = await result({
    '/projects/p/board': progress.reviewing.board, '/projects/p/runs': progress.reviewing.runs
  })
  await click('홈')
  const row = [...el.querySelectorAll('.hv-between.hv-sheet')].find(n => n.textContent?.includes('CMO 검수 중'))!
  expect.soft(row.textContent).not.toContain('내 승인')
  await click('작업 보드')
  const tile = el.querySelector<HTMLButtonElement>('.hv-board [aria-label="검수"] button')!
  expect(tile.textContent).toContain('CMO 검수 중')
  expect.soft(tile.textContent).not.toContain('내 승인')
  await act(async () => tile.click())
  const drawer = el.querySelector('[aria-label="카드 상세"]')!
  expect(drawer.textContent).toContain('CMO 검수 중')
  expect(drawer.textContent).not.toContain('내 승인')
})

it('다시 작성하는 중에는 실행 상세가 준 시도 횟수를 쓴다', async () => {
  const { el, click } = await result({ '/projects/p/board': t.rewriting_board, '/runs/r-next': t.rewriting })
  await click('작업 보드')
  expect(el.querySelector('.hv-board')!.textContent).toContain('다시 쓰는 중 · 시도 2회')
})

it('내 작업 결과 목록과 상세의 선택 칸, 상태, 대화 버튼에는 판을 쓴다', async () => {
  const { el, click } = await result({ [path + '1']: t.approved })
  await click('산출물')
  const row = [...el.querySelectorAll('button')].find(b => b.querySelector('strong')?.textContent === t.created.name)!
  expect.soft(row.textContent).toContain('유효 판')
  await act(async () => row.click())
  const viewer = el.querySelector('[aria-label="산출물 상세"]')!
  expect.soft(viewer.querySelector('label')?.firstChild?.textContent).toBe('판')
  expect.soft(viewer.querySelector('option')?.textContent).toContain('유효 판')
  expect.soft([...viewer.querySelectorAll('button')].some(b => b.textContent === '이 판을 만든 대화')).toBe(true)
  expect(viewer.textContent?.includes('버전')).toBe(false)
  expect(viewer.textContent).not.toContain('승인 카드로 이동')
})

it('최근 결과와 그 판의 본문·출처를 일반 글로 열고 HTML 사본의 가림 범위를 안내한다', async () => {
  const { el, click } = await result()
  await click('파이프라인')
  await act(async () => card(el, t.recent.name).click())
  const recent = [...el.querySelectorAll('button')].find(b => b.textContent?.includes('v2'))!
  marked(recent)
  await act(async () => recent.click())
  const viewer = el.querySelector('[aria-label="산출물 상세"]')!
  marked(viewer)
  expect(viewer.textContent).toContain('주간 보고 v2')
  expect(viewer.textContent).not.toContain('승인 카드로 이동')
  expect(viewer.textContent).toContain('Haven이 내용·숫자·출처를 검증하지 않은 결과입니다.')
  expect(viewer.textContent).toContain('틀의 항목이 채워졌는지와 출처가 실제로 연 페이지인지만 확인했습니다.')
  for (const section of t.sourced.data.sections) {
    expect(viewer.textContent).toContain(section.title)
    expect([...viewer.querySelectorAll('p.hv-prose')].some(p => p.textContent === section.body)).toBe(true)
  }
  expect(viewer.querySelector('script')).toBeNull()
  expect(viewer.textContent).toContain('**다음 주**')
  expect(viewer.textContent).toContain('주간 소식')
  expect(viewer.textContent).toContain('https://example.org/news')
  expect(viewer.textContent).toContain('항목 · 요약')
  expect(viewer.textContent).toContain('HTML 내보내기')
  expect(viewer.textContent).not.toContain('CSV 내보내기')
  expect(viewer.textContent).toContain('7 내 작업')
  expect(viewer.textContent).toContain('로그인 자료를 보호하기 위해 이 글을 가렸습니다.')
})

it('취소만 되는 실행은 내 차례 카드와 보드에 취소 필요로 보인다', async () => {
  const { el, click } = await result({ '/inbox?project=p': t.cancel_inbox, '/projects/p/board': t.cancel_board })
  await click('홈')
  expect(el.querySelector('article.hv-card')?.textContent).not.toMatch(/승인|수정 요청/)
  expect.soft(el.querySelector('article.hv-card .hv-attention')?.textContent).toBe('● 취소 필요')
  await click('작업 보드')
  expect(el.querySelector('.hv-board button.hv-card .hv-attention')?.textContent).toBe('● 내 차례 · 취소 필요')
})

it('내 차례와 작업 보드의 기본 검사만 표시는 격자 너비로 늘어나지 않는다', async () => {
  const { el, click } = await result({ '/inbox?project=p': t.cancel_inbox })
  function checkBadge(selector: string) {
    const badge = [...el.querySelectorAll(selector + ' .hv-chip')].find(s => s.textContent === '기본 검사만')!
    expect.soft(getComputedStyle(badge).justifySelf).toBe('start')
  }
  await click('홈')
  checkBadge('article.hv-card')
  await click('작업 보드')
  checkBadge('.hv-board button')
})

it.each([
  ['evidence_missing', '이번 실행에서 연 페이지인지 확인할 수 없는 출처가 있습니다.'],
  ['required', '웹 페이지를 열었지만 출처가 없습니다.'],
  ['section', '출처에 적힌 항목이 결과물 틀에 없습니다.'],
  ['sections', '항목 이름이나 순서가 결과물 틀과 다릅니다.'],
  ['schema', '필수 항목, 글자 수 또는 자료 형식이 맞지 않습니다.']
] as const)('자동 다시 쓰기를 다 쓰면 내부 이름 대신 이유를 알린다 · %s', async (kind, message) => {
  const { el, click } = await result({ '/inbox?project=p': progress[kind] })
  await click('홈')
  const article = el.querySelector('article.hv-card')!
  expect.soft(article.textContent).not.toMatch(/sources|sections|body|evidence_id|haven_|custom\./)
  expect(article.textContent).toContain(message)
  expect([...article.querySelectorAll('button')].map(b => b.textContent)).toEqual(['재시도', '재개', '취소'])
})

it('시작 자료 손상 시 서버의 까닭과 취소만 남는다', async () => {
  const { el, click, request } = await result({ '/inbox?project=p': t.cancel_inbox })
  await click('홈')
  const article = el.querySelector('article.hv-card')!
  const [item] = t.cancel_inbox.items
  expect(article.textContent).toContain(item.reason.message)
  expect(article.textContent).toContain(item.task_name)
  expect(article.textContent).not.toMatch(internal)
  expect([...article.querySelectorAll('button')].map(b => b.textContent)).toEqual(['취소'])
  await click('취소', article)
  expect(request).toHaveBeenCalledWith('/runs/' + item.ref.id + '/cancel', 'POST')
})

it('팀 흐름의 검수 시작과 의견에도 대상 판의 이름과 검사 범위를 붙인다', () => {
  const rows = t.team_flow.items.filter(row => row.kind === 'review') as Page['items']
  const events = handoffs(rows, [], [], t.artifacts.artifacts as Artifact[])
  expect(events).toHaveLength(2)
  for (const event of events) {
    const html = renderToStaticMarkup(event.card)
    expect(html).toContain(t.created.name)
    expect(html).toContain('기본 검사만')
    expect(html).not.toMatch(internal)
  }
})

it('결과에서 해당 판의 승인 카드로 돌아가 수정 요청과 승인을 처리한다', async () => {
  const { el, click, button, request } = await result()
  await click('홈')
  await click('열기', el.querySelector('article')!)
  const viewer = el.querySelector('[aria-label="산출물 상세"]')!
  const status = viewer.querySelector('.hv-stack > span:not(.hv-meta)')
  expect.soft(status?.textContent).toBe('내 승인 대기')
  const move = button('승인 카드로 이동', viewer)
  expect.soft(status?.nextElementSibling === move).toBe(true)
  expect.soft(move.classList.contains('hv-primary')).toBe(true)
  expect([...el.querySelectorAll('button')].filter(b => b.textContent === '승인')).toHaveLength(1)
  await click('승인 카드로 이동', viewer)
  expect(el.querySelector('[aria-label="산출물 상세"]')).toBeNull()
  const card = el.querySelector('article')!
  expect(document.activeElement).toBe(card)
  await click('수정 요청', card)
  expect(card.querySelector('textarea')).toBeTruthy()
  await click('취소', card)
  expect(button('승인', card).disabled).toBe(false)
  await click('승인', card)
  expect(request).toHaveBeenCalledWith('/approvals/a-weekly/approve', 'POST', undefined)
})

it('취소만 가능하고 열린 승인 카드가 없으면 결과에서 승인 동작을 제공하지 않는다', async () => {
  const { el, click } = await result({ '/inbox?project=p': t.cancel_inbox })
  await click('산출물')
  const row = [...el.querySelectorAll('button')].find(b => b.querySelector('strong')?.textContent === t.created.name)!
  await act(async () => row.click())
  const viewer = el.querySelector('[aria-label="산출물 상세"]')!
  expect([...viewer.querySelectorAll('button')].map(b => b.textContent).join()).not.toMatch(/승인|수정 요청/)
})
