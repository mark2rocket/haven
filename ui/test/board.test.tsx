import { act } from 'react'
import { it, expect } from 'vitest'
import { workspace } from './workspace'
const updated_at = '2026-12-01T00:00:00Z'
const base = {
  agent: 'researcher',
  playbook_id: 'research.run',
  step: 'fetch',
  updated_at,
  artifacts: [],
  reason: null
}
// 서버(board_lanes)가 정한 열·표시를 그대로 싣는다. 열 규칙 자체는 plugin/tests/test_board_lanes.py 가 본다.
const placed = (lane: string, flag: string | null, turn: boolean) => ({ lane, flag, turn, block_kind: null, step_known: true })
const cards = [
  { ...base, run_id: 'r5', kanban_task_id: 't5', status: 'running', tag: 'stalled', ...placed('working', 'stalled', true) },
  { ...base, run_id: 'r6', kanban_task_id: 't6', status: 'waiting_human', tag: 'input_needed', ...placed('planning', null, true) }
]
const fixtures = {
  '/projects/p/board': {
    cards: [...cards, { ...base, run_id: 'alone', kanban_task_id: null, status: 'cancelled', tag: null, ...placed('done', 'cancelled', false) }]
  },
  '/playbooks': {
    playbooks: [{ id: 'research.run', title: '리서치', steps: [{ key: 'fetch', title: '출처 읽기' }] }]
  },
  '/inbox?project=p': {
    items: [
      {
        ...base,
        tag: 'stalled',
        ref: { id: 'r5' },
        since: updated_at,
        stall: { threshold_seconds: 300 },
        actions: ['retry-step', 'cancel']
      },
      {
        ...base,
        tag: 'input_needed',
        ref: { id: 'r6' },
        since: updated_at,
        reason: { message: '읽기 권한이 없습니다.' },
        actions: ['resume', 'skip-step', 'cancel']
      }
    ]
  },
  '/runs/r6': {
    id: 'r6',
    args: { request: '시장 조사' },
    steps: [{ step_key: 'fetch', status: 'failed', attempt: 2 }]
  },
  'POST /runs/r5/retry-step': {},
  'POST /runs/r5/cancel': {},
  'POST /runs/r6/skip-step': {},
  'POST /runs/r6/resume': {}
}
it('작업 보드의 카드에서 내 차례를 처리하고 닫으면 카드로 초점이 돌아온다', async () => {
  const { el, click, request, button } = await workspace(fixtures)
  await click('홈')
  expect(el.textContent).toContain('300초')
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
  expect(request).toHaveBeenCalledWith('/runs/r5/retry-step', 'POST')
  expect(request).toHaveBeenCalledWith('/runs/r5/cancel', 'POST')
  await click('닫기')
  expect(document.activeElement).toBe(el.querySelector('section[aria-label="진행중"] button'))
  await open('기획')
  expect(el.textContent).toContain('읽기 권한이 없습니다.')
  await click('건너뛰기')
  expect(request).toHaveBeenCalledWith('/runs/r6/skip-step', 'POST')
  await click('답하기')
  await click('입력을 고쳐 재개')
  expect(request).toHaveBeenCalledWith('/runs/r6/resume', 'POST', {
    args: { request: '시장 조사', urls: [] }
  })
  await click('검사 결과')
  expect(el.textContent).toContain('실패 · 시도 2회')
  expect(button('재개').disabled).toBe(false)
})

it('권한이 없어 멈춘 단계의 검사 결과와 카드 모두 에이전트 이름을 쓴다', async () => {
  const message = 'researcher 에게는 ego 브라우저 읽기 권한이 없다.'
  const { el, click } = await workspace({
    ...fixtures,
    '/inbox?project=p': { items: [{ ...fixtures['/inbox?project=p'].items[1], reason: { message } }] },
    '/runs/r6': {
      steps: [
        { step_key: 'fetch', status: 'failed', attempt: 1, error: { message } },
        { step_key: 'retry', status: 'failed', attempt: 2, error: message }
      ]
    }
  })
  await click('작업 보드')
  await act(async () => el.querySelector<HTMLButtonElement>('section[aria-label="기획"] button')!.click())
  await click('검사 결과')
  const drawer = el.querySelector('.hv-drawer')!
  expect(drawer.textContent).not.toContain('researcher')
  expect(drawer.textContent?.match(/리서치 에이전트에게는/g)).toHaveLength(3)
})
