import { act } from 'react'
import { expect, it } from 'vitest'
import states from './agent-instruction-states.json'
import { agent, workspace } from './workspace'

const path = '/agents/researcher/instructions'
const settings = '/agents/researcher/settings'
async function detail(view: { agent: string }, extra: Record<string, unknown> = {}) {
  const ui = await workspace({
    '/agents': { agents: [{ ...agent, id: view.agent }] },
    ['/agents/' + view.agent + '/instructions']: view,
    [settings]: states.agent_settings,
    ...extra
  })
  await ui.click('관리·연동')
  await ui.click('상세 설정')
  const panel = ui.el.querySelector<HTMLElement>('section[aria-label="내 지침"]')
  expect(panel).toBeTruthy()
  const [personality, rules] = panel!.querySelectorAll('textarea')
  return { ...ui, panel: panel!, personality, rules }
}

it('저장한 적이 없으면 판 기록과 빈 저장을 막고 적용 시점을 알린다', async () => {
  const { panel, button } = await detail(states.never_saved)
  expect(panel.textContent).toContain('저장한 적 없음')
  expect(panel.textContent).toContain('새 대화와 새로 시작하는 작업부터 적용됩니다. 진행 중인 대화에는 바로 반영되지 않고, 진행 중인 작업에는 다음 작업 단계나 검수부터 반영될 수 있습니다.')
  expect(panel.textContent).toContain('순서·검사·승인·도구 권한은 지침으로 바뀌지 않습니다.')
  for (const name of ['저장', '비우기', '판 기록']) expect(button(name).disabled).toBe(true)
})

it('옛 글은 가져와 옮길 수 있고 고르는 항목을 저장해도 사라지지 않는다', async () => {
  const { el, click, change, personality, rules, request, panel } = await detail(states.import_candidate, {
    ['PUT ' + settings]: states.agent_settings, ['PUT ' + path]: states.first_failed
  })
  const text = states.import_candidate.import_candidate.text
  expect(el.textContent).not.toContain('어조·길이')
  expect(el.querySelectorAll('textarea')).toHaveLength(2)
  await change(el.querySelector<HTMLSelectElement>('form select')!, 'true')
  await click('답변 형식 저장')
  expect(request).toHaveBeenCalledWith(settings, 'PUT', {
    response_format: { conclusion_first: true, custom_instructions: text }
  })
  expect(panel.textContent).toContain(text)
  expect(panel.textContent).toContain('저장하기 전까지')
  await click('내 지침으로 가져오기')
  expect(personality.value).toBe(text)
  await change(personality, '')
  await change(rules, text)
  expect(request.mock.calls.some(([p, m]) => p === path && m === 'PUT')).toBe(false)
  await change(rules, '')
  await change(personality, text)
  await click('저장')
  expect(request).toHaveBeenCalledWith(path, 'PUT', { personality: text, rules: '', base_revision: 0 })
  expect(panel.textContent).not.toContain('가져오기')
  expect(panel.textContent).toContain('지금은 지침이 적용되지 않습니다')
  expect(panel.textContent).toContain('저장한 판은 남아 있습니다')
})

it('전달된 판의 두 칸과 시각을 보이고 각 칸의 글자 수를 따로 검사한다', async () => {
  const { panel, personality, rules, change, button } = await detail(states.delivered)
  expect(personality.value).toBe(states.revision.personality)
  expect(rules.value).toBe(states.revision.rules)
  expect(panel.querySelector('time')?.dateTime).toBe(states.revision.saved_at)
  expect(panel.textContent).not.toContain('다시 전달')
  expect(button('저장').disabled).toBe(true)
  const limit = states.delivered.max_length
  for (const field of [personality, rules]) {
    await change(field, '😀'.repeat(limit + 1))
    expect(panel.textContent).toContain('1자 초과')
    expect(button('저장').disabled).toBe(true)
    await change(field, '😀'.repeat(limit))
    expect(panel.textContent).toContain('0자 남음')
    expect(button('저장').disabled).toBe(false)
  }
})

it('비우기는 확인 뒤에만 저장하고 빈 판을 남긴다', async () => {
  const { click, panel, request, button } = await detail(states.redelivered, { ['PUT ' + path]: states.cleared })
  await click('비우기')
  expect(request.mock.calls.some(([, method]) => method === 'PUT')).toBe(false)
  await click('비우기 확인')
  expect(request).toHaveBeenCalledWith(path, 'PUT', { personality: '', rules: '', base_revision: 3 })
  expect(panel.textContent).toContain('4판 · 비어 있음')
  expect(button('비우기').disabled).toBe(true)
})

it('판 기록에서 옛 판의 두 칸을 보고 지금 판을 기준으로 되돌린다', async () => {
  const { click, panel, request, rules } = await detail(states.cleared, {
    [path + '/2']: states.revision, ['POST ' + path + '/restore']: states.restored
  })
  await click('판 기록')
  expect(panel.textContent).toContain(states.cleared.revisions[2].first_line)
  await click('2판 보기')
  expect(panel.textContent).toContain(states.revision.rules)
  expect(panel.textContent).toContain('새 판')
  await click('이 판으로 되돌리기')
  expect(request).toHaveBeenCalledWith(path + '/restore', 'POST', { revision: 2, base_revision: 4 })
  expect(rules.value).toBe(states.revision.rules)
  expect(panel.textContent).toContain('5판')
})

it('실린 판과 저장한 판이 다르면 둘 다 알리고 다시 전달해도 초안은 남긴다', async () => {
  let finish!: (value: unknown) => void
  const { panel, click, button, change, rules } = await detail(states.failed, {
    ['POST ' + path + '/deliver']: () => new Promise(resolve => { finish = resolve })
  })
  expect(panel.textContent).toContain('3판')
  expect(panel.textContent).toContain('2판')
  expect(panel.textContent).toContain(states.failed.delivery.message)
  expect(panel.textContent).toContain('예전 지침이 계속 적용될 수 있습니다')
  await change(rules, '내 초안')
  await click('다시 전달')
  expect(button('저장').disabled).toBe(true)
  await act(async () => finish(states.redelivered))
  expect(panel.textContent).not.toContain('다시 전달')
  expect(rules.value).toBe('내 초안')
})

it.each([states.changed_outside, states.broken_marks])('외부 변경 때 판을 단정하지 않고 권한에 따라 다시 전달을 보인다 #$delivery.can_redeliver', async view => {
  const { panel } = await detail(view)
  expect(panel.textContent).toContain(view.delivery.message)
  expect(panel.textContent).toContain('예전 지침이 계속 적용될 수 있습니다')
  expect(panel.textContent).not.toContain('지금은 지침이 적용되지 않습니다')
  expect([...panel.querySelectorAll('button')].some(b => b.textContent === '다시 전달')).toBe(view.delivery.can_redeliver)
})

it('기록 손상은 저장 전과 다르며 저장하거나 비울 수 없다', async () => {
  const { panel, button } = await detail(states.unreadable)
  expect(panel.textContent).toContain(states.unreadable.instruction_error)
  expect(panel.textContent).not.toMatch(/저장한 적 없음|다른 창|저장한 판은 남아/)
  expect(button('저장').disabled).toBe(true)
  expect(button('비우기').disabled).toBe(true)
})

it('다른 창의 409 뒤에 내 두 칸을 보존하고 최신 글을 직접 비교한 뒤 저장한다', async () => {
  const { click, change, personality, rules, panel, db, button, request } = await detail(states.first, {
    ['PUT ' + path]: Object.assign(Error(states.conflict.error), { status: 409 })
  })
  await change(personality, states.failed.current.personality)
  await change(rules, '내 규칙')
  db[path] = states.delivered
  await click('저장')
  expect(panel.textContent).toContain('다른 창에서 먼저 저장했습니다')
  expect(button('저장').disabled).toBe(true)
  await click('최신 판 보기')
  expect(panel.textContent).toContain(states.delivered.current.rules)
  expect(personality.value).toBe(states.failed.current.personality)
  expect(rules.value).toBe('내 규칙')
  await change(rules, '')
  db['PUT ' + path] = states.redelivered
  await click('저장')
  expect(request).toHaveBeenCalledWith(path, 'PUT', {
    personality: states.redelivered.current.personality, rules: '', base_revision: 2
  })
})

it('409 뒤 최신 판을 읽지 못해도 쓴 글을 보존하고 읽기만 다시 시도한다', async () => {
  const { click, change, rules, panel, db, request } = await detail(states.first, {
    ['PUT ' + path]: Object.assign(Error(states.conflict.error), { status: 409 })
  })
  await change(rules, '내 규칙')
  db[path] = Error('연결이 끊겼습니다.')
  await click('저장')
  expect(panel.textContent).toContain('최신 판을 읽지 못했습니다')
  db[path] = states.delivered
  await click('최신 판 보기')
  expect(panel.textContent).toContain(states.delivered.current.rules)
  expect(rules.value).toBe('내 규칙')
  expect(request.mock.calls.filter(([, m]) => m === 'PUT')).toHaveLength(1)
})

it('옛 글을 다시 읽지 못하면 답변 형식을 덮어쓰지 않는다', async () => {
  const { click, db, request, el } = await detail(states.import_candidate)
  db[settings] = Error('연결이 끊겼습니다.')
  await click('답변 형식 저장')
  expect(el.textContent).toContain('연결이 끊겼습니다.')
  expect(request.mock.calls.some(([, m]) => m === 'PUT')).toBe(false)
})
