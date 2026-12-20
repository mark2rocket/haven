import { useContext, useEffect, useRef, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import { names } from './model'
import type { Agent } from './Connectors'

interface Playbook {
  id: string
  title: string
  agent: string
  steps: { key: string; title: string; has_fixed_instruction: boolean }[]
  uses_instructions: boolean
  skills: { name: string; title: string; description: string }[]
  start: 'chat' | 'form'
}
interface Recent {
  artifact_id: string
  version: number
  title: string
  status: string
  created_at: string
  playbook_id: string
  pipeline_id: string | null
  instruction_revision: number | null
}
export interface Pipeline {
  id: string
  name: string
  description: string
  status: '있음' | '일부' | '없음'
  playbooks: Playbook[]
  request: string | null
  editable: boolean
  instruction_error?: string
  max_length: number
  current: { revision: number; text: string } | null
  revisions: number[]
  recent: Recent[]
}
interface Instruction {
  revision: number
  text: string
}
// 부분만 있는 파이프라인에서 아직 없는 것(파이프라인 정의의 설명과 같은 사실).
const missing: Record<string, string> = { analysis: '성과 분석은 아직 없음' }
// 스킬 설명의 첫 문장은 내부 플레이북 ID를 가리키는 안내다(에이전트용). 화면에는 그 뒤의 요청 설명만 보인다.
const guide = (description: string) => description.replace(/^[^:]*: Haven 플레이북 \S+ 로 가는 안내\.\s*/, '')
const day = (at: string) => new Date(at).toLocaleDateString('ko-KR', { month: 'numeric', day: 'numeric' })

function owners(pipe: Pipeline, agents: Agent[], solo: boolean) {
  const ids = solo ? ['cmo'] : [...new Set(pipe.playbooks.map((b) => b.agent))]
  return ids.map((id) => agents.find((a) => a.id === id)?.name).filter(Boolean).join(' · ')
}
function works(pipe: Pipeline) {
  return pipe.playbooks.map((b) => b.title).join(' · ')
}
function usePipelines(project?: string) {
  return useResource<{ pipelines: Pipeline[] }>('/pipelines' + (project ? '?project=' + encodeURIComponent(project) : ''))
}

export function PipelineStarters({ fill, disabled }: { fill: (text: string) => void; disabled: boolean }) {
  const list = usePipelines()
  if (!list.data) return null
  return (
    <div className="hv-actions" role="group" aria-label="파이프라인">
      <span className="hv-meta">파이프라인으로 시작</span>
      {list.data.pipelines.map((pipe) =>
        pipe.request ? (
          <button key={pipe.id} disabled={disabled} onClick={() => fill(pipe.request!)}>
            {pipe.name}
          </button>
        ) : (
          <span key={pipe.id} className="hv-meta">{pipe.name} · 아직 없음</span>
        )
      )}
    </div>
  )
}

export function Pipelines({ project, open, ask, form }: {
  project: string
  open: (id: string, n: number) => void
  ask: (prompt: string) => void
  form: (playbook: string) => void
}) {
  const { agents = [] } = useContext(Service)
  const list = usePipelines(project)
  const settings = useResource<{ team_mode: string }>('/settings')
  const [id, select] = useState('')
  const trigger = useRef<HTMLButtonElement | null>(null)
  if (!list.data) return <Wait resource={list} />
  const solo = settings.data?.team_mode === 'solo'
  const current = list.data.pipelines.find((p) => p.id === id)
  return (
    <div className="hv-split">
      <div className="hv-pipelines">
        {list.data.pipelines.map((pipe) => {
          const latest = pipe.recent[0]
          const body = (
            <>
              <strong>{pipe.name}</strong>
              {pipe.status === '없음' ? (
                <span>아직 없음</span>
              ) : (
                <span>
                  {works(pipe)}
                  {pipe.status === '일부' && '만 있음'}
                  {missing[pipe.id] && ' · ' + missing[pipe.id]}
                </span>
              )}
              {pipe.status !== '없음' && (
                <span className="hv-meta">
                  {owners(pipe, agents, solo)}
                  {latest ? ' · 최근 ' + day(latest.created_at) : ' · 최근 결과 없음'}
                </span>
              )}
            </>
          )
          return pipe.status === '없음' ? (
            <div key={pipe.id} className="hv-sheet hv-off" aria-disabled="true">
              {body}
              <span className="hv-meta">누를 수 없음</span>
            </div>
          ) : (
            <button key={pipe.id} className="hv-sheet" aria-expanded={pipe.id === id}
              onClick={(e) => {
                trigger.current = e.currentTarget
                select(pipe.id)
              }}>
              {body}
            </button>
          )
        })}
      </div>
      {current && (
        <Detail key={current.id} pipe={current} agents={agents} solo={solo} open={open} ask={ask} form={form}
          close={() => {
            select('')
            trigger.current?.focus()
          }} />
      )}
    </div>
  )
}

function Detail({ pipe, agents, solo, open, ask, form, close }: {
  pipe: Pipeline
  agents: Agent[]
  solo: boolean
  open: (id: string, n: number) => void
  ask: (prompt: string) => void
  form: (playbook: string) => void
  close: () => void
}) {
  const { labels } = useContext(Service)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus()
  }, [])
  const cmo = agents.find((a) => a.id === 'cmo')?.name || 'CMO 에이전트'
  const used = pipe.playbooks.filter((b) => b.uses_instructions)
  const skills = pipe.playbooks.flatMap((b) => b.skills)
  const forms = pipe.playbooks.filter((b) => b.start === 'form')
  return (
    <aside className="hv-panel hv-drawer" aria-label="파이프라인 상세"
      onKeyDown={(e) => {
        if (e.key === 'Escape') close()
      }}>
      <div className="hv-section">
        <div className="hv-between">
          <h2 ref={heading} tabIndex={-1}>{pipe.name}</h2>
          <button onClick={close}>닫기</button>
        </div>
        <h3>하는 일</h3>
        <p>{pipe.description}</p>
        {pipe.playbooks.length > 0 && <>
          <h3>순서 (고정)</h3>
          {pipe.playbooks.map((b) => (
            <div key={b.id}>
              <strong>{b.title}</strong>
              {!b.uses_instructions && <p className="hv-meta">이 작업에는 내 지침이 쓰이지 않습니다.</p>}
              <ol className="hv-steps">
                {b.steps.map((s) => (
                  <li key={s.key}>
                    {s.title}
                    {s.has_fixed_instruction && <span className="hv-chip">Haven 고정 지시</span>}
                  </li>
                ))}
              </ol>
            </div>
          ))}
          <h3>작업 시작 안내</h3>
          {skills.length ? skills.map((s) => (
            <details key={s.name}>
              <summary>{s.title}</summary>
              <p>{guide(s.description) || s.title}</p>
            </details>
          )) : <p className="hv-meta">이 파이프라인에는 작업 시작 안내가 없습니다.</p>}
        </>}
        <h3>내 지침</h3>
        {!used.length ? (
          <p>{pipe.playbooks.length ? '이 작업에는 내 지침이 쓰이지 않습니다.' : '아직 작업이 없어 내 지침을 둘 수 없습니다.'}</p>
        ) : (
          <>
            <p className="hv-meta">쓰이는 작업: {used.map((b) => b.title).join(' · ')}</p>
            <Instructions pipe={pipe} />
          </>
        )}
        <p className="hv-lock">바뀌지 않는 것: 순서, 검사, 승인</p>
        <h3>최근 결과</h3>
        {pipe.recent.length ? pipe.recent.map((r) => (
          <button key={r.artifact_id + ':' + r.version} onClick={() => open(r.artifact_id, r.version)}>
            {r.title} · v{r.version} · {day(r.created_at)} · {labels[r.status] || names[r.status] || r.status}
            <span className="hv-meta"> · {applied(r, pipe)}</span>
          </button>
        )) : <p className="hv-meta">아직 결과가 없습니다.</p>}
        {pipe.request && (
          <>
            <button className="hv-primary" onClick={() => ask(pipe.request!)}>{cmo}에게 위임하기</button>
            <p className="hv-meta">입력 칸에 요청 문장을 채울 뿐, 바로 실행하지 않습니다.</p>
          </>
        )}
        {forms.map((b) => (
          <p key={b.id}>
            {b.title}: 숫자를 직접 넣어야 해서 화면에서 시작합니다.{' '}
            <button onClick={() => form(b.id)}>{b.title} 화면 열기</button>
          </p>
        ))}
        {!pipe.request && !pipe.playbooks.length && <p>아직 없음</p>}
        {!solo && pipe.playbooks.length > 0 && (
          <p className="hv-meta">담당 · {owners(pipe, agents, false)}</p>
        )}
      </div>
    </aside>
  )
}

function applied(r: Recent, pipe: Pipeline) {
  if (!r.pipeline_id) return '적용 판 기록 없음'
  if (!pipe.playbooks.find((b) => b.id === r.playbook_id)?.uses_instructions) return '내 지침이 쓰이지 않는 작업'
  return r.instruction_revision ? '내 지침 ' + r.instruction_revision + '판 적용' : '내 지침 없이 실행'
}

function Instructions({ pipe }: { pipe: Pipeline }) {
  const { host } = useContext(Service)
  const a = useAction()
  const [draft, edit] = useState<string>()
  const [confirming, confirm] = useState(false)
  const [result, show] = useState<{ ok: boolean; text: string; revision?: number; reread?: string }>()
  const [past, pick] = useState<number>()
  const old = useResource<Instruction>(past ? '/pipelines/' + pipe.id + '/instructions/' + past : null, false)
  const before = pipe.current?.text || ''
  const field = useRef<HTMLTextAreaElement>(null)
  const review = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (confirming) review.current?.focus()
  }, [confirming])
  if (pipe.instruction_error)
    return (
      <div role="alert">
        <p>{pipe.instruction_error} 고칠 수 없음</p>
        <p className="hv-meta">이 파이프라인에서 판단 단계가 있는 작업은 시작되지 않습니다.</p>
      </div>
    )
  async function save(text: string) {
    const load = () => host.request<Pipeline>('/pipelines/' + pipe.id)
    try {
      const saved = await host.request<Instruction>('/pipelines/' + pipe.id + '/instructions', 'PUT', { text })
      const now = await load()
      const reread = now.current?.text ?? ''
      show({ ok: now.revisions[0] === saved.revision && reread === saved.text, text, revision: saved.revision, reread })
    } catch (error) {
      const now = await load().catch(() => undefined)
      const unchanged = now && (now.revisions[0] ?? 0) === (pipe.revisions[0] ?? 0)
      show({ ok: false, text: (error as Error).message +
        (unchanged ? ' 내 지침은 바뀌지 않았습니다.' : now ? '' : ' 바뀌었는지 다시 읽지 못했습니다. 화면을 새로 고쳐 확인하세요.') })
    }
    edit(undefined)
    confirm(false)
  }
  return (
    <div className="hv-stack">
      {result && (
        <div role={result.ok ? 'status' : 'alert'}>
          {result.ok ? (
            <>
              <p>{result.revision}판으로 저장했습니다. 다시 읽은 내용:</p>
              <p className="hv-prose hv-sheet">{result.reread || '(비움)'}</p>
            </>
          ) : result.revision ? (
            <p>저장했지만 다시 읽은 판이 다릅니다. 화면을 새로 고쳐 확인하세요.</p>
          ) : (
            <p>저장하지 못했습니다. {result.text}</p>
          )}
        </div>
      )}
      {draft === undefined ? (
        <>
          <p className="hv-prose hv-sheet">{before || '아직 내 지침이 없습니다.'}</p>
          <p className="hv-meta">
            {pipe.current ? pipe.current.revision + '판' : '판 없음'}
            {pipe.revisions.length > 1 && ' · 이전 지침 ' + (pipe.revisions.length - 1) + '개'}
          </p>
          <div className="hv-actions">
            {pipe.editable ? (
              <button onClick={() => { show(undefined); edit(before) }}>고치기</button>
            ) : (
              <p>고칠 수 없음</p>
            )}
          </div>
          {pipe.revisions.length > 1 && (
            <label>
              이전 판 보기
              <select value={past ?? ''} onChange={(e) => pick(Number(e.target.value) || undefined)}>
                <option value="">고르세요</option>
                {pipe.revisions.slice(1).map((n) => <option key={n} value={n}>{n}판</option>)}
              </select>
            </label>
          )}
          {past && (old.data ? <p className="hv-prose hv-sheet">{old.data.text || '(비운 판)'}</p> : <Wait resource={old} />)}
        </>
      ) : !confirming ? (
        <form onSubmit={(e) => { e.preventDefault(); confirm(true) }}>
          <label>
            내 지침
            <textarea ref={field} autoFocus value={draft} maxLength={pipe.max_length} onChange={(e) => edit(e.target.value)} />
          </label>
          <p className="hv-meta">{draft.length}/{pipe.max_length}자 · 비우면 내 지침 없이 실행합니다.</p>
          <div className="hv-actions">
            <button className="hv-primary" disabled={draft.trim() === before.trim()}>바뀌는 내용 확인</button>
            <button type="button" onClick={() => edit(undefined)}>취소</button>
          </div>
        </form>
      ) : (
        <section aria-label="저장 전 확인">
          <h4 ref={review} tabIndex={-1}>이렇게 바꿀까요?</h4>
          <p className="hv-meta">지금</p>
          <p className="hv-prose hv-sheet"><del>{before || '(없음)'}</del></p>
          <p className="hv-meta">바꿀 내용</p>
          <p className="hv-prose hv-sheet"><ins>{draft.trim() ? draft : '(비움)'}</ins></p>
          <p>다음에 시작하는 일부터 적용됩니다. 진행 중인 일은 시작할 때의 지침을 그대로 씁니다.</p>
          <div className="hv-actions">
            <button className="hv-primary" disabled={a.busy} onClick={() => void a.act(() => save(draft))}>저장</button>
            <button disabled={a.busy} onClick={() => confirm(false)}>다시 고치기</button>
          </div>
        </section>
      )}
      {a.feedback}
    </div>
  )
}
