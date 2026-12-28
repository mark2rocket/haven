import { act } from 'react'
import { expect, it, vi } from 'vitest'
import catalog from '../../plugin/haven_marketing/playbooks/catalog.json'
import states from './board-states.json'
import progress from './custom-task-progress.json'
import real from './pipeline-screen.json'
import { workspace } from './workspace'

// 실제 Hermes e2e(scripts/e2e-ui.sh --pipeline)에서 받은 작업 보드 응답만 쓴다.
const agents = [['cmo', 'CMO 에이전트'], ['researcher', '리서치 에이전트'], ['performance', '퍼포먼스 에이전트'],
  ['content', '콘텐츠 에이전트']].map(([id, name]) => ({ id, name, profile: 'haven-' + id, installed: true, access: [], builtin: true }))
const desktop = { embedded: false, chat: async () => 's' }
async function board(cards: object[]) {
  const app = await workspace({ '/projects/p/board': { cards }, '/playbooks': catalog, '/agents': { agents },
    '/threads?project=p': { threads: [] } }, desktop)
  await app.click('작업 보드', app.el.querySelector('.hv-sidebar')!)
  return app
}
const heads = (el: Element) => [...el.querySelectorAll('.hv-board h2')].map((h) => h.textContent)
const lane = (el: Element, name: string) => el.querySelector(`.hv-board section[aria-label="${name}"]`)!

it('실패한 실행은 멈춘 검수 열에 실패로 남고 사이드바 개수와 열 개수가 같다', async () => {
  const { el, request } = await board(real.board.cards)
  expect(heads(el)).toEqual(['준비 0', '기획 0', '진행중 0', '검수 1', '완료 2'])
  expect(el.querySelector('[aria-label="작업 보드 열별 개수"]')!.textContent).toBe('준비0기획0진행중0검수1완료2')
  expect(request).not.toHaveBeenCalledWith('/api/plugins/kanban/board')
  expect(el.querySelector('.hv-drawer')).toBeNull()
  const failed = lane(el, '검수').querySelector('button')!
  // 기존 칸반처럼 마지막 갱신 일시(월·일 시:분)를 함께 보인다.
  expect(failed.textContent).toMatch(/^브리프 만들기CMO 에이전트⚠ 실패멈춘 단계: 브리프 승인 · \d+\. \d+\. (오전|오후) \d+:\d\d파이프라인: 기획브리프$/)
  // 끝난 실행의 실패에는 내 차례도 주황도 없다.
  expect(el.querySelector('.hv-board .hv-attention')).toBeNull()
  expect(el.querySelector('.hv-lanes .hv-attention')).toBeNull()
  expect([...lane(el, '완료').querySelectorAll('button strong')].map((s) => s.textContent)).toEqual(['리서치', '브리프 만들기'])
  await act(async () => failed.click())
  const drawer = el.querySelector('[aria-label="카드 상세"]')!
  expect(drawer.textContent).toContain('오류가 발생해 작업을 마치지 못했습니다.')
  expect(drawer.textContent).not.toMatch(/brief\.create|정의가 없다/)
})

it('에이전트별로 거르면 그 에이전트의 카드만 열에 남는다', async () => {
  const { el, click } = await board(real.board.cards)
  await click('리서치 에이전트', el.querySelector('[aria-label="에이전트별 보기"]')!)
  expect(heads(el)).toEqual(['준비 0', '기획 0', '진행중 0', '검수 0', '완료 1'])
  await click('전체', el.querySelector('[aria-label="에이전트별 보기"]')!)
  expect(heads(el)).toEqual(['준비 0', '기획 0', '진행중 0', '검수 1', '완료 2'])
})

it.each([
  ['planning', '기획', '지금: 조사 질문 확정'],
  ['working', '진행중', '지금: 브리프 초안'],
  ['done', '완료', '완료 · ']
] as const)('실제 %s 카드는 %s 열에 단계와 함께 보인다', async (key, name, text) => {
  const { el } = await board([real[key]])
  expect(lane(el, name).querySelector('button')!.textContent).toContain(text)
  expect(el.querySelector('.hv-attention')).toBeNull()
})

it('승인을 기다리는 카드만 주황 내 차례이고 열 이름과 개수는 칠하지 않는다', async () => {
  const { el } = await board([real.review])
  const head = lane(el, '검수').querySelector('h2')!
  expect(head.textContent).toBe('검수 1 ●')
  expect(head.classList.contains('hv-attention')).toBe(false)
  expect(head.querySelector('.hv-attention')?.getAttribute('aria-label')).toBe('내 차례 있음')
  const card = lane(el, '검수').querySelector('button')!
  expect(card.className).toBe('hv-card')
  expect(card.querySelector('.hv-attention')!.textContent).toBe('● 내 차례 · 승인 대기')
  expect(el.querySelector('.hv-lanes li:nth-child(4)')!.textContent).toBe('검수● 1')
})

it('확인 필요에서 실패한 카드로 이동하고 원문만 새 CMO 대화에 채운다', async () => {
  const { card, run } = states.failed
  const chat = vi.fn()
  const { el, click, request, button } = await workspace({
    '/projects/p/board': { cards: [card, ...states.board.cards] },
    '/projects/p/runs': { runs: [run] }, '/agents': { agents }, '/threads?project=p': { threads: [] }
  }, { embedded: false, chat })
  const side = el.querySelector('.hv-sidebar')!
  const main = el.querySelector('.hv-work')!
  expect(main.textContent).toContain('내 차례 0건')
  expect(button('확인 필요 1건', side).classList.contains('hv-attention')).toBe(false)
  await click('확인 필요 1건', main)
  expect(lane(el, '준비').querySelector('button[aria-expanded=true]')?.textContent).toContain('⚠ 실패')
  expect(el.querySelector('.hv-drawer')?.textContent).not.toContain(card.reason.message)
  await click('닫기')
  await click('확인 필요 1건', side)
  await click('같은 요청으로 다시 위임')
  expect(el.querySelector('.hv-conversation h2')?.textContent).toBe('CMO 에이전트 · 새 대화')
  expect(el.querySelector('textarea')?.value).toBe('  새 캠페인  브리프를 써 주세요.\n할인은 빼 주세요.  ')
  expect(chat).not.toHaveBeenCalled()
  expect(request.mock.calls.filter(([, method]) => method === 'POST')).toEqual([])
})

it('처음 요청 글이 없는 실패는 채팅 안내만 보인다', async () => {
  const { el, click } = await workspace({
    '/projects/p/board': progress.ended.board, '/projects/p/runs': progress.ended.runs
  })
  await click('확인 필요 1건')
  expect(el.textContent).toContain('채팅에서 CMO 에이전트에게 다시 요청하세요.')
  expect(el.textContent).not.toContain('같은 요청으로 다시 위임')
})

it('실패가 없으면 확인 필요를 표시하지 않는다', async () => {
  const { el } = await board(states.board.cards)
  expect(el.textContent).not.toContain('확인 필요')
})

it('실패가 여러 건이면 확인 필요를 누를 때마다 다음 실패 상세를 연다', async () => {
  const { el, click } = await board([states.failed.card, ...real.board.cards])
  const side = el.querySelector('.hv-sidebar')!
  for (const column of ['준비', '검수', '준비']) {
    await click('확인 필요 2건', side)
    expect(lane(el, column).querySelector('[aria-expanded=true]')?.textContent).toContain('⚠ 실패')
    expect(document.activeElement).toBe(el.querySelector('.hv-drawer h2'))
  }
})
