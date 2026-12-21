import { act } from 'react'
import { expect, it } from 'vitest'
import catalog from '../../plugin/haven_marketing/playbooks/catalog.json'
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
  const failed = lane(el, '검수').querySelector('button')!
  // 기존 칸반처럼 마지막 갱신 일시(월·일 시:분)를 함께 보인다.
  expect(failed.textContent).toMatch(/^브리프 만들기CMO 에이전트⚠ 실패멈춘 단계: 브리프 승인 · \d+\. \d+\. (오전|오후) \d+:\d\d파이프라인: 기획브리프$/)
  // 다시 시도할 길이 없는 실패에는 내 차례도 주황도 없다.
  expect(el.querySelector('.hv-board .hv-attention')).toBeNull()
  expect(el.querySelector('.hv-lanes .hv-attention')).toBeNull()
  expect([...lane(el, '완료').querySelectorAll('button strong')].map((s) => s.textContent)).toEqual(['리서치', '브리프 만들기'])
  await act(async () => failed.click())
  const drawer = el.querySelector('[aria-label="카드 상세"]')!
  expect(drawer.textContent).toContain('실패한 실행입니다. 다시 하려면 새로 위임하세요.')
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
