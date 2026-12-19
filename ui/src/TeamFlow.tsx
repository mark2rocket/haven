import { useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Service, useResource, Wait } from './state'
import { conversations, directLink, historyPath, threadKey, type Messages, type Thread } from './Threads'
import { recordedReply, Text, timestamp } from './History'
import { teamEvents, type Cards, type Page } from './TeamEvents'
import { moveCard } from './Inbox'
import { Composer } from './Composer'

export type Filters = { agent: string; artifact: string; only: boolean }
export const allTeam: Filters = { agent: '', artifact: '', only: false }

export function Chips({ filters, apply, project, projects, change, list }: {
  filters: Filters
  apply: (filters: Filters) => void
  project: string
  projects: Cards['project'][]
  change: (id: string) => void
  list: Cards['list']
}) {
  const { agents } = useContext(Service)
  return <div className="hv-actions hv-filters" role="group" aria-label="걸러 보기">
    <select aria-label="프로젝트 필터" value={project} onChange={e => change(e.target.value)}>
      {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
    </select>
    <select aria-label="팀원 필터" value={filters.agent} onChange={e => apply({ ...filters, agent: e.target.value })}>
      <option value="">팀원 전체</option>
      {agents?.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
    </select>
    <select aria-label="콘텐츠 필터" value={filters.artifact} onChange={e => apply({ ...filters, artifact: e.target.value })}>
      <option value="">콘텐츠 전체</option>
      {list.map(x => <option key={x.artifact_id} value={x.artifact_id}>{x.title}</option>)}
    </select>
    <button aria-pressed={filters.only} onClick={() => apply({ ...filters, only: !filters.only })}>산출물만</button>
  </div>
}

export function Members({ selected, choose, manage, talking }: {
  selected: string
  choose: (id: string) => void
  manage: () => void
  talking?: string
}) {
  const { agents, runs } = useContext(Service)
  return <div className="hv-members" role="group" aria-label="팀원 목록">
    <button aria-pressed={!selected} onClick={() => choose('')}>팀 전체</button>
    {agents?.map(a => {
      const working = runs?.some(r => r.agent === a.id && r.status === 'running')
      const status = talking === a.profile ? '대화 중' : working ? '작업 중' : runs ? '대기' : ''
      return <button key={a.id} aria-label={a.name} aria-description={status} aria-pressed={a.id === selected} onClick={() => choose(a.id)}>
        <span className="hv-initial" aria-hidden="true">{a.name[0]}</span>
        {a.name}<span className="hv-meta">{status}</span>
      </button>
    })}
    <button onClick={manage}>관리</button>
  </div>
}

const batch = 6
function useDirect(threads: Thread[]) {
  const { host, tick } = useContext(Service)
  const [cache, set] = useState<Record<string, Messages>>({})
  const [error, fail] = useState(false)
  const [attempt, retry] = useState(0)
  const saved = useRef(cache)
  saved.current = cache
  const paths = threads.map(historyPath).join('\n')
  useEffect(() => {
    let active = true
    fail(false)
    // 이전 쪽을 펼친 뒤에도 실시간 갱신 비용은 최신 한 묶음에 한정한다.
    const requests = paths ? paths.split('\n') : []
    for (const [i, path] of requests.entries()) {
      if (i >= batch && saved.current[path]) continue
      host.request<Messages>(path).then(data => {
        if (active) set(prev => ({ ...prev, [path]: data }))
      }, () => { if (active) fail(true) })
    }
    return () => { active = false }
  }, [paths, host, tick, attempt])
  return { cache, error, retry: () => retry(n => n + 1) }
}

function History({ path, threads, only, cards }: {
  path: string
  threads: Thread[]
  only: boolean
  cards: Cards
}) {
  const { agents = [], runStatuses = [], host } = useContext(Service)
  const latest = useResource<Page>(path)
  const [older, setOlder] = useState<Page>()
  const [loading, load] = useState(false)
  const [failed, fail] = useState(false)
  const [count, setCount] = useState(batch)
  const visible = only ? [] : threads.slice(0, count)
  const { cache, error, retry } = useDirect(visible)
  const cursor = (older || latest.data)?.next_cursor
  const more = !!cursor || (!only && count < threads.length)
  const scroll = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const anchor = useRef(0)
  async function previous() {
    if (loading || !more) return
    follow.current = false
    load(true)
    fail(false)
    try {
      if (cursor) {
        const page = await host.request<Page>(path + (path.includes('?') ? '&' : '?') + 'cursor=' + encodeURIComponent(cursor).replaceAll('.', '%2E'))
        setOlder({ items: [...(older || latest.data!).items, ...page.items], next_cursor: page.next_cursor })
      }
      anchor.current = scroll.current?.scrollHeight || 0
      setCount(n => n + batch)
    } catch {
      fail(true)
    } finally {
      load(false)
    }
  }
  const seen = new Set<string>()
  const entries = [...latest.data?.items || [], ...older?.items || []].filter(e => {
    const id = e.seq + e.kind
    if (seen.has(id)) return false
    seen.add(id)
    return true
  })
  const events = teamEvents(entries, agents, runStatuses, cards, only)
  for (const thread of visible) {
    const name = agents.find(a => a.profile === thread.agent)?.name || '팀원'
    cache[historyPath(thread)]?.messages.forEach((m, i) => {
      if (typeof m.content !== 'string' || !['user', 'assistant'].includes(m.role)) return
      const user = m.role === 'user'
      const text = user ? m.content : recordedReply(m.content, runStatuses)
      if (!text.trim() || text.trimStart().startsWith('# Kanban task ')) return
      events.push({
        time: m.timestamp,
        card: <div key={threadKey(thread) + ':' + i} className={user ? 'hv-request' : 'hv-reply'}>
          {!user && <span className="hv-initial" aria-hidden="true">{name[0]}</span>}
          <div className="hv-bubble">
            <strong className="hv-meta">{user ? '나 → ' + name : name + ' → 나'}</strong>
            <Text text={text} />
          </div>
        </div>
      })
    })
  }
  const time = (value?: string | number) => {
    const at = timestamp(value)
    return Number.isFinite(at) ? at : Infinity
  }
  events.sort((a, b) => time(a.time) - time(b.time) || (a.seq || 0) - (b.seq || 0))
  useLayoutEffect(() => {
    const el = scroll.current!
    if (follow.current) el.scrollTop = el.scrollHeight
    else if (anchor.current) el.scrollTop += el.scrollHeight - anchor.current
    anchor.current = 0
  })
  return <div ref={scroll} className="hv-history hv-flow" role="group" aria-label="팀 흐름" tabIndex={0}
    onKeyDown={moveCard} onScroll={e => {
      const el = e.currentTarget
      follow.current = el.scrollHeight - el.clientHeight - el.scrollTop < 24
      if (el.scrollTop < 8 && !follow.current && !failed) void previous()
    }}>
    {more && <button disabled={loading} onClick={previous}>{failed ? '이전 기록 다시 읽기' : '이전 기록 더 보기'}</button>}
    {visible.some(t => cache[historyPath(t)]?.pagination?.has_more) &&
      <p className="hv-meta">긴 직접 대화는 세션별 최근 메시지 500개까지 표시합니다.</p>}
    {error && <p role="alert">일부 대화를 읽지 못했습니다. <button onClick={retry}>다시 읽기</button></p>}
    {!latest.data && <Wait resource={latest} />}
    {events.map(e => e.card)}
    {latest.data && !events.length && !error && visible.every(t => cache[historyPath(t)]) &&
      <p className="hv-empty">{only ? '현재 조건에 맞는 산출물이나 내 차례가 없습니다.' : '이 프로젝트와 선택한 조건에 맞는 대화가 없습니다.'}</p>}
  </div>
}

export function TeamFlow({ filters, links, brief, ...cards }: Cards & {
  filters: Filters
  links: Thread[]
  brief: () => void
}) {
  const { agents = [] } = useContext(Service)
  const { agent, artifact, only } = filters
  const params = new URLSearchParams()
  if (agent) params.set('agent', agent)
  if (artifact) params.set('artifact_id', artifact)
  const path = '/projects/' + cards.project.id + '/team-flow' + (params.size ? '?' + params : '')
  const target = agents.find(a => a.id === (agent || 'cmo'))
  const direct = conversations(links.filter(directLink))
  const related = new Set(links.filter(t => t.artifact_id === artifact ||
    t.run_id && cards.list.some(x => x.artifact_id === artifact && x.versions.some(v => v.run_id === t.run_id))).map(threadKey))
  const threads = direct.filter(t => (!agent || t.agent === target?.profile) && (!artifact || related.has(threadKey(t))))
  return <section className="hv-chat hv-team">
    <History key={path} path={path} cards={cards} only={only} threads={threads} />
    {target && target.installed && !target.disabled ?
      <Composer key={target.profile} examples={false} name={target.name} brief={brief} profile={target.profile}
        project={cards.project.id} session={direct.find(t => t.agent === target.profile)?.session_id}
        links={links} /> : <p>대화 상대를 켜고 다시 시도하세요.</p>}
  </section>
}
