import { VersionSources } from './Research'
import { useContext, useEffect, useRef, useState } from 'react'
import { Service, useResource, Wait } from './state'
import type { Enums } from './enums'
import type { Agent } from './Connectors'
import { agentMessage, names, type Input, type Approval, type Project, type Artifact } from './model'
import { Inbox } from './Inbox'

interface Card {
  run_id: string
  playbook_id: string
  agent: string
  status: Enums['run_status']
  step: string
  tag: Enums['inbox_tag'] | null
  kanban_task_id: string | null
  updated_at: string
  reason: { message: string } | null
  artifacts: (Pick<Artifact, 'artifact_id' | 'title' | 'type'> & { version: number })[]
}
interface Task {
  id: string
  status: Enums['kanban_status']
  block_kind: Enums['kanban_block_reason'] | null
}
const columns = ['대기', '진행', '내 차례', '막힘', '완료']
const blocks = {
  dependency: '선행 작업 대기',
  capability: '필요한 기능 없음',
  transient: '일시 오류',
  needs_input: '입력 필요'
}
function column(card: Card, task?: Task) {
  if (card.tag || card.status === 'waiting_human' || card.status === 'interrupted') return '내 차례'
  if (card.status === 'failed' && task?.status !== 'blocked')
    return task?.status === 'triage' || task?.status === 'review' ? '내 차례' : '완료'
  if (card.status === 'succeeded' || card.status === 'cancelled') return '완료'
  switch (task?.status) {
    case 'review':
      return '내 차례'
    case 'blocked':
      return task.block_kind && task.block_kind !== 'needs_input' ? '막힘' : '내 차례'
    case 'running':
      return '진행'
    case 'done':
      return '완료'
    case undefined:
      return card.status === 'running' ? '진행' : '대기'
    default:
      return '대기'
  }
}
interface Props {
  project: Project
  items: (Approval | Input)[]
  open: (id: string, n: number) => void
  converse: (run: string) => void
}
interface Step {
  step_key: string
  status: Enums['step_status']
  attempt: number
  error?: { message?: string } | string
}
interface Book {
  id: string
  title: string
  steps: { key: string; title: string }[]
}
function Checks({ card, book, agents }: { card: Card; book?: Book; agents: Agent[] }) {
  const run = useResource<{ steps: Step[] }>('/runs/' + card.run_id)
  const status = { pending: '대기', running: '진행', succeeded: '완료', failed: '실패', skipped: '건너뜀' }
  if (!run.data) return <Wait resource={run} />
  return (
    <div className="hv-stack">
      {run.data.steps.map((s, i) => (
        <div className="hv-sheet" key={s.step_key}>
          <strong>{book?.steps.find((t) => t.key === s.step_key)?.title || i + 1 + '단계'}</strong>
          <span>
            {status[s.status]} · 시도 {s.attempt}회
          </span>
          {s.error && (
            <p>{agentMessage(typeof s.error === 'string' ? s.error : s.error.message || '', agents)}</p>
          )}
        </div>
      ))}
      {!run.data.steps.length && <p>아직 실행한 단계가 없습니다.</p>}
    </div>
  )
}
function Drawer({
  card,
  book,
  agents,
  close,
  project,
  items,
  open,
  converse
}: Props & { card: Card; book?: Book; agents: Agent[]; close: () => void }) {
  const [tab, set] = useState('연결 산출물')
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus()
  }, [])
  const actions = items.filter((i) => (i.tag === 'approval' ? i.run_id : i.ref.id) === card.run_id)
  return (
    <aside
      className="hv-panel hv-drawer"
      aria-label="카드 상세"
      onKeyDown={(e) => {
        if (e.key === 'Escape') close()
      }}
    >
      <div className="hv-section">
        <div className="hv-between">
          <h2 ref={heading} tabIndex={-1}>
            {book?.title || names[card.playbook_id] || '작업 상세'}
          </h2>
          <button onClick={close}>닫기</button>
        </div>
        {actions.length > 0 ? (
          <Inbox project={project} items={actions} open={open} />
        ) : (
          card.reason?.message && <p>{agentMessage(card.reason.message, agents)}</p>
        )}
        <nav className="hv-actions" aria-label="카드 상세 항목">
          {['연결 산출물', '증거', '대화', '검사 결과'].map((t) => (
            <button key={t} aria-current={tab === t ? 'page' : undefined} onClick={() => set(t)}>
              {t}
            </button>
          ))}
        </nav>
        {tab === '연결 산출물' &&
          (card.artifacts.length ? (
            card.artifacts.map((v) => (
              <button key={v.artifact_id + ':' + v.version} onClick={() => open(v.artifact_id, v.version)}>
                {v.title} · v{v.version}
              </button>
            ))
          ) : (
            <p>저장된 산출물이 없습니다.</p>
          ))}
        {tab === '증거' && <BoardEvidence card={card} />}
        {tab === '대화' && <button onClick={() => converse(card.run_id)}>이 실행의 대화 보기</button>}
        {tab === '검사 결과' && <Checks card={card} book={book} agents={agents} />}
      </div>
    </aside>
  )
}
function BoardEvidence({ card }: { card: Card }) {
  const reports = card.artifacts.filter((v) => v.type === 'research')
  if (!reports.length) return <p>연결된 리서치 증거가 없습니다.</p>
  return (
    <>
      {reports.map((v) => (
        <VersionSources key={v.artifact_id + ':' + v.version} id={v.artifact_id} n={v.version} />
      ))}
    </>
  )
}
export function Board(props: Props) {
  const { labels } = useContext(Service)
  const board = useResource<{ cards: Card[] }>('/projects/' + props.project.id + '/board')
  const hermes = useResource<{ columns: { tasks: Task[] }[] }>(
    board.data?.cards.some((c) => c.kanban_task_id) ? '/api/plugins/kanban/board' : null
  )
  const agents = useResource<{ agents: Agent[] }>('/agents')
  const books = useResource<{ playbooks: Book[] }>('/playbooks', false)
  const [id, select] = useState('')
  const trigger = useRef<HTMLButtonElement>(null)
  if (!board.data) return <Wait resource={board} />
  const tasks = new Map(hermes.data?.columns.flatMap((c) => c.tasks).map((t) => [t.id, t]))
  const cards = board.data.cards.map((card) => {
    const task = tasks.get(card.kanban_task_id || '')
    return {
      card,
      task,
      lane: column(card, task),
      book: books.data?.playbooks.find((b) => b.id === card.playbook_id)
    }
  })
  const current = cards.find((c) => c.card.run_id === id)
  return (
    <div className="hv-split">
      <div className="hv-stack">
        {hermes.error && <Wait resource={hermes} />}
        <div className="hv-board" aria-label="프로젝트 칸반" tabIndex={0}>
          {columns.map((title) => {
            const group = cards.filter((c) => c.lane === title)
            return (
              <section key={title} aria-label={title}>
                <h2 className={title === '내 차례' ? 'hv-attention' : ''}>
                  ● {title} {group.length}
                </h2>
                {!group.length && <p className="hv-meta">카드 없음</p>}
                {group.map(({ card, task, book }) => {
                  const reason = task?.block_kind && blocks[task.block_kind]
                  const stage = book?.steps.find((s) => s.key === card.step)?.title
                  const agent = agents.data?.agents.find(
                    (a) => a.id === card.agent || a.profile === card.agent
                  )
                  const tag =
                    card.tag ||
                    (task?.status === 'review' ? 'approval' : title === '내 차례' ? 'input_needed' : null)
                  return (
                    <button
                      className={title === '내 차례' ? 'hv-card' : 'hv-sheet'}
                      key={card.run_id}
                      aria-expanded={card.run_id === id}
                      title={reason || undefined}
                      onClick={(e) => {
                        trigger.current = e.currentTarget
                        select(card.run_id)
                      }}
                    >
                      <strong>
                        {title === '막힘' ? '⚠ ' : ''}
                        {book?.title || names[card.playbook_id] || '작업'}
                      </strong>
                      <span>
                        {tag
                          ? labels[tag]
                          : reason || (['대기', '진행'].includes(title) && stage) || names[card.status]}
                      </span>
                      <span className="hv-meta">
                        {agent?.name || '담당자'} ·{' '}
                        {new Date(card.updated_at).toLocaleString('ko-KR', {
                          month: 'numeric',
                          day: 'numeric',
                          hour: '2-digit',
                          minute: '2-digit'
                        })}
                      </span>
                      {card.artifacts.length > 0 && (
                        <span className="hv-chip">
                          {[...new Set(card.artifacts.map((v) => names[v.type] || '산출물'))].join(' · ')}
                        </span>
                      )}
                    </button>
                  )
                })}
              </section>
            )
          })}
        </div>
      </div>
      {current && (
        <Drawer
          key={id}
          {...props}
          card={current.card}
          book={current.book}
          agents={agents.data?.agents || []}
          close={() => {
            select('')
            trigger.current?.focus()
          }}
        />
      )}
    </div>
  )
}
