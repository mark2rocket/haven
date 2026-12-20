import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { recordedReply } from '../src/History'
import { Sources } from '../src/Research'
import { handoffs, type Page } from '../src/TeamEvents'
import { workspace } from './workspace'
import flow from './team-flow.json'
import legacy from './team-legacy.json'
import recorded from './team-responses.json'
import agentNames from '../../desktop/src/agent-names.json'

const responses = {
  ...recorded,
  '/agents': { agents: recorded['/agents'].agents.map(agent => ({
    ...agent, name: agentNames[agent.id as keyof typeof agentNames] ?? agent.name
  })) }
}

const path = '/projects/acme/team-flow'

// 실제 @리서처 세션의 두 assistant 응답을 공통 답변 처리 경로에 그대로 통과시킨다.
it.each(['haven_summer', 'summer_haven'])('캠페인명 %s가 들어간 답변을 보존한다', campaign => {
  const answer = `이번 광고의 utm_campaign 값은 ${campaign} 입니다. 보고서에서는 이 이름으로 검색하세요.`
  expect(recordedReply(answer, [])).toBe(answer)
})

// team-core가 보관한 단일 응답은 위임 말풍선만 렌더한다. 다른 프로젝트의 실행이나 인박스를 섞지 않는다.
it('Hermes에서 받은 위임과 대답의 방향, 긴 원문과 지시를 구분한다', () => {
  const request = flow.items.find(i => i.seq === 2)!
  const reply = flow.items.find(i => i.seq === 50)!
  const events = handoffs((flow as Page).items, responses['/agents'].agents, [])
  const history = document.createElement('div')
  history.innerHTML = renderToStaticMarkup(
    <Sources.Provider value={{ list: [], show: vi.fn(), dismiss: vi.fn() }}>
      {events.reverse().map(e => e.card)}
    </Sources.Provider>
  )
  expect(history.textContent).toMatch(/CMO 에이전트 → CMO 에이전트 · 위임.*내 원래 요청[\s\S]*CMO 에이전트 → 퍼포먼스 에이전트 · 위임[\s\S]*퍼포먼스 에이전트 → CMO 에이전트 · 대답/)
  expect(history.textContent).toContain(reply.text)
  expect(history.querySelector('.hv-origin p')?.textContent).toBe(request.origin!.text)
  expect(history.textContent).toContain(request.request)
  expect(history.textContent).not.toMatch(/haven-cmo|run_id|waiting_human|요청과 다름/)
  expect(history.querySelector('details.hv-origin')).toBeTruthy()
})

// test_team_flow.py 원문 대조 후 브리프 5건을 더 승인한 프로젝트와 v0.3.0 로그를 재생한 프로젝트.
it.each([true, false])('실제 두 쪽의 기록을 시각순으로 합친다 (embedded=%s)', async embedded => {
  const { el, click } = await workspace(responses, { embedded })
  await click('에이전트')
  await click('이전 기록 더 보기')
  const history = el.querySelector('[aria-label="팀 흐름"]')!
  expect(history.textContent).toMatch(/CMO 에이전트 → CMO 에이전트 · 대답[\s\S]*CMO 에이전트 → CMO 에이전트 · 위임[\s\S]*CMO 에이전트 · 진행[\s\S]*CMO 에이전트 → CMO 에이전트 · 결과/)
  expect(history.querySelectorAll('.hv-origin')).toHaveLength(6)
  await click('산출물만')
  expect(history.textContent).not.toMatch(/위임|대답/)
})

it('기록 없는 위임은 원문과 대답을 채우지 않는다', async () => {
  const { el, click } = await workspace(legacy)
  await click('에이전트')
  const history = el.querySelector('[aria-label="팀 흐름"]')!
  expect(history.textContent).toMatch(/원래 요청 기록 없음.*봄 캠페인/)
  expect(history.textContent).not.toMatch(/대답|진행 중/)
})

it('버전별 결과와 판정된 차이만 남기고 지난 승인을 다시 열지 않는다', async () => {
  const { el, click } = await workspace(responses)
  await click('산출물만')
  await click('이전 기록 더 보기')
  const history = el.querySelector('[aria-label="팀 흐름"]')!
  expect(history.textContent).toMatch(/CMO 에이전트 → CMO 에이전트 · 결과[\s\S]*요청과 다름: 예산[\s\S]*기간/)
  expect(history.querySelectorAll('button')).toHaveLength(6)
  expect(history.textContent).not.toMatch(/위임|대답|승인 대기|budget.amount/)
})

it('키보드 지목은 설치된 상대에게만 질문을 보내고 실행 요청을 만들지 않는다', async () => {
  const chat = vi.fn(async () => 'chat')
  const { el, change, click, request } = await workspace(responses, { chat })
  const field = el.querySelector('textarea')!
  await change(field, '@')
  const choices = el.querySelectorAll('[role=option]')
  expect(choices).toHaveLength(4)
  expect(choices[2].getAttribute('aria-disabled')).toBe('true')
  expect(choices[2].textContent).toContain('꺼짐')
  expect(choices[3].getAttribute('aria-disabled')).toBe('true')
  expect(choices[3].textContent).toContain('미설치')
  for (const key of ['ArrowDown', 'Enter']) {
    await act(async () => { field.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key })) })
  }
  expect(el.textContent).toContain('수정은 CMO 에이전트에게 말하거나 산출물의 수정 요청으로')
  await change(field, '가격도 고쳐 주세요')
  await click('보내기')
  expect(chat).toHaveBeenCalledWith({ project: 'acme', profile: 'haven-researcher', session: undefined, text: '가격도 고쳐 주세요' })
  expect(request.mock.calls.some(([, method]) => method === 'POST')).toBe(false)
})

it('다음 쪽을 읽어 원문의 공백과 줄바꿈을 보존하고, 에이전트를 바꾸면 이전 쪽이 남지 않는다', async () => {
  const { el, click, change, request } = await workspace(responses)
  await click('에이전트')
  expect(responses[path].items).toHaveLength(50)
  expect(el.querySelectorAll('.hv-origin')).toHaveLength(5)
  await click('이전 기록 더 보기')
  expect(request).toHaveBeenCalledWith(path + '?cursor=25%2Edelegation')
  expect(el.querySelector('.hv-origin p')?.textContent).toBe('  봄  행사 https://example.org/?q=봄+행사\n예산: 20000000원\n기간: 2026-12-14~2027-01-15\n')
  await change(el.querySelector<HTMLSelectElement>('[aria-label="에이전트 필터"]')!, 'researcher')
  expect(el.querySelector('.hv-origin')).toBeNull()
  expect(el.querySelector('.hv-flow')?.textContent).toContain('선택한 조건에 맞는 대화가 없습니다')
})

it('지목을 해제하면 프로젝트의 CMO 에이전트에게 입력한 원문을 보낸다', async () => {
  const chat = vi.fn(async () => 'chat')
  const { el, click, change } = await workspace(responses, { chat })
  await click('에이전트')
  const field = el.querySelector('textarea')!
  await change(field, '@')
  await click('리서치 에이전트', el.querySelector('[role=listbox]')!)
  await click('지목 해제')
  await change(field, '  가을 캠페인\n예산을 알려 주세요.  ')
  await click('보내기')
  expect(chat).toHaveBeenCalledWith({ profile: 'haven-cmo', project: 'acme', session: undefined, text: '  가을 캠페인\n예산을 알려 주세요.  ' })
})
