import { act } from 'react'
import { it, expect } from 'vitest'
import { agent, workspace } from './workspace'
import real from './pipeline-screen.json'
import states from './board-states.json'
// 작업 보드·인박스·실행 응답은 플러그인이 실제로 낸 것(plugin/tests/test_board_lanes.py 가 쓰고 잠근다).
// 단계 제목은 실제 Hermes e2e에서 받은 파이프라인 응답의 플레이북에서 온다.
const playbooks = real.list.pipelines.flatMap((pipe) => pipe.playbooks)
const agents = [
  { ...agent, id: 'cmo', name: 'CMO 에이전트', profile: 'haven-cmo' },
  agent
]
const fixtures = {
  '/agents': { agents },
  '/projects/p/board': states.board,
  '/playbooks': { playbooks },
  '/inbox?project=p': states.inbox,
  '/runs/r-input': states.input,
  'POST /runs/r-stalled/retry-step': {},
  'POST /runs/r-stalled/cancel': {},
  'POST /runs/r-input/skip-step': {},
  'POST /runs/r-input/resume': {}
}
it('작업 보드의 카드에서 내 차례를 처리하고 닫으면 카드로 초점이 돌아온다', async () => {
  const { el, click, request, button } = await workspace(fixtures)
  await click('홈')
  expect(el.textContent).toContain(states.inbox.items[1].stall!.threshold_seconds + '초')
  await click('작업 보드')
  expect(request).not.toHaveBeenCalledWith('/api/plugins/kanban/board')
  expect(el.textContent).not.toMatch(/fetch|stalled|triage|needs_input|research.run/)
  const open = async (lane: string) => {
    await act(async () => el.querySelector<HTMLButtonElement>(`section[aria-label="${lane}"] button`)!.click())
  }
  await open('진행중')
  expect(el.textContent).not.toContain('건너뛰기')
  await click('재시도')
  await click('취소')
  expect(request).toHaveBeenCalledWith('/runs/r-stalled/retry-step', 'POST')
  expect(request).toHaveBeenCalledWith('/runs/r-stalled/cancel', 'POST')
  await click('닫기')
  expect(document.activeElement).toBe(el.querySelector('section[aria-label="진행중"] button'))
  await open('기획')
  expect(el.textContent).toContain('리서치 에이전트에게는 내장 브라우저 읽기 권한이 없다.')
  await click('건너뛰기')
  expect(request).toHaveBeenCalledWith('/runs/r-input/skip-step', 'POST')
  await click('답하기')
  await click('입력을 고쳐 재개')
  expect(request).toHaveBeenCalledWith('/runs/r-input/resume', 'POST', {
    args: { request: states.input.args.request, urls: [] }
  })
  await click('검사 결과')
  expect(el.textContent).toContain('실패 · 시도 2회')
  expect(button('재개').disabled).toBe(false)
})

it('권한이 없어 멈춘 단계의 검사 결과와 카드 모두 에이전트 이름을 쓴다', async () => {
  const { el, click } = await workspace(fixtures)
  await click('작업 보드')
  await act(async () => el.querySelector<HTMLButtonElement>('section[aria-label="기획"] button')!.click())
  await click('검사 결과')
  const drawer = el.querySelector('.hv-drawer')!
  expect(drawer.textContent).not.toContain('researcher')
  expect(drawer.textContent).toContain('리서치 에이전트에게는 내장 브라우저 읽기 권한이 없다.')
})
