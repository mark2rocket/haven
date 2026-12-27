import { act } from 'react'
import { expect, it, vi } from 'vitest'
import pipes from './custom-pipelines.json'
import t from './custom-task-states.json'
import { card, workspace } from './workspace'

const list = '/custom-tasks?include_archived=true'
const path = '/custom-tasks/' + t.created.id
const internal = /custom\.run|custom_result|task-[0-9a-f]{6}/
const failure = (reply: { error: string }, status = 409) => Object.assign(Error(reply.error), { status })
async function screen(extra = {}, pipe = t.pipeline) {
  const chat = vi.fn()
  const app = await workspace({
    '/pipelines?project=p&include_archived=true': { ...pipes.list, pipelines: [...pipes.list.pipelines, pipe] },
    '/settings': pipes.settings, '/agents': pipes.agents, '/playbooks': pipes.catalog,
    '/threads?project=p': { threads: [] }, '/threads?agent=haven-cmo&project=p': { threads: [] },
    [list]: t.list, [path]: t.created, ...extra
  }, { chat })
  await app.click('파이프라인')
  const field = (name: string) => app.el.querySelector<HTMLInputElement>('[aria-label="' + name + '"]')!
  const choose = (name: string) => act(async () => card(app.el, name).click())
  return { ...app, chat, field, choose }
}

it('빈 목록에서 새 작업을 만들고 이름 거절과 틀 오류를 고친 뒤 채팅 입력 칸만 채운다', async () => {
  const { el, click, field, change, request, db, chat } = await screen({
    [list]: t.empty, 'POST /custom-tasks': failure(t.duplicate)
  })
  expect(el.querySelector('[aria-label="내 작업"]')?.textContent).toContain('주간 보고')
  await click('+ 새 작업 만들기')
  expect(el.querySelectorAll('[aria-label="읽을 자료"] input')).toHaveLength(t.empty.read_types.length)
  expect(el.querySelector('[aria-label="읽을 자료"]')?.textContent).not.toContain('내 작업')
  await change(field('이름'), t.created.name)
  await change(field('맡을 에이전트'), t.created.agent)
  await change(field('무엇을 하는 작업인가'), t.created.instruction)
  for (const value of ['요약\n', '요약\n 요약', Array.from({ length: 13 }, (_, n) => String(n)).join('\n')]) {
    await change(field('결과물 틀'), value)
    expect(field('결과물 틀').getAttribute('aria-invalid')).toBe('true')
  }
  await change(field('결과물 틀'), t.created.sections.join('\n'))
  await click('저장')
  expect(field('이름').closest('label')?.textContent).toContain(t.duplicate.error)
  db['POST /custom-tasks'] = t.created
  db[list] = t.list
  await click('저장')
  const { name, agent, instruction, sections, reads } = t.created
  expect(request).toHaveBeenCalledWith('/custom-tasks', 'POST', { name, agent, instruction, sections, reads, request_key: expect.any(String) })
  expect(el.textContent).not.toMatch(internal)
  await click('CMO 에이전트에게 요청')
  expect(el.querySelector('textarea')!.value).toContain(name)
  expect(chat).not.toHaveBeenCalled()
  expect(request.mock.calls.some(([url, method]) => url === '/runs' && method === 'POST')).toBe(false)
})

it('다른 화면을 거쳐도 초안과 기준 판을 유지하고 충돌 뒤 비교하고 버릴 수 있다', async () => {
  const { choose, click, field, change, db, el, request } = await screen({ ['PUT ' + path]: failure(t.conflict) })
  await choose(t.created.name)
  await change(field('이름'), '이어 쓸 이름')
  await click('홈')
  await click('파이프라인')
  await choose(t.created.name)
  expect(field('이름').value).toBe('이어 쓸 이름')
  expect(el.textContent).toContain('저장하지 않은 글입니다')
  db[path] = t.edited
  await click('저장')
  expect(el.textContent).toContain('다른 창에서 먼저 저장했습니다')
  await click('최신 판 보기')
  expect(el.textContent).toContain(t.edited.name)
  expect(field('이름').value).toBe('이어 쓸 이름')
  await click('적던 글 버리기')
  expect(field('이름').value).toBe(t.edited.name)
  expect(request).toHaveBeenCalledWith(path, 'PUT', expect.objectContaining({ base_revision: 1 }))
})

it('고치기와 보관·되살리기는 판을 올리고 옛 판의 내용으로 새 판을 만든다', async () => {
  const { choose, change, field, click, request, el, db } = await screen({
    ['PUT ' + path]: t.edited, ['POST ' + path + '/archive']: t.archived, ['POST ' + path + '/restore']: t.restored
  })
  await choose(t.created.name)
  await change(field('이름'), t.edited.name)
  await click('저장')
  await click('보관하기')
  expect(el.textContent).toContain('기록과 결과는 남습니다')
  db[list] = t.with_archived
  await click('보관하기 확인')
  expect(el.querySelector('details [aria-label="보관한 내 작업"]')?.textContent).toContain(t.edited.name)
  await click('되살리기')
  await click('되살리기 확인')
  expect(request).toHaveBeenCalledWith(path + '/restore', 'POST', { base_revision: 3 })
  db['PUT ' + path] = t.reverted
  await click('판 기록')
  await click('1판 보기')
  await click('이 판으로 되돌리기')
  await click('저장')
  expect(request).toHaveBeenCalledWith(path, 'PUT', expect.objectContaining({ name: t.created.name, base_revision: 4 }))
  expect(el.textContent).toContain('5판')
})

it('두 묶음과 새 작업 칸을 열고 돌아와도 파이프라인 이름을 유지하고 내 작업을 담는다', async () => {
  const { choose, click, change, el } = await screen()
  await choose('+ 새 파이프라인')
  const form = el.querySelector('form[aria-label="새 파이프라인"]')!
  await change(form.querySelector('input')!, '주간 정리')
  const select = form.querySelector('select')!
  expect([...select.querySelectorAll('optgroup')].map(g => g.label)).toEqual(['Haven에 있는 작업 12개', '내 작업 1개'])
  await click('+ 새 작업 만들기', form)
  await click('닫기', el.querySelector('[aria-label="작업 칸"]')!)
  expect(form.querySelector('input')!.value).toBe('주간 정리')
  await change(select, t.list.tasks[0].member)
  await click('작업 더하기')
  expect(form.querySelector('ol')?.textContent).toContain(t.created.name)
  expect(el.textContent).not.toMatch(internal)
})

it.each([[t.archived_member, '보관된 내 작업'], [t.broken, '읽을 수 없는 내 작업']] as const)(
  '쓸 수 없는 구성원은 상세와 편집에서 사유를 보이고 빼거나 되살린다', async (pipe, reason) => {
    const { choose, el, click } = await screen({ [list]: t.with_archived, [path]: t.archived }, pipe)
    await choose(pipe.name)
    const detail = el.querySelector('[aria-label="파이프라인 상세"]')!
    expect(detail.textContent).toContain(reason)
    await click('이름·작업 고치기')
    expect(detail.textContent).toContain(reason)
    if (pipe === t.archived_member) {
      await click('되살리러 가기', detail)
      expect(el.querySelector('[aria-label="작업 칸"]')?.textContent).toContain('되살리기')
      await click('닫기', el.querySelector('[aria-label="작업 칸"]')!)
    }
    await click(pipe.playbooks[0].title + ' 빼기')
    expect(detail.querySelector('ol')?.textContent).not.toContain(reason)
    expect(el.textContent).not.toMatch(internal)
  })

it('보관한 구성원이 든 파이프라인의 복사 거절 안내를 그대로 보여 준다', async () => {
  const { choose, el, click, change } = await screen({ 'POST /pipelines': failure(t.copy_error, 400) }, t.archived_member)
  await choose(t.archived_member.name)
  await click('복사해서 내 것 만들기')
  await change(el.querySelector('form[aria-label="새 파이프라인"] input')!, '복사본')
  await click('만들기 전 확인')
  await click('만들기')
  expect(el.textContent).toContain(t.copy_error.error)
})

it('작업을 만든 직후 새 작업 만들기를 다시 누르면 새 칸이 열린다', async () => {
  const { click, change, field } = await screen({ [list]: t.empty, 'POST /custom-tasks': t.created })
  await click('+ 새 작업 만들기')
  await change(field('이름'), t.created.name)
  await change(field('맡을 에이전트'), t.created.agent)
  await change(field('무엇을 하는 작업인가'), t.created.instruction)
  await change(field('결과물 틀'), t.created.sections.join('\n'))
  await click('저장')
  await click('+ 새 작업 만들기')
  expect(field('이름').value).toBe('')
})
