import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, vi, onTestFinished } from 'vitest'
import { App } from '../src/App'
import contract from '../../plugin/haven_marketing/enums.json'
import type { Host } from '../src/model'

export const agent = {
  id: 'researcher',
  name: '리서치 에이전트',
  profile: 'haven-researcher',
  disabled: false,
  guard_pending: false,
  installed: true,
  active_runs: 0,
  access: [],
  builtin: true,
  model: null,
  description: ''
}
export const connector = {
  id: 'ego_browser',
  title: 'ego 브라우저',
  status: 'disconnected',
  planned: false,
  login_session: true,
  readers: []
}
export async function workspace(extra: Record<string, unknown> = {}, options: Partial<Host> = {}) {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  window.matchMedia = () =>
    ({ matches: false, addEventListener() {}, removeEventListener() {} }) as MediaQueryList
  const db: Record<string, unknown> = {
    '/enums': contract,
    '/projects': { projects: [{ id: 'p', name: '가을', settings: {} }] },
    '/health': { ok: true, version: '0.1.0', hermes: { version: '1.0.2' } },
    '/projects/p/artifacts': { artifacts: [] },
    '/projects/p/runs': { runs: [] },
    '/inbox?project=p': { items: [], unread: [] },
    '/agents': { agents: [agent] },
    '/connectors': { connectors: [connector] },
    ...extra
  }
  const request = vi.fn(async (path: string, method = 'GET', body?: unknown) => {
    const key = (method === 'GET' ? '' : method + ' ') + path
    if (!(key in db)) throw Error('고정 응답 없음 ' + key)
    const result = db[key]
    if (result instanceof Error) throw result
    return typeof result === 'function' ? result(body) : structuredClone(result)
  })
  const el = document.createElement('div')
  document.body.append(el)
  const root = createRoot(el)
  onTestFinished(async () => {
    await act(async () => root.unmount())
    el.remove()
  })
  const host: Host = {
    embedded: true,
    request: request as Host['request'],
    subscribe: () => () => {},
    ...options
  }
  await act(async () => root.render(<App host={host} />))
  function button(label: string, where: Element = el) {
    const b = [...where.querySelectorAll('button')].find(
      (b) => (b.ariaLabel || b.textContent)?.trim() === label
    )
    expect(b, label).toBeDefined()
    return b!
  }
  async function click(label: string, where?: Element) {
    await act(async () => button(label, where).click())
  }
  async function change(field: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement, value: string) {
    await act(async () => {
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(field, value)
      field.dispatchEvent(new Event(field.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
    })
  }
  return { el, button, click, change, request, db }
}
/** 파이프라인 카드(이름·묶인 일·담당이 한 버튼에 있다)를 이름으로 찾는다. */
export function card(el: Element, name: string) {
  const found = [...el.querySelectorAll<HTMLButtonElement>('.hv-pipelines button')]
    .find((b) => b.querySelector('strong')?.textContent === name)
  expect(found, name).toBeDefined()
  return found!
}
