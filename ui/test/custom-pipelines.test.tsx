import { act } from 'react'
import { expect, it, vi } from 'vitest'
import real from './custom-pipelines.json'
import tasks from './custom-task-states.json'
import { card, workspace } from './workspace'

// 플러그인이 낸 실제 응답만 쓴다(plugin/tests/test_custom_pipelines.py 의 HAVEN_WRITE_UI_FIXTURES).
const LIST = '/pipelines?project=p&include_archived=true'
const { flow } = real
const id = flow.created.id
const reread = `/pipelines/${id}?project=p`
const withFlow = { ...real.list, pipelines: [...real.list.pipelines, flow.created] }
const internal = /custom-[0-9a-f]|brief\.create|strategy\.build|copy\.write|research\.run|lift\.design/
const chatting = { '/threads?agent=haven-cmo&project=p': { threads: [] }, '/threads?project=p': { threads: [] },
  '/projects/p/evidence': { evidence: [] } }
const lost = () => Error('응답을 받지 못했습니다')
const refused = (body: { error: string }) => Object.assign(Error(body.error), { status: 409 })
async function screen(extra: Record<string, unknown> = {}, options = {}) {
  const app = await workspace({
    [LIST]: real.list, '/agents': real.agents, '/settings': real.settings, '/playbooks': real.catalog,
    ...chatting, ...extra
  }, options)
  await app.click('파이프라인')
  return app
}
const panel = (el: Element) => el.querySelector('[aria-label="파이프라인 상세"], [aria-label="새 파이프라인"]')!
const group = (el: Element, label: string) => el.querySelector(`[aria-label="${label}"]`)!
const sent = (request: ReturnType<typeof vi.fn>, method: string) => request.mock.calls.filter((c) => c[1] === method)
async function openEditor(app: Awaited<ReturnType<typeof screen>>) {
  await act(async () => card(app.el, '가을 기획').click())
  await app.click('이름·작업 고치기', panel(app.el))
}
// 실제 고친 응답(flow.edited)과 같은 내용이 되게 고친다: 빼기, 순서 올리기, 더하기 둘.
async function editToEdited(app: Awaited<ReturnType<typeof screen>>) {
  const [name, description] = panel(app.el).querySelectorAll('input')
  await app.change(name, flow.edited.name)
  await app.change(description, flow.edited.description)
  await app.click('콘텐츠 기획 빼기', panel(app.el))
  await app.click('전략 만들기 위로', panel(app.el))
  for (const title of ['리서치', '카피·원고']) {
    const pick = panel(app.el).querySelector('select')!
    await app.change(pick, real.catalog.playbooks.find((b) => b.title === title)!.id)
    await app.click('작업 더하기', panel(app.el))
  }
}

it('카드를 Haven 기본과 내 파이프라인 두 묶음으로 보이고 보관한 것과 읽지 못한 것을 가른다', async () => {
  const { el } = await screen()
  expect([...group(el, 'Haven 기본').children].map((c) => c.querySelector('strong')!.textContent))
    .toEqual(['기획', '리서치', '미디어믹스', '컨텐츠 제작', '분석', '대시보드'])
  const mine = [...group(el, '내 파이프라인').children]
  expect(mine.map((c) => c.querySelector('strong')!.textContent)).toEqual(['실험 설계', '여름 기획', '읽을 수 없는 파이프라인', '+ 새 파이프라인'])
  expect(mine[1].textContent).toBe('여름 기획브리프 만들기 → 전략 만들기 → 콘텐츠 기획작업 3개 · 내 지침 없음')
  expect(mine[2].tagName).toBe('DIV')
  expect(mine[2].textContent).toBe('읽을 수 없는 파이프라인파이프라인 정의를 읽지 못했습니다.고칠 수 없음 · 위임할 수 없음')
  expect(el.querySelector('summary')!.textContent).toBe('보관한 파이프라인 1개')
  expect(group(el, '보관한 파이프라인').textContent).toContain('봄 출시')
  expect(group(el, '내 파이프라인').textContent).not.toContain('봄 출시')
  expect(el.textContent).not.toMatch(internal)
})

it('설정을 쓸 수 없으면 새 파이프라인과 복사를 이유와 함께 막는다', async () => {
  const { el } = await screen({ [LIST]: { ...real.list, can_create: real.readonly } })
  const add = [...group(el, '내 파이프라인').children].at(-1)!
  expect(add.tagName).toBe('DIV')
  expect(add.textContent).toBe('+ 새 파이프라인파이프라인 설정을 저장할 수 없어(읽기 전용) 새로 만들 수 없습니다.')
  await act(async () => card(el, '기획').click())
  expect(panel(el).textContent).toContain('파이프라인 설정을 저장할 수 없어(읽기 전용) 새로 만들 수 없습니다.')
  expect([...panel(el).querySelectorAll('button')].map((b) => b.textContent)).not.toContain('복사해서 내 것 만들기')
})

it('복사는 이름을 묻고 내 지침을 가져오지 않는다고 확인한 뒤 같은 키로 만들고 다시 읽은 값을 보인다', async () => {
  const create = vi.fn().mockImplementationOnce(() => { throw refused(real.duplicate) })
    .mockImplementationOnce(() => { throw lost() }).mockImplementation(() => structuredClone(flow.created))
  const { el, click, change, request } = await screen({ 'POST /pipelines': create, [reread]: flow.created })
  await act(async () => card(el, '기획').click())
  await click('복사해서 내 것 만들기', panel(el))
  expect(panel(el).textContent).toContain('내 지침은 가져오지 않습니다. 만든 뒤 새로 적습니다.')
  await change(panel(el).querySelector('input')!, '여름 기획')
  await click('만들기 전 확인', panel(el))
  expect(sent(request, 'POST')).toEqual([])
  const review = panel(el).querySelector('[aria-label="저장 전 확인"]')!
  expect(review.textContent).toContain('작업 (권장 순서)브리프 만들기 → 전략 만들기 → 콘텐츠 기획')
  expect(review.textContent).toContain('「기획」의 설명과 작업 순서를 가져옵니다. 원본의 내 지침은 가져오지 않습니다. 내 지침은 새로 적습니다.')
  await click('만들기', panel(el))
  // 이름이 겹치면 서버 문구를 그대로 보이고 적던 이름은 남긴다.
  expect(panel(el).querySelector('[role=alert]')!.textContent).toBe('만들지 못했습니다. 이미 쓰는 파이프라인 이름입니다. 적던 내용은 그대로 두었습니다.')
  expect(panel(el).querySelector('input')!.value).toBe('여름 기획')
  await change(panel(el).querySelector('input')!, '가을 기획')
  await click('만들기 전 확인', panel(el))
  await click('만들기', panel(el))
  // 응답을 한 번 잃어도 같은 키·본문으로 한 번 더 보내 결과를 받는다.
  const posts = sent(request, 'POST').map((c) => c[2] as Record<string, string>)
  expect(posts.map((b) => b.name)).toEqual(['여름 기획', '가을 기획', '가을 기획'])
  expect(new Set(posts.map((b) => b.request_key)).size).toBe(1)
  expect(posts[1]).toEqual(posts[2])
  expect(posts[2]).toEqual({ request_key: posts[0].request_key, name: '가을 기획', copy_from: 'planning' })
  expect(request).toHaveBeenCalledWith(reread)
  expect(panel(el).querySelector('h2')!.textContent).toBe('가을 기획')
  expect(panel(el).querySelector('[role=status]')!.textContent)
    .toBe('만들었습니다. 다시 읽은 내용:가을 기획 · 1판 · 설명: 브리프와 전략을 세우고 콘텐츠를 기획합니다. · 작업: 브리프 만들기 → 전략 만들기 → 콘텐츠 기획')
  expect(panel(el).textContent).toContain('아직 내 지침이 없습니다.')
})

it('만들기 응답을 두 번 잃으면 단정하지 않고 같은 요청으로만 다시 확인한다', async () => {
  const create = vi.fn().mockImplementationOnce(() => { throw lost() }).mockImplementationOnce(() => { throw lost() })
    .mockImplementation(() => structuredClone(flow.picked))
  const { el, click, change, request } = await screen({ 'POST /pipelines': create, [`/pipelines/${flow.picked.id}?project=p`]: flow.picked })
  await act(async () => card(el, '+ 새 파이프라인').click())
  const [name, description] = panel(el).querySelectorAll('input')
  await change(name, flow.picked.name)
  await change(description, flow.picked.description)
  for (const title of ['콘텐츠 기획', '카피·원고']) {
    await change(panel(el).querySelector('select')!, real.catalog.playbooks.find((b) => b.title === title)!.id)
    await click('작업 더하기', panel(el))
  }
  expect([...panel(el).querySelectorAll('.hv-order li')].map((li) => li.textContent)).toEqual([
    '콘텐츠 기획콘텐츠 에이전트↑↓빼기콘텐츠 기획은 승인된 전략이 먼저 필요합니다. 이 파이프라인에는 전략을 만드는 작업이 없습니다.',
    '카피·원고콘텐츠 에이전트↑↓빼기'])
  await click('만들기 전 확인', panel(el))
  await click('만들기', panel(el))
  expect(panel(el).querySelector('[role=alert]')!.textContent).toBe('만들어졌는지 확인하지 못했습니다. 새로 고쳐 확인하세요.')
  expect(panel(el).querySelector('fieldset')!.disabled).toBe(true)
  await click('같은 요청으로 다시 확인', panel(el))
  const posts = sent(request, 'POST').map((c) => c[2])
  expect(posts).toHaveLength(3)
  expect(posts.every((b) => JSON.stringify(b) === JSON.stringify(posts[0]))).toBe(true)
  expect(panel(el).querySelector('[role=status]')!.textContent).toBe(
    '만들었습니다. 다시 읽은 내용:주간 콘텐츠 · 1판 · 설명: 매주 콘텐츠를 기획하고 카피를 씁니다. · 작업: 콘텐츠 기획 → 카피·원고')
})

it('고치기는 권장 순서와 필요한 앞 작업을 사실대로 알리고, 바뀌는 내용을 확인한 뒤에만 저장한다', async () => {
  const app = await screen({ [LIST]: withFlow, [`PUT /pipelines/${id}`]: flow.edited, [reread]: flow.edited })
  await openEditor(app)
  expect(panel(app.el).textContent).toContain('권장 순서')
  expect(panel(app.el).textContent).toContain('강제하지 않으며, 꼭 필요한 앞 결과가 없으면 앱이 그 작업의 시작을 거절합니다.')
  await editToEdited(app)
  const rows = [...panel(app.el).querySelectorAll('.hv-order li')].map((li) => li.textContent)
  expect(rows).toEqual([
    '전략 만들기CMO 에이전트↑↓빼기전략 만들기는 승인된 브리프가 먼저 필요합니다. 이 파이프라인에서는 브리프 만들기가 뒤에 있습니다.' +
      '전략 만들기는 리서치가 있으면 함께 씁니다(없어도 시작합니다). 이 파이프라인에서는 리서치가 뒤에 있습니다.',
    '브리프 만들기CMO 에이전트↑↓빼기',
    '리서치리서치 에이전트↑↓빼기',
    '카피·원고콘텐츠 에이전트↑↓빼기카피·원고는 콘텐츠 기획이 먼저 필요합니다. 이 파이프라인에는 콘텐츠 기획을 만드는 작업이 없습니다.'])
  await app.click('바뀌는 내용 확인', panel(app.el))
  expect(sent(app.request, 'PUT')).toEqual([])
  const review = panel(app.el).querySelector('[aria-label="저장 전 확인"]')!.textContent
  expect(review).toContain('이름가을 기획 → 가을 출시')
  expect(review).toContain('더하는 작업리서치, 카피·원고빼는 작업콘텐츠 기획')
  expect(review).toContain('지금 순서브리프 만들기 → 전략 만들기 → 콘텐츠 기획바꿀 순서전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  expect(review).toContain('지금 진행 중인 작업은 시작할 때의 것 그대로 끝납니다. 새로 시작하는 작업부터 적용됩니다.')
  await app.click('저장', panel(app.el))
  expect(sent(app.request, 'PUT')[0][2]).toEqual({ base_revision: 1, name: '가을 출시', description: flow.edited.description,
    playbooks: ['strategy.build', 'brief.create', 'research.run', 'copy.write'] })
  expect(panel(app.el).querySelector('[role=status]')!.textContent).toBe(
    '저장했습니다. 다시 읽은 내용:가을 출시 · 2판 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  expect(app.el.textContent).not.toMatch(internal)
})

it('순서 버튼은 키보드로 쓰고, 옮긴 뒤에도 같은 작업의 버튼에 초점이 남는다', async () => {
  const app = await screen({ [LIST]: withFlow })
  await openEditor(app)
  const up = app.button('전략 만들기 위로', panel(app.el))
  up.focus()
  await act(async () => up.click())
  expect(document.activeElement?.getAttribute('aria-label')).toBe('전략 만들기 아래로')
  expect(app.button('전략 만들기 위로', panel(app.el)).disabled).toBe(true)
})

it('다른 화면이 먼저 고쳤으면 덮어쓰지 않고 지금 판과 내용을 보이며 적던 내용을 남겨 새 판 기준으로 다시 확인한다', async () => {
  const put = vi.fn().mockImplementationOnce(() => { throw refused(flow.conflict) }).mockImplementation(() => structuredClone(flow.edited))
  const app = await screen({ [LIST]: withFlow, [`PUT /pipelines/${id}`]: put, [reread]: flow.edited })
  await openEditor(app)
  await app.change(panel(app.el).querySelector('input')!, '내가 적던 이름')
  await app.click('바뀌는 내용 확인', panel(app.el))
  await app.click('저장', panel(app.el))
  expect(panel(app.el).querySelector('[role=alert]')!.textContent).toBe('다른 화면에서 2판으로 바뀌었습니다. 덮어쓰지 않았습니다. 적던 내용은 그대로 두었습니다. 지금 내용:' +
    '가을 출시 · 2판 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  expect(panel(app.el).querySelector('input')!.value).toBe('내가 적던 이름')
  await app.click('바뀌는 내용 확인', panel(app.el))
  expect(panel(app.el).querySelector('[aria-label="저장 전 확인"]')!.textContent).toContain('이름가을 출시 → 내가 적던 이름')
  await app.click('저장', panel(app.el))
  expect(sent(app.request, 'PUT').map((c) => (c[2] as { base_revision: number }).base_revision)).toEqual([1, 2])
})

it('고치기 응답을 잃으면 다시 읽은 판으로만 알린다: 보낸 대로 바뀜, 바뀌지 않음, 확인 못 함', async () => {
  const run = async (answer: unknown) => {
    const app = await screen({ [LIST]: withFlow, [`PUT /pipelines/${id}`]: lost(), [reread]: answer })
    await openEditor(app)
    await editToEdited(app)
    await app.click('바뀌는 내용 확인', panel(app.el))
    await app.click('저장', panel(app.el))
    return panel(app.el)
  }
  expect((await run(flow.edited)).querySelector('[role=status]')!.textContent).toBe(
    '응답을 받지 못했지만 다시 읽어 보니 보낸 내용대로 2판으로 바뀌어 있습니다.가을 출시 · 2판 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  const same = await run(flow.created)
  expect(same.querySelector('[role=alert]')!.textContent).toBe('응답을 받지 못했습니다. 다시 읽어 보니 바뀌지 않았습니다. 적던 내용은 그대로 두었습니다.')
  expect(same.querySelector('input')!.value).toBe('가을 출시')
  expect((await run(lost())).querySelector('[role=alert]')!.textContent).toBe(
    '저장됐는지 확인하지 못했습니다. 새로 고쳐 확인하세요. 적던 내용은 그대로 두었습니다.')
  // 응답을 잃었는데 두 판 넘게 올라 있으면 이 요청이 반영됐는지 모른다고 쓰고, 다음 확인은 그 판을 기준으로 한다.
  const moved = await run(flow.archived)
  expect(moved.querySelector('[role=alert]')!.textContent).toBe('응답을 받지 못했습니다. 다시 읽어 보니 지금은 3판입니다. ' +
    '이 요청이 반영됐는지는 알 수 없습니다. 적던 내용은 그대로 두었습니다. 지금 내용:가을 출시 · 3판 · 보관됨 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  expect(moved.querySelector('input')!.value).toBe('가을 출시')
})

it('만들기에 서버 오류가 오면 같은 키·본문으로 다시 보내고, 그래도 모르면 만들지 못했다고 단정하지 않는다', async () => {
  const failing = () => { throw Object.assign(Error('요청을 처리하지 못했습니다 (502).'), { status: 502 }) }
  const create = vi.fn().mockImplementationOnce(failing).mockImplementationOnce(failing)
  const { el, click, change, request } = await screen({ 'POST /pipelines': create })
  await act(async () => card(el, '기획').click())
  await click('복사해서 내 것 만들기', panel(el))
  await change(panel(el).querySelector('input')!, '가을 기획')
  await click('만들기 전 확인', panel(el))
  await click('만들기', panel(el))
  const posts = sent(request, 'POST').map((c) => c[2])
  expect(posts).toHaveLength(2)
  expect(posts[0]).toEqual(posts[1])
  expect(panel(el).querySelector('[role=alert]')!.textContent).toBe('만들어졌는지 확인하지 못했습니다. 새로 고쳐 확인하세요.')
  expect(panel(el).textContent).not.toContain('만들지 못했습니다')
})

it('보관은 확인 뒤 보낸 판으로 하고 다시 읽은 값을 알리며, 되살리기도 확인 뒤 이름이 겹치면 서버 문구를 보인다', async () => {
  const edited = { ...real.list, pipelines: [...real.list.pipelines, flow.edited] }
  const app = await screen({ [LIST]: edited, [`POST /pipelines/${id}/archive`]: flow.archived, [reread]: flow.archived })
  await act(async () => card(app.el, '가을 출시').click())
  await app.click('보관하기', panel(app.el))
  expect(sent(app.request, 'POST')).toEqual([])
  expect(panel(app.el).querySelector('[aria-label="보관 확인"]')!.textContent).toContain(
    '목록에서 사라지지만 이 파이프라인으로 한 작업 기록과 내 지침 판은 남고, “보관한 파이프라인”에서 되살릴 수 있습니다.')
  expect(panel(app.el).textContent).not.toContain('지우기')
  await app.click('보관하기 확인', panel(app.el))
  expect(sent(app.request, 'POST')[0].slice(1)).toEqual(['POST', { base_revision: 2 }])
  expect(panel(app.el).querySelector('[role=status]')!.textContent).toBe(
    '보관했습니다. 다시 읽은 내용:가을 출시 · 3판 · 보관됨 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')

  const spring = real.list.pipelines.find((p) => p.name === '봄 출시')!
  const restore = await screen({ [`POST /pipelines/${spring.id}/restore`]: refused(real.duplicate),
    [`/pipelines/${spring.id}?project=p`]: spring })
  await act(async () => [...group(restore.el, '보관한 파이프라인').querySelectorAll('button')][0].click())
  expect(panel(restore.el).querySelector('h2')!.textContent).toBe('봄 출시 (보관됨)')
  expect(panel(restore.el).textContent).not.toContain('CMO 에이전트에게 위임하기')
  await restore.click('되살리기', panel(restore.el))
  await restore.click('되살리기 확인', panel(restore.el))
  expect(panel(restore.el).querySelector('[role=alert]')!.textContent).toBe('되살리지 못했습니다. 이미 쓰는 파이프라인 이름입니다. 다시 읽어 보니 바뀌지 않았습니다.')
})

it('적용되는 작업이 없거나 보관된 파이프라인의 내 지침 칸은 막고 이유를 보이며, 폼으로 시작하는 것은 폼으로 안내한다', async () => {
  const { el } = await screen()
  await act(async () => card(el, '실험 설계').click())
  expect(panel(el).textContent).toContain('이 파이프라인에는 내 지침이 적용되는 작업이 없습니다.')
  expect([...panel(el).querySelectorAll('button')].map((b) => b.textContent)).not.toContain('고치기')
  expect(panel(el).textContent).toContain('홀드아웃 설계: 숫자를 직접 넣어야 해서 화면에서 시작합니다.')
  expect(panel(el).textContent).not.toContain('CMO 에이전트에게 위임하기')
  await act(async () => [...group(el, '보관한 파이프라인').querySelectorAll('button')][0].click())
  expect(panel(el).textContent).toContain('보관된 파이프라인입니다. 되살리면 고칠 수 있습니다.')
  expect(panel(el).textContent).toContain('신제품 영문명 병기')
})

it('위임하기는 응답의 요청 문장으로 입력 칸만 채우고 보내지 않는다', async () => {
  const chat = vi.fn(async () => 'direct')
  const { el, click } = await screen({}, { chat })
  await act(async () => card(el, '여름 기획').click())
  expect(panel(el).querySelector('h2')?.parentElement?.nextElementSibling?.textContent).toBe('CMO 에이전트에게 위임하기')
  await click('CMO 에이전트에게 위임하기', panel(el))
  expect(chat).not.toHaveBeenCalled()
  expect(el.querySelector('textarea')!.value).toBe(real.list.pipelines.find((p) => p.name === '여름 기획')!.request)
})

it('새 대화 빈 화면의 시작 버튼에 내 파이프라인이 구분되어 보이고 보관한 것은 없다', async () => {
  const { el, click } = await workspace({ '/pipelines': real.starters,
    '/agents': real.agents, ...chatting })
  await click('채팅')
  expect(el.querySelector('[aria-label="파이프라인"]')!.textContent).toBe('파이프라인으로 시작기획리서치미디어믹스컨텐츠 제작분석대시보드 · 파이프라인에서 열기')
  expect(el.querySelector('[role=group][aria-label="내 파이프라인"]')!.textContent).toBe(
    '내 파이프라인실험 설계 · 첫 작업은 화면에서 시작가을 출시여름 기획주간 콘텐츠읽을 수 없는 파이프라인 · 읽지 못함')
  expect(el.textContent).not.toContain('봄 출시')
})

it('목록 읽기가 한 번 실패하면 추측해 그리지 않고 다시 시도로 읽는다', async () => {
  let calls = 0
  const app = await screen({ [LIST]: () => { if (++calls === 1) throw lost(); return structuredClone(real.list) } })
  expect(app.el.querySelector('[role=alert]')!.textContent).toBe('응답을 받지 못했습니다 다시 시도')
  expect(app.el.querySelector('[aria-label="내 파이프라인"]')).toBeNull()
  await app.click('다시 시도')
  expect(group(app.el, '내 파이프라인').children).toHaveLength(4)
})

it('쓰기 뒤 목록 다시 읽기가 한 번 실패해도 열린 편집과 알림을 지우지 않고, 그 전 목록이라고 밝힌다', async () => {
  let calls = 0
  const list = () => { if (++calls === 2) throw lost(); return structuredClone(withFlow) }
  const put = vi.fn().mockImplementationOnce(() => { throw refused(flow.conflict) }).mockImplementation(() => structuredClone(flow.edited))
  const app = await screen({ [LIST]: list, [`PUT /pipelines/${id}`]: put, [reread]: flow.edited })
  await openEditor(app)
  await app.change(panel(app.el).querySelector('input')!, '내가 적던 이름')
  await app.click('바뀌는 내용 확인', panel(app.el))
  await app.click('저장', panel(app.el))
  expect(calls).toBe(2)
  expect(app.el.querySelector('.hv-split > .hv-stack > [role=alert]')!.textContent).toBe(
    '목록을 다시 읽지 못했습니다. 보이는 내용은 그 전에 읽은 것입니다. 다시 시도')
  expect(panel(app.el).querySelector('input')!.value).toBe('내가 적던 이름')
  expect(panel(app.el).querySelector('[role=alert]')!.textContent).toContain('다른 화면에서 2판으로 바뀌었습니다.')
  await app.click('바뀌는 내용 확인', panel(app.el))
  await app.click('저장', panel(app.el))
  expect(panel(app.el).querySelector('[role=status]')!.textContent).toContain('저장했습니다. 다시 읽은 내용:')
})

it('보관·되살리기도 응답 유실과 다른 화면의 변경을 다시 읽은 판으로 가른다', async () => {
  const edited = { ...real.list, pipelines: [...real.list.pipelines, flow.edited] }
  const archive = async (post: unknown, answer: unknown) => {
    const app = await screen({ [LIST]: edited, [`POST /pipelines/${id}/archive`]: post, [reread]: answer })
    await act(async () => card(app.el, '가을 출시').click())
    await app.click('보관하기', panel(app.el))
    await app.click('보관하기 확인', panel(app.el))
    return panel(app.el).querySelector('[role=status], [role=alert]')!
  }
  expect((await archive(lost(), flow.archived)).textContent).toBe(
    '응답을 받지 못했지만 다시 읽어 보니 보낸 내용대로 3판으로 바뀌어 있습니다.가을 출시 · 3판 · 보관됨 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  // 서버 오류(5xx)가 와도 다시 읽은 판이 보낸 내용대로면 바뀐 사실을 알린다.
  expect((await archive(Object.assign(Error('요청을 처리하지 못했습니다 (502).'), { status: 502 }), flow.archived)).textContent).toBe(
    '서버가 오류를 알렸지만 다시 읽어 보니 보낸 내용대로 3판으로 바뀌어 있습니다.가을 출시 · 3판 · 보관됨 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  // 거절(409)은 다시 읽은 값이 보낸 내용과 같아도 이 요청이 바꾼 것이 아니다: 다른 화면이 먼저 보관했다.
  expect((await archive(refused(flow.conflict), flow.archived)).textContent).toBe(
    '다른 화면에서 3판으로 바뀌었습니다. 덮어쓰지 않았습니다. 지금 내용:가을 출시 · 3판 · 보관됨 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  expect((await archive(lost(), lost())).textContent).toBe('보관됐는지 확인하지 못했습니다. 새로 고쳐 확인하세요.')
  // 다른 화면이 그 사이 되살리기까지 마쳤다(4판): 보관하지 않았고 지금 판을 보인다.
  expect((await archive(refused(flow.conflict), flow.restored)).textContent).toBe(
    '다른 화면에서 4판으로 바뀌었습니다. 덮어쓰지 않았습니다. 지금 내용:가을 출시 · 4판 · 설명: 가을 신제품을 알립니다. · 작업: 전략 만들기 → 브리프 만들기 → 리서치 → 카피·원고')
  const restore = await screen({ [LIST]: { ...real.list, pipelines: [...real.list.pipelines, flow.archived] },
    [`POST /pipelines/${id}/restore`]: lost(), [reread]: flow.archived })
  await act(async () => restore.el.querySelector<HTMLButtonElement>('[aria-label="보관한 파이프라인"] button:last-child')!.click())
  await restore.click('되살리기', panel(restore.el))
  await restore.click('되살리기 확인', panel(restore.el))
  expect(panel(restore.el).querySelector('[role=alert]')!.textContent).toBe('응답을 받지 못했습니다. 다시 읽어 보니 바뀌지 않았습니다.')
  // 응답을 잃었지만 되살려져 있으면, 목록이 아직 옛 판이어도 상세는 다시 읽은 판(되살림)을 보인다.
  const back = await screen({ [LIST]: { ...real.list, pipelines: [...real.list.pipelines, flow.archived] },
    [`POST /pipelines/${id}/restore`]: lost(), [reread]: flow.restored })
  await act(async () => back.el.querySelector<HTMLButtonElement>('[aria-label="보관한 파이프라인"] button:last-child')!.click())
  await back.click('되살리기', panel(back.el))
  await back.click('되살리기 확인', panel(back.el))
  expect(panel(back.el).querySelector('[role=status]')!.textContent).toContain('보낸 내용대로 4판으로 바뀌어 있습니다.')
  expect(panel(back.el).querySelector('h2')!.textContent).toBe('가을 출시')
  expect(back.button('보관하기', panel(back.el))).toBeDefined()
  expect(panel(back.el).textContent).toContain('CMO 에이전트에게 위임하기')
})

it('운영 방식 설정을 읽지 못하면 내 파이프라인의 작업 담당을 추측하지 않는다', async () => {
  const app = await screen({ [LIST]: withFlow, '/settings': lost() })
  await act(async () => card(app.el, '가을 기획').click())
  expect([...panel(app.el).querySelectorAll('.hv-order .hv-owner')].map((o) => o.textContent)).toEqual(['담당 확인 불가', '담당 확인 불가', '담당 확인 불가'])
  await app.click('이름·작업 고치기', panel(app.el))
  expect([...panel(app.el).querySelectorAll('select option')].slice(1).every((o) => o.textContent!.endsWith(' · 담당 확인 불가'))).toBe(true)
})

it('내 지침 저장도 다른 화면의 보관·다른 글을 덮어쓰지 않고 적던 글을 남기며, 보관되면 확인 버튼을 막는다', async () => {
  const restored = { ...real.list, pipelines: [...real.list.pipelines, flow.restored] }
  for (const [refusal, after, expected] of [
    [flow.archived_refusal, flow.archived,
      '저장하지 못했습니다. ' + flow.archived_refusal.error + ' 다시 읽어 보니 내 지침은 바뀌지 않았습니다. 적던 내용은 그대로 두었습니다.'],
    [flow.instruction_conflict, flow.instructed,
      '다른 화면에서 1판으로 바뀌었습니다. 덮어쓰지 않았습니다. 적던 내용은 그대로 두었습니다. 지금 내용:' + flow.instructed.current!.text]
  ] as const) {
    let sent = false
    const app = await screen({
      [LIST]: () => (sent ? { ...real.list, pipelines: [...real.list.pipelines, after] } : restored),
      [`PUT /pipelines/${id}/instructions`]: () => { sent = true; throw refused(refusal) },
      [`/pipelines/${id}`]: after
    })
    await act(async () => card(app.el, flow.restored.name).click())
    await app.click('고치기', panel(app.el))
    await app.change(panel(app.el).querySelector('textarea')!, '내가 적던 지침')
    await app.click('바뀌는 내용 확인', panel(app.el))
    await app.click('저장', panel(app.el))
    expect(app.request).toHaveBeenCalledWith(`/pipelines/${id}/instructions`, 'PUT', { text: '내가 적던 지침', base_revision: 0 })
    expect(panel(app.el).querySelector('[role=alert]')!.textContent).toBe(expected)
    expect(panel(app.el).querySelector('textarea')!.value).toBe('내가 적던 지침')
    const check = [...panel(app.el).querySelectorAll('button')].find((b) => b.textContent === '바뀌는 내용 확인')!
    expect(check.disabled).toBe(after.archived)
    if (after.archived) expect(panel(app.el).textContent).toContain('보관된 파이프라인입니다. 되살리면 고칠 수 있습니다.')
  }
})

it.each([tasks.pipeline, tasks.archived_member])('내 작업이 담긴 목록·상세·편집을 열어도 기본 작업은 13개다', async (pipe) => {
  const { el, click } = await screen({ [LIST]: { ...real.list, pipelines: [...real.list.pipelines, pipe] } })
  await act(async () => card(el, pipe.name).click())
  expect(panel(el).textContent).toContain(pipe.playbooks[0].title)
  await click('이름·작업 고치기', panel(el))
  expect(panel(el).textContent).toContain('Haven에 있는 작업 13개')
  expect(panel(el).querySelector('.hv-order')!.textContent).toContain(pipe.playbooks[0].title)
  expect(el.textContent).not.toMatch(/custom\.run|task-[0-9a-f]/)
})
