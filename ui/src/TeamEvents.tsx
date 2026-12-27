import { useContext } from 'react'
import type { Agent } from './Connectors'
import { recordedReply, Answer } from './History'
import { Inbox } from './Inbox'
import { names, type Approval, type Artifact, type Input, type Project } from './model'
import { Service } from './state'
import { BasicChecks, resultStatus } from './TaskResult'
import { Opinion, type ReviewEvent } from './Review'
import type { ChatEvent } from './ChatEvents'

type Origin = { text: string; truncated: boolean }
type Entry = {
  seq: number
  ts: string | null
  run_id: string | null
  agent: string | null
} & (
  | { kind: 'delegation'; from: string; to: string; request: string | null; title: string | null; origin: Origin | null }
  | ({ kind: 'review'; artifacts: ReviewEvent['versions'] } & ReviewEvent)
  | { kind: 'reply'; text: string }
  | { kind: 'progress'; status: string }
  | { kind: 'result'; artifact_id: string; version: number; status: string; differences: { field: string }[] }
  | { kind: 'inbox'; tag: 'approval' | 'input_needed'; ref: { id: string } }
)
export type Page = { items: Entry[]; next_cursor: string | null }
export interface Cards {
  project: Project
  list: Artifact[]
  items: (Approval | Input)[]
  open: (id: string, n: number) => void
}

function name(agents: Agent[], id: string | null) {
  return agents.find(a => a.id === id || a.profile === id)?.name ||
    (id === 'user' ? '나' : id === 'system' ? '시스템' : '에이전트')
}

function Original({ origin }: { origin: Origin | null }) {
  if (!origin) return <div className="hv-origin hv-meta">원래 요청 기록 없음</div>
  const body = <>
    <p className="hv-prose">{origin.text}</p>
    {origin.truncated && <span className="hv-meta">앞 4,000자까지만 기록됐습니다.</span>}
  </>
  return origin.text.length > 180 || origin.text.split('\n').length > 5
    ? <details className="hv-origin"><summary>내 원래 요청</summary>{body}</details>
    : <div className="hv-origin"><strong className="hv-meta">내 원래 요청</strong>{body}</div>
}

export function handoffs(entries: Entry[], agents: Agent[], statuses: string[], list: Artifact[] = []): ChatEvent[] {
  const events: ChatEvent[] = []
  for (const e of entries) {
    if (e.kind === 'review') {
      const target = e.versions[0]
      const task = target && list.find(a => a.artifact_id === target.artifact_id)?.versions.find(v => v.version === target.version)
      const previous = e.status === 'decided' && e.versions.some(v =>
        e.artifacts.some(a => a.artifact_id === v.artifact_id && a.version > v.version))
      events.push({ time: e.ts ?? undefined, seq: e.seq,
        card: <Opinion key={e.kind + e.seq} review={e} task={task} at={e.ts} previous={previous} /> })
      continue
    }
    if (e.kind !== 'delegation' && e.kind !== 'reply') continue
    const assignment = e.kind === 'delegation'
    const sender = name(agents, assignment ? e.from : e.agent)
    const text = assignment ? e.request || e.title : recordedReply(e.text, statuses)
    if (!assignment && !text) continue
    events.push({
      time: e.ts ?? undefined, seq: e.seq,
      card: <div className="hv-reply" key={e.kind + e.seq}>
        <span className="hv-initial" aria-hidden="true">{sender.slice(0, 1)}</span>
        <div className="hv-bubble">
          <strong className="hv-meta">{sender} → {assignment ? name(agents, e.to) + ' · 위임' : 'CMO 에이전트 · 대답'}</strong>
          {assignment && <Original origin={e.origin} />}
          {text && (assignment ? <p className="hv-prose">{text}</p> : <Answer text={text} />)}
        </div>
      </div>
    })
  }
  return events
}

function Result({ event, list, open, owner }: Pick<Cards, 'list' | 'open'> & {
  event: Extract<Entry, { kind: 'result' }>; owner: string
}) {
  const { labels } = useContext(Service)
  const item = list.find(x => x.artifact_id === event.artifact_id)
  const version = item?.versions.find(v => v.version === event.version)
  const fields = new Set(event.differences.map(d => names[d.field.split('.')[0]]).filter(Boolean))
  return <div className="hv-sheet">
    <strong className="hv-meta">{owner} → CMO 에이전트 · 결과</strong>
    <div className="hv-between">
      <h3>{version?.task_name || item?.title || '산출물'} · v{event.version}</h3>
      <BasicChecks item={version} />
      <span className="hv-chip">{resultStatus(labels, event.status, version)}</span>
    </div>
    {!!fields.size && <p>요청과 다름: {[...fields].join(' · ')}</p>}
    {item && <div><button onClick={() => open(item.artifact_id, event.version)}>옆에서 열기</button></div>}
  </div>
}

// 새 기록부터 보면서 같은 버전의 초안·검사·승인을 마지막 상태 한 장으로 합친다.
export function teamEvents(entries: Entry[], agents: Agent[], statuses: string[], cards: Cards, only: boolean) {
  const seen = new Set<string>()
  const events = only ? [] : handoffs(entries, agents, statuses, cards.list)
  for (const e of entries) {
    const owner = name(agents, e.agent)
    const time = e.ts ?? undefined
    const key = e.kind + e.seq
    if (e.kind === 'progress' && !only) {
      events.push({ time, seq: e.seq, card: <p className="hv-meta" key={key}>{owner} · {names[e.status]}</p> })
    }
    if (e.kind === 'result') {
      const id = e.artifact_id + ':' + e.version
      if (seen.has(id)) continue
      seen.add(id)
      events.push({ time, seq: e.seq, card: <Result key={key} owner={owner} event={e} list={cards.list} open={cards.open} /> })
    }
    if (e.kind === 'inbox') {
      const item = cards.items.find(i => i.ref.id === e.ref.id && i.tag === e.tag)
      if (!item) continue
      const batch = item.tag === 'approval' && item.batch_id
      const id = batch || item.ref.id
      if (seen.has(id)) continue
      seen.add(id)
      const group = batch ? cards.items.filter(i => i.tag === 'approval' && i.batch_id === batch) : [item]
      events.push({ time, seq: e.seq, card: <Inbox key={key} inline items={group} project={cards.project} open={cards.open} /> })
    }
  }
  // 정체는 실행 전이가 아니어서 흐름 사건 없이 인박스에서만 생긴다.
  for (const item of cards.items) {
    if (item.tag !== 'stalled' || !entries.some(e => e.run_id === item.ref.id)) continue
    events.push({ time: item.since, card: <Inbox key={item.ref.id} inline items={[item]}
      project={cards.project} open={cards.open} /> })
  }
  return events
}
