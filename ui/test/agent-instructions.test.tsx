import { act } from 'react'
import { expect, it, vi } from 'vitest'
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
  expect(panel.textContent).toContain('이 판은 에이전트에 전달되지 않았습니다.')
  expect(panel.textContent).not.toContain('지금은 지침이 적용되지 않습니다')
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
  button('최신 판 보기').focus()
  await click('최신 판 보기')
  expect(document.activeElement === panel.querySelector('textarea')).toBe(true)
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
  const { click, change, rules, panel, db, request, button } = await detail(states.first, {
    ['PUT ' + path]: Object.assign(Error(states.conflict.error), { status: 409 })
  })
  await change(rules, '내 규칙')
  db[path] = Error('연결이 끊겼습니다.')
  await click('저장')
  expect(panel.textContent).toContain('최신 판을 읽지 못했습니다')
  db[path] = states.delivered
  button('최신 판 보기').focus()
  await click('최신 판 보기')
  expect(document.activeElement === panel.querySelector('textarea')).toBe(true)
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

const inputs = (el: Element) => [...el.querySelectorAll<HTMLTextAreaElement>('section[aria-label="내 지침"] textarea')]
const offline = () => Error('연결이 끊겼습니다.')

it.each(['/agents', '/connectors', '/projects'])('저장과 %s 새로고침이 함께 실패해도 연결 복구 후 두 칸을 유지한다', async route => {
  const ui = await detail(states.first, { ['PUT ' + path]: offline() })
  await ui.change(ui.personality, '쓴 말투')
  await ui.change(ui.rules, '쓴 규칙')
  const before = ui.db[route]
  ui.db[route] = offline()
  await ui.click('저장')
  ui.db[route] = before
  await ui.click('다시 시도')
  if (route === '/projects') {
    await ui.click('관리·연동')
    await ui.click('상세 설정')
  }
  expect(inputs(ui.el).map(field => field.value)).toEqual(['쓴 말투', '쓴 규칙'])
})

it('저장하지 않아도 주기적 목록 읽기가 실패했다 돌아오면 적던 글이 남는다', async () => {
  vi.useFakeTimers()
  try {
    const ui = await detail(states.first)
    await ui.change(ui.rules, '내 초안')
    const agents = ui.db['/agents']
    ui.db['/agents'] = offline()
    await act(async () => vi.advanceTimersByTimeAsync(5100))
    ui.db['/agents'] = agents
    await act(async () => vi.advanceTimersByTimeAsync(5100))
    expect(inputs(ui.el)[1]?.value).toBe('내 초안')
  } finally {
    vi.useRealTimers()
  }
})

it.each(['상세 설정', '연동', '리서치 에이전트 모델 바꾸기'])('%s 왕복 후 초안을 복원하고 기준 판 변경을 알린다', async label => {
  const ui = await detail(states.first)
  await ui.change(ui.rules, '내 초안')
  await ui.click(label)
  ui.db[path] = states.delivered
  if (label === '연동') await ui.click('에이전트 목록')
  if (label.includes('모델')) await ui.click('관리·연동')
  await ui.click('상세 설정')
  expect(inputs(ui.el)[1]?.value).toBe('내 초안')
  expect(ui.button('저장').disabled).toBe(true)
  await ui.click('최신 판 보기')
  expect(ui.el.textContent).toContain(states.delivered.current.rules)
  expect(ui.button('저장').disabled).toBe(false)
})

it.each([false, true])('첫 저장에서 옛 글을 빼면 원문을 확인한 뒤에만 보낸다 (가져온 뒤 지움 %s)', async imported => {
  const url = '/agents/content/instructions'
  const ui = await detail(states.content_candidate, {
    '/agents/content/settings': states.content_settings, ['PUT ' + url]: states.saved_without_import
  })
  if (imported) await ui.click('내 지침으로 가져오기')
  const mine = states.saved_without_import.current.personality
  await ui.change(ui.personality, mine)
  await ui.click('저장')
  expect(ui.request.mock.calls.some(([, m]) => m === 'PUT')).toBe(false)
  expect(ui.panel.textContent).toContain('이 글은 저장한 뒤 더 이상 적용되지 않습니다')
  expect(ui.panel.textContent).toContain(states.content_candidate.import_candidate.text)
  await ui.click('돌아가기')
  expect(ui.personality.value).toBe(mine)
  await ui.click('저장')
  await ui.click('가져오지 않고 저장')
  expect(ui.request).toHaveBeenCalledWith(url, 'PUT', { personality: mine, rules: '', base_revision: 0 })
})

it('옛 글이 없으면 첫 판도 옛 글을 언급하지 않는다', async () => {
  const { panel } = await detail(states.failed_without_legacy, { '/agents/performance/settings': states.no_legacy_settings })
  expect(panel.textContent).not.toContain('답변 형식에 적어 둔')
})

it('옛 글이 남아 있고 두 번째 전달도 실패하면 적용 종료를 알린다', async () => {
  const { panel } = await detail(states.second_failed, { '/agents/content/settings': states.content_settings })
  expect(panel.textContent).toContain('답변 형식에 적어 둔 에이전트별 글도 적용되지 않습니다')
})

it('에이전트별 초안을 구분하고 저장한 초안은 다음 판을 가리지 않는다', async () => {
  const ui = await detail(states.first, {
    '/agents': { agents: [agent, { ...agent, id: 'content', name: '콘텐츠 에이전트' }] },
    '/agents/content/instructions': states.never_saved,
    ['PUT ' + path]: states.delivered
  })
  await ui.change(ui.personality, states.delivered.current.personality)
  await ui.change(ui.rules, states.delivered.current.rules)
  const other = ui.el.querySelector('section[aria-label="콘텐츠 에이전트"]')!
  await ui.click('상세 설정', other)
  expect(inputs(other).map(f => f.value)).toEqual(['', ''])
  await ui.change(inputs(other)[1], '별도 규칙')
  await ui.click('상세 설정')
  expect(inputs(ui.el)[1].value).toBe(states.delivered.current.rules)
  await ui.click('저장')
  ui.db[path] = states.redelivered
  await ui.click('상세 설정', other)
  expect(inputs(other)[1].value).toBe('별도 규칙')
  await ui.click('상세 설정')
  expect(inputs(ui.el)[0].value).toBe(states.redelivered.current.personality)
  expect(ui.el.textContent).not.toContain('최신 판 보기')
})

it('다시 연 초안에 저장하지 않았음을 표시하고 저장 없이 버린다', async () => {
  const ui = await detail(states.first)
  await ui.change(ui.rules, '적던 규칙')
  await ui.click('상세 설정')
  await ui.click('상세 설정')
  expect(ui.el.textContent).toContain('저장하지 않은 글입니다')
  await ui.click('적던 글 버리기')
  expect(ui.el.textContent).not.toContain('저장하지 않은 글입니다')
  expect(inputs(ui.el)[1].value).toBe('')
  expect(ui.request.mock.calls.some(([, method]) => method === 'PUT')).toBe(false)
})

it.each([false, true])('충돌 뒤 적던 글을 버리면 최신 판이 남고 저장을 다시 할 수 있다 (미리 보기 %s)', async shown => {
  const ui = await detail(states.first, { ['PUT ' + path]: Object.assign(Error(states.conflict.error), { status: 409 }) })
  await ui.change(ui.rules, '적던 규칙')
  ui.db[path] = states.delivered
  await ui.click('저장')
  if (shown) await ui.click('최신 판 보기')
  await ui.click('적던 글 버리기')
  expect(ui.panel.textContent).not.toMatch(/다른 창|최신 판 보기|적던 글 버리기|저장하지 않은/)
  expect(ui.personality.value).toBe(states.delivered.current.personality)
  expect(ui.rules.value).toBe(states.delivered.current.rules)
  await ui.click('상세 설정')
  await ui.click('상세 설정')
  expect(inputs(ui.el)[1].value).toBe(states.delivered.current.rules)
  await ui.change(inputs(ui.el)[1], '새로운 규칙')
  expect(ui.button('저장').disabled).toBe(false)
})

it.each(['응답 유실 후 다시 열기', '409 후 다시 읽기'])('%s에서 두 칸이 같으면 초안과 충돌 표시를 지운다', async mode => {
  const failure = mode.startsWith('409') ? Object.assign(Error(states.conflict.error), { status: 409 }) : offline()
  const ui = await detail(states.first, { ['PUT ' + path]: failure })
  await ui.change(ui.personality, states.delivered.current.personality)
  await ui.change(ui.rules, states.delivered.current.rules)
  ui.db[path] = states.delivered
  await ui.click('저장')
  if (!mode.startsWith('409')) {
    await ui.click('상세 설정')
    await ui.click('상세 설정')
  }
  expect(ui.el.textContent).not.toMatch(/다른 창에서 먼저|적던 글 버리기|저장하지 않은/)
  ui.db[path] = states.redelivered
  await ui.click('상세 설정')
  await ui.click('상세 설정')
  expect(inputs(ui.el)[0].value).toBe(states.redelivered.current.personality)
  expect(ui.el.textContent).not.toContain('최신 판 보기')
})

it('이전 판이 실려 있으면 옛 글이 적용되지 않는다고 단정하지 않는다', async () => {
  const { panel } = await detail(states.failed)
  expect(panel.textContent).toContain('2판이 실려 있습니다')
  expect(panel.textContent).not.toContain('답변 형식에 적어 둔 에이전트별 글도 적용되지 않습니다')
})
