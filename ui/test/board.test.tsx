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
const tasks = [
  'triage',
  'todo',
  'scheduled',
  'ready',
  'running',
  'running',
  'triage',
  'review',
  'blocked',
  'blocked',
  'blocked',
  'blocked',
  'blocked',
  'done'
]
const kinds = ['dependency', 'capability', 'transient', 'needs_input', null]
const cards = tasks.map((s, i) => ({
  ...base,
  run_id: 'r' + i,
  kanban_task_id: 't' + i,
  status: i === 13 ? 'succeeded' : i === 6 ? 'waiting_human' : i === 4 || i === 5 ? 'running' : 'queued',
  tag: i === 5 ? 'stalled' : i === 6 ? 'input_needed' : null
}))
const fixtures = {
  '/projects/p/board': {
    cards: [...cards, { ...base, run_id: 'alone', kanban_task_id: null, status: 'cancelled', tag: null }]
  },
  '/api/plugins/kanban/board': {
    columns: [
      { tasks: tasks.map((status, i) => ({ id: 't' + i, status, block_kind: kinds[i - 8] ?? null })) }
    ]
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
it('다섯 열에서 두 번째 게이트와 정체가 우선하고 사유 없는 막힘도 내 차례다', async () => {
  const { el, click, request, button } = await workspace(fixtures)
  await click('홈')
  expect(el.textContent).toContain('300초')
  await click('칸반')
  expect([...el.querySelectorAll('.hv-board h2')].map((x) => x.textContent)).toEqual([
    '● 대기 4',
    '● 진행 1',
    '● 내 차례 5',
    '● 막힘 3',
    '● 완료 2'
  ])
  expect(el.textContent).not.toMatch(/fetch|stalled|triage|needs_input|research.run/)
  const lane = el.querySelector('section[aria-label="내 차례"]')!
  const open = async (i: number) => {
    await act(async () => lane.querySelectorAll('button')[i].click())
  }
  await open(0)
  expect(el.textContent).not.toContain('건너뛰기')
  await click('재시도')
  await click('취소')
  expect(request).toHaveBeenCalledWith('/runs/r5/retry-step', 'POST')
  expect(request).toHaveBeenCalledWith('/runs/r5/cancel', 'POST')
  await click('닫기')
  expect(document.activeElement).toBe(lane.querySelector('button'))
  await open(1)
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

it('작업자가 입력을 기다리며 막힌 실패와 카드 없이 끝난 실패를 구분한다', async () => {
  const failed = { ...base, status: 'failed', tag: null }
  const { el, click } = await workspace({
    ...fixtures,
    '/projects/p/board': {
      cards: [
        { ...failed, run_id: 'worker', kanban_task_id: 't11' },
        { ...failed, run_id: 'local', kanban_task_id: null }
      ]
    }
  })
  await click('칸반')
  expect(el.querySelector('section[aria-label="내 차례"] button')?.textContent).toContain('입력 필요')
  expect(el.querySelector('section[aria-label="완료"] button')?.textContent).toContain('실패')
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
  await click('칸반')
  await act(async () =>
    el.querySelectorAll<HTMLButtonElement>('section[aria-label="내 차례"] button')[1].click()
  )
  await click('검사 결과')
  const drawer = el.querySelector('.hv-drawer')!
  expect(drawer.textContent).not.toContain('researcher')
  expect(drawer.textContent?.match(/리서치 에이전트에게는/g)).toHaveLength(3)
})
