import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { beforeEach, afterEach, it, expect, vi } from 'vitest'
import { RuleProposal } from '../src/RuleProposal'
import naming from '../../plugin/haven_marketing/contracts/defaults/naming_rules.json'
import { Settings } from '../src/Settings'
import { Service } from '../src/state'
import type { Host, Project } from '../src/model'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'
import schema from '../../plugin/haven_marketing/contracts/schemas/channel_vocab.schema.json'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
const project: Project = { id: 'fall', name: '가을', slug: 'fall', currency: 'KRW', market: 'KR', settings: {} }
const baseFormat = {
  conclusion_first: true,
  key_summary: true,
  cite_sources: true,
  separate_fact_inference: true,
  custom_instructions: ''
}
const responses: Record<string, unknown> = {
  '/contracts/channel_vocab?project=fall': {
    name: 'channel_vocab',
    effective: vocab,
    project_layer: { version: 2, cta: { obsolete: null } },
    versions: { project: 2, global: 1 },
    schema
  },
  '/agents': { agents: [{ id: 'performance', name: '퍼포먼스 에이전트' }] },
  '/settings': { response_format: baseFormat },
  '/agents/performance/settings': { effective: baseFormat, response_format: { conclusion_first: true } }
}
const request = vi.fn(async (path: string, method = 'GET') => {
  if (method !== 'GET') return {}
  if (!(path in responses)) throw new Error('고정 응답 없음 ' + path)
  return structuredClone(responses[path])
})
let container: HTMLElement, root: ReturnType<typeof createRoot>
const host = { request, embedded: true } as unknown as Host
beforeEach(async () => {
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
  await act(async () =>
    root.render(
      <Service.Provider value={{ host, tick: 0, labels: {}, refresh() {} }}>
        <Settings project={project} />
      </Service.Provider>
    )
  )
})
afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  request.mockClear()
})
async function button(name: string) {
  const node = Array.from(container.querySelectorAll('button')).find((b) => b.textContent === name)
  expect(node, name).toBeDefined()
  await act(async () => node!.click())
}
async function select(label: string, value: string) {
  const node = Array.from(container.querySelectorAll('label'))
    .find((l) => l.firstChild?.textContent?.trim() === label)
    ?.querySelector('select')
  expect(node, label).toBeDefined()
  await act(async () => {
    node!.value = value
    node!.dispatchEvent(new Event('change', { bubbles: true }))
  })
}
it('등록 코드 제외는 저장 전 초안이고 프로젝트에서 바꾼 값만 버전과 함께 보낸다', async () => {
  await button('meta 제외')
  expect(request.mock.calls.every(([, method]) => !method || method === 'GET')).toBe(true)
  await button('규칙 저장')
  expect(request).toHaveBeenCalledWith('/contracts/channel_vocab?project=fall', 'PUT', {
    expected_version: 2,
    content: { version: 2, cta: { obsolete: null }, channels: { meta: null } }
  })
})
it('에이전트 설정은 상위 설정으로 돌린 키를 빼고 저장한다', async () => {
  await button('답변 형식')
  expect(container.querySelector('textarea')).toBeTruthy()
  await select('적용 범위', 'agent:performance')
  expect(container.textContent).not.toContain('어조·길이')
  expect(container.querySelector('textarea')).toBeNull()
  await select('결론 먼저', 'inherit')
  await select('핵심 요약', 'false')
  await button('답변 형식 저장')
  expect(request).toHaveBeenCalledWith('/agents/performance/settings', 'PUT', {
    response_format: { key_summary: false }
  })
})

it('규칙 제안은 바뀐 토큰 순서와 코드를 읽을 수 있게 표시하고 새 코드 원문을 보존한다', async () => {
  const apply = vi.fn()
  const rules = {
    ...naming,
    separator: '-',
    levels: { ...naming.levels, campaign: ['channel', 'brand'] },
    codes: { ...naming.codes, channel: { ...naming.codes.channel, campaign: { label: '직접 운영' } } }
  }
  const proposal = {
    rules,
    report: { examples: 3, matched: 2, separator: '-', level: 'campaign', unmatched: ['봄'], problems: [] }
  }
  await act(async () =>
    root.render(<RuleProposal current={naming} proposal={proposal} disabled={false} apply={apply} />)
  )
  expect(container.textContent).toContain('캠페인 토큰 순서 · 채널 · 브랜드')
  expect(container.textContent).toContain('브랜드 · 채널 · 목표 코드 · 날짜 → 채널 · 브랜드')
  expect(container.textContent).toContain('허용 코드 · 채널 · campaign · 표시 이름')
  expect(container.textContent).toContain('맞지 않는 예시 · 봄')
  expect(container.textContent).not.toMatch(/separator|brand|channel|objective|date/)
  expect(apply).not.toHaveBeenCalled()
  await button('제안 적용')
  expect(apply).toHaveBeenCalledOnce()
})
