import { BasicChecks } from './TaskResult'
import type { TaskInfo } from './model'
import type { ReviewSummary } from './Review'
import { VersionSources } from './Research'
import { useContext, useEffect, useRef, useState } from 'react'
import { Service, useResource, Wait } from './state'
import type { Enums } from './enums'
import type { Agent } from './Connectors'
import { agentMessage, names, showsCurrentStep, type Input, type Approval, type Project, type Artifact } from './model'
import { Inbox } from './Inbox'
import { startedWith, type Attribution } from './pipeline'

export interface Card extends Attribution, TaskInfo {
  step_title?: string | null
  review?: ReviewSummary
  run_id: string
  playbook_id: string
  agent: string
  status: Enums['run_status']
  step: string
  tag: Enums['inbox_tag'] | null
  updated_at: string
  ended_at: string | null
  reason: { kind: string; message: string; cancel_only?: boolean } | null
  artifacts: (Pick<Artifact, 'artifact_id' | 'title' | 'type'> & { version: number })[]
  lane: Enums['board_lane']
  flag: Enums['board_flag'] | null
  turn: boolean
  block_kind: Enums['kanban_block_reason'] | null
  step_known: boolean
}
export type BoardResource = ReturnType<typeof useResource<{ cards: Card[] }>>
export const lanes: Enums['board_lane'][] = ['ready', 'planning', 'working', 'review', 'done']
const blocks: Partial<Record<Enums['kanban_block_reason'], string>> = {
  capability: '필요한 기능 없음',
  transient: '일시 오류'
}
interface Props {
  board: BoardResource
  project: Project
  items: (Approval | Input)[]
  open: (id: string, n: number) => void
  converse: (run: string) => void
  ask: (prompt: string) => void
  initialRun?: string
}
interface Step {
  title?: string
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
function Writing({ card }: { card: Card }) {
  const run = useResource<{ steps: Step[] }>('/runs/' + card.run_id)
  const draft = run.data?.steps.find(s => s.step_key === 'draft')
  return draft?.status === 'running' && draft.attempt > 1 && draft.error
    ? <strong>다시 쓰는 중 · 시도 {draft.attempt}회</strong> : null
}
function boardStep(card: Card, book?: Book) {
  if (card.status === 'reviewing' || card.status === 'succeeded' || card.lane === 'ready') return
  if (!card.step_known) return '단계 확인 불가'
  const title = card.step_title || book?.steps.find(s => s.key === card.step)?.title
  if (!title) return
  if (!showsCurrentStep(card)) return '멈춘 단계: ' + title
  if (card.status === 'running' && card.review?.current?.outcome === 'returned' && !card.step_title) return
  return '지금: ' + title
}
function Checks({ card, book, agents }: { card: Card; book?: Book; agents: Agent[] }) {
  const run = useResource<{ steps: Step[] }>('/runs/' + card.run_id)
  const status = { pending: '대기', running: '진행', succeeded: '완료', failed: '실패', skipped: '건너뜀' }
  if (!run.data) return <Wait resource={run} />
  return (
    <div className="hv-stack">
      {run.data.steps.map((s, i) => (
        <div className="hv-sheet" key={s.step_key}>
          <strong>{s.title || book?.steps.find((t) => t.key === s.step_key)?.title || i + 1 + '단계'}</strong>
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
// 사유 원문에는 내부 이름이 섞인다. 실행 종류나 멈춘 단계로 원인을 추측하지 않는다.
const failureReasons = new Map([
  ['error', '오류가 발생해 작업을 마치지 못했습니다.']
])

function Failure({ card, ask }: Pick<Props, 'ask'> & { card: Card }) {
  const { runs } = useContext(Service)
  const run = runs?.find(r => r.id === card.run_id)
  const origin = run?.request_origin
  // 입력 폼의 요청 글이 비어 있으면 서버는 인자 전체를 JSON으로 기록한다.
  const prompt = origin && origin.truncated === false && (origin.source === 'chat' ||
    (origin.source === 'form' && origin.text === run?.args.request)) ? origin.text : ''
  return <>
    <p>실패한 실행입니다. {failureReasons.get(card.reason?.kind ?? '') ?? '실패 원인을 확인할 수 없습니다.'}</p>
    {prompt.trim() && !/https?:\/\/\S*\*\*\*/i.test(prompt)
      ? <button onClick={() => ask(prompt)}>같은 요청으로 다시 위임</button>
      : <p>채팅에서 CMO 에이전트에게 다시 요청하세요.</p>}
  </>
}

function Drawer({
  card,
  book,
  agents,
  close,
  project,
  items,
  open,
  converse,
  ask
}: Props & { card: Card; book?: Book; agents: Agent[]; close: () => void }) {
  const [tab, set] = useState('연결 산출물')
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus()
  }, [])
  const actions = items.filter((i) => (i.tag === 'approval' ? i.run_id : i.ref.id) === card.run_id)
  const { labels } = useContext(Service)
  const stage = card.step_title && boardStep(card)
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
            {card.task_name || book?.title || names[card.playbook_id] || '작업 상세'}
          </h2>
          <button onClick={close}>닫기</button>
        </div>
        <BasicChecks item={card} />
        {stage && <span className="hv-meta">{card.flag && labels[card.flag] + ' · '}{stage}</span>}
        {startedWith(card) && <p className="hv-meta">{startedWith(card)}</p>}
        {actions.length > 0 ? (
          <Inbox project={project} items={actions} open={open} />
        ) : (
          card.flag === 'failed' ? <Failure card={card} ask={ask} />
            : card.reason?.message && <p>{agentMessage(card.reason.message, agents)}</p>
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
// 기존 칸반처럼 카드마다 마지막 갱신(끝난 일은 끝난) 일시를 월·일 시:분으로 보인다.
function when(at: string | null) {
  return at ? new Date(at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''
}
export function Board(props: Props) {
  const { labels, agents } = useContext(Service)
  const { board } = props
  const books = useResource<{ playbooks: Book[] }>('/playbooks', false)
  const [id, select] = useState(props.initialRun ?? '')
  const [who, filter] = useState('')
  const trigger = useRef<HTMLButtonElement>(null)
  if (!board.data) return <Wait resource={board} />
  const name = (card: Card) => agents?.find((a) => a.id === card.agent || a.profile === card.agent)?.name
  const cards = board.data.cards.map((card) => ({
    card,
    book: books.data?.playbooks.find((b) => b.id === card.playbook_id)
  }))
  const shown = cards.filter(({ card }) => !who || card.agent === who)
  const current = cards.find((c) => c.card.run_id === id)
  return (
    <div className="hv-split">
      <div className="hv-stack">
        <div className="hv-actions" role="group" aria-label="에이전트별 보기">
          <button aria-pressed={!who} onClick={() => filter('')}>전체</button>
          {agents?.map((a) => (
            <button key={a.id} aria-pressed={who === a.id} onClick={() => filter(a.id)}>
              {a.name}
            </button>
          ))}
        </div>
        <div className="hv-board" aria-label="작업 보드" tabIndex={0}>
          {lanes.map((lane) => {
            const group = shown.filter((c) => c.card.lane === lane)
            return (
              <section key={lane} aria-label={labels[lane]}>
                <h2>
                  {labels[lane]} {group.length}
                  {group.some((c) => c.card.turn) && (
                    <span className="hv-attention" role="img" aria-label="내 차례 있음"> ●</span>
                  )}
                </h2>
                {!group.length && <p className="hv-meta">카드 없음</p>}
                {group.map(({ card, book }) => {
                  const stage = boardStep(card, book)
                  const approvals = props.items.filter(i => i.tag === 'approval' && i.run_id === card.run_id).length
                  const activity = card.status === 'reviewing' ? names.reviewing
                    : card.status === 'running' && card.review?.current?.outcome === 'returned' ? '다시 만드는 중' : ''
                  const stopped = card.flag === 'failed' || card.flag === 'interrupted'
                  const warn = stopped || card.flag === 'blocked' || card.flag === 'stalled'
                  const flag = card.flag && (warn ? '⚠ ' : '') + labels[card.flag] +
                    (card.block_kind ? ': ' + (blocks[card.block_kind] || '') : '')
                  return (
                    <button
                      className={card.turn ? 'hv-card' : 'hv-sheet'}
                      key={card.run_id}
                      aria-expanded={card.run_id === id}
                      ref={card.run_id === id ? trigger : undefined}
                      onClick={() => select(card.run_id)}
                    >
                      <strong>{card.task_name || book?.title || names[card.playbook_id] || '작업'}</strong>
                      <BasicChecks item={card} />
                      {card.basic_checks_only && card.status === 'running' && card.step === 'draft' && <Writing card={card} />}
                      {name(card) && <span className="hv-owner">{name(card)}</span>}
                      {activity && <strong>{activity}</strong>}
                      {card.turn && (
                        <span className="hv-attention">
                          ● 내 차례 · {card.reason?.cancel_only ? names.cancel_only
                            : approvals > 1 ? '승인할 결과 ' + approvals + '개'
                            : labels[card.tag || (lane === 'review' ? 'approval' : 'input_needed')]}
                        </span>
                      )}
                      {flag && <span>{flag}</span>}
                      <span className="hv-meta">
                        {lane === 'done'
                          ? (card.flag ? '' : labels.done + ' · ') + when(card.ended_at || card.updated_at)
                          : [stage, when(card.updated_at)].filter(Boolean).join(' · ')}
                      </span>
                      {startedWith(card) && <span className="hv-meta">{startedWith(card)}</span>}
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
        <p className="hv-meta">열은 실제 진행 상태가 정합니다. 카드를 누르면 단계·산출물·대화가 열립니다.</p>
      </div>
      {current && (
        <Drawer
          key={id}
          {...props}
          card={current.card}
          book={current.book}
          agents={agents || []}
          close={() => {
            select('')
            trigger.current?.focus()
          }}
        />
      )}
    </div>
  )
}
export function BoardCounts({ board }: { board: BoardResource }) {
  const { labels } = useContext(Service)
  const cards = board.data?.cards
  return (
    <ul className="hv-lanes" aria-label="작업 보드 열별 개수">
      {lanes.map((lane) => {
        const group = cards?.filter((c) => c.lane === lane)
        return (
          <li key={lane}>
            <span>{labels[lane]}</span>
            <span>
              {group?.some((c) => c.turn) && <span className="hv-attention" role="img" aria-label="내 차례 있음">● </span>}
              {group ? group.length : '…'}
            </span>
          </li>
        )
      })}
    </ul>
  )
}
