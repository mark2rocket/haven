import { useContext, useEffect, useRef } from 'react'
import { Service, useResource, Wait } from './state'
import type { Artifact } from './model'
import { BoardCounts, type BoardResource } from './Board'

export interface Thread {
  project_id: string
  session_id: string
  direct: boolean
  agent: string
  artifact_id: string | null
  version: number | null
  run_id: string | null
  created_at: string | null
  last_message_at?: number
}
export interface Message {
  timestamp?: number | string
  role: string
  content: string | null
  tool_calls?: { function?: { name: string; arguments: string } }[]
}
export interface Messages {
  messages: Message[]
  pagination?: { has_more: boolean }
}

export function historyPath(thread: Thread) {
  return '/api/sessions/' + encodeURIComponent(thread.session_id) +
    '/messages?profile=' + encodeURIComponent(thread.agent) + '&inline_images=false'
}

export function firstRequest(data: Messages) {
  const content = data.messages.find(m => m.role === 'user')?.content
  if (typeof content !== 'string') return ''
  return Array.from(content.trim().replace(/\s+/g, ' ')).slice(0, 48).join('')
}

export interface Destination {
  run?: string
  id?: string
  n?: number
  prompt?: string
  thread?: string
}

export const threadKey = (t: Thread) => [t.project_id, t.agent, t.session_id].join(':')
export const directLink = (t: Thread) => t.direct === true

export function conversations(links: Thread[]) {
  const latest = new Map<string, Thread>()
  for (const link of links) {
    const key = threadKey(link)
    const prior = latest.get(key)
    // 실행 연결이 뒤에 추가되어도 직접 세션의 메시지 시각을 우선한다.
    if (!prior || link.last_message_at != null ||
        (prior.last_message_at == null && created(link) > created(prior))) latest.set(key, link)
  }
  return [...latest.values()].sort((a, b) => recent(b) - recent(a) || created(b) - created(a))
}

function created(t: Thread) {
  return Date.parse(t.created_at || '') || 0
}

function recent(t: Thread) {
  return t.last_message_at == null ? created(t) : t.last_message_at * 1000
}

export function threadLabel(t: Thread, list: Artifact[]) {
  const linked = list.find(x => x.artifact_id === t.artifact_id)
  if (linked) return linked.title + (t.version ? ' · v' + t.version : '')
  return when(t)
}

function when(t: Thread) {
  if (!recent(t)) return ''
  return new Date(recent(t)).toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' })
}

export const projectTabs = ['홈', '작업 보드', '산출물']

export function Sidebar({ tab, go, count, links, list, active, converse, titles, remember, members, board, failures }: {
  failures: React.ReactNode
  members?: React.ReactNode
  board: BoardResource
  titles: Record<string, string | undefined>
  remember: (key: string, title: string) => void
  tab: string
  go: (tab: string) => void
  count?: number
  links: ReturnType<typeof useResource<{ threads: Thread[] }>>
  list: Artifact[]
  active?: string
  converse: (start: Destination) => void
}) {
  const { agents, host } = useContext(Service)
  const all = links.data?.threads || []
  const threads = conversations(all)
  const linked = new Map<string, string>()
  const direct = new Set<string>()
  for (const link of all) {
    const key = threadKey(link)
    if (directLink(link)) direct.add(key)
    if (linked.has(key)) continue
    const item = list.find(x => x.artifact_id === link.artifact_id) ||
      (link.run_id && list.find(x => x.versions.some(v => v.run_id === link.run_id)))
    if (item) linked.set(key, item.title)
  }

  // 열린 대화의 요청은 History에서 재사용한다. 다른 대화는 보이는 행만 한 번에 하나씩 읽는다.
  const recent = useRef<HTMLDivElement>(null)
  const loading = useRef(false)
  useEffect(() => {
    const root = recent.current
    if (!root || loading.current || !('IntersectionObserver' in window)) return
    const observer = new IntersectionObserver(entries => {
      const entry = entries.find(e => e.isIntersecting)
      if (!entry || loading.current) return
      const thread = threads[Array.from(root.children).indexOf(entry.target)]
      if (!thread) return
      observer.disconnect()
      loading.current = true
      host.request<Messages>(historyPath(thread) + '&order=oldest&limit=8').then(firstRequest).catch(() => '').then(title => {
        loading.current = false
        remember(threadKey(thread), title)
      })
    }, { root })
    threads.forEach((t, i) => {
      const key = threadKey(t)
      // 현재 세션은 History가 최신 페이지를 받은 뒤 그 안에 첫 요청이 없을 때만 조회한다.
      if (direct.has(key) && !linked.has(key) && titles[key] === undefined &&
          (tab !== '채팅' || key !== active || key in titles))
        observer.observe(root.children[i])
    })
    return () => observer.disconnect()
  })

  function page(target: string, label = target, current = tab === target) {
    return <button aria-current={current ? 'page' : undefined} onClick={() => go(target)}>{label}</button>
  }
  return (
    <aside className="hv-sidebar">
      <nav className="hv-nav" aria-label="작업 공간">
        <button className={count ? 'hv-attention' : ''} onClick={() => go('홈')}>● 내 차례 {count ?? '…'}</button>
        {failures}
        {page('작업 보드')}
        <BoardCounts board={board} />
        {members || <>
        <h2>최근 대화</h2>
        <div ref={recent} className="hv-recent" aria-label="최근 대화" role="group">
          {!links.data ? <Wait resource={links} /> : threads.map(t => {
            const name = agents?.find(a => a.profile === t.agent)?.name || '에이전트'
            const key = threadKey(t)
            return <button key={key} aria-current={tab === '채팅' && key === active ? 'page' : undefined}
              onClick={() => converse({ thread: key })}>
              <span aria-hidden="true" className="hv-initial">{name.slice(0, 1)}</span>
              <span className="hv-topic">
                <span>{linked.get(key) || titles[key]}</span>
                <span className="hv-meta">{name}{when(t) && ' · ' + when(t)}</span>
              </span>
            </button>
          })}
        </div>
        <button onClick={() => converse({ prompt: '' })}>＋ 새 대화</button>
        </>}
        <div className="hv-switch">
          {page('설정', '설정 · AI 계정')}
          <div>
            {page('채팅')}
            {page('홈', '프로젝트', projectTabs.includes(tab))}
            {page('에이전트')}
            {page('파이프라인')}
          </div>
        </div>
      </nav>
    </aside>
  )
}
