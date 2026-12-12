import { useContext, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import { type Artifact, type Project, type Approval, type Input } from './model'
import type { Agent } from './Connectors'
import { Inbox } from './Inbox'
import { History } from './History'
import { Sources, VersionSources, type Evidence } from './Research'

interface Thread {
  project_id: string
  session_id: string
  agent: string
  artifact_id: string | null
  version: number | null
  run_id: string | null
  created_at: string
}
export interface Destination {
  run?: string
  id?: string
  n?: number
  prompt?: string
}
interface Props {
  project: Project
  projects: Project[]
  list: Artifact[]
  start: Destination
  items: (Approval | Input)[]
  open: (id: string, n: number) => void
}
function Composer({
  profile,
  project,
  session,
  initial,
  sent
}: {
  profile: string
  project: string
  session?: string
  initial?: string
  sent: (id: string) => void
}) {
  const { host } = useContext(Service),
    a = useAction()
  const [text, set] = useState(initial || '')
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!text.trim()) return
        void a.act(async () => {
          if (!host.chat) throw Error('채팅에 연결할 수 없습니다.')
          const id = await host.chat({ project, profile, session, text: text.trim() })
          set('')
          sent(id)
        })
      }}
    >
      <label>
        메시지
        <textarea required value={text} disabled={a.busy} onChange={(e) => set(e.target.value)} />
      </label>
      <button className="hv-primary" disabled={a.busy || !text.trim()}>
        보내기
      </button>
      {a.busy && <p role="status">답변을 기다리고 있습니다…</p>}
      {a.feedback}
    </form>
  )
}
export function Chat({ project, projects, list, start, items, open }: Props) {
  const sources = useContext(Sources)
  const { dismiss } = sources
  const [axis, choose] = useState(start.id ? '산출물' : '프로젝트')
  const [profile, setProfile] = useState(''),
    [filter, setFilter] = useState(true)
  const [artifact, setArtifact] = useState(start.id),
    [number, setNumber] = useState(start.n)
  const [selected, select] = useState(''),
    [run, setRun] = useState(start.run)
  const [draft, compose] = useState<string | undefined>(start.prompt)
  const roster = useResource<{ agents: Agent[] }>('/agents')
  const agents = roster.data?.agents || []
  const recipient = profile || agents.find((a) => a.id === 'cmo')?.profile || agents[0]?.profile || ''
  const current = list.find((a) => a.artifact_id === artifact) || list[0]
  const version = current?.versions.find((v) => v.version === number) || current?.versions.at(-1)
  const target = axis === '산출물' ? version?.run_id : run
  const scope = 'project=' + encodeURIComponent(project.id)
  const links = useResource<{ threads: Thread[] }>(
    '/threads?' +
      (axis === '에이전트' ? 'agent=' + encodeURIComponent(recipient) + (filter ? '&' + scope : '') : scope)
  )
  const direct = useResource<{ threads: Thread[] }>(
    axis === '산출물' && current ? '/threads?artifact_id=' + encodeURIComponent(current.artifact_id) : null
  )
  const all = links.data?.threads || []
  const matches =
    axis === '산출물'
      ? [
          ...all.filter((t) => target && t.run_id === target),
          ...(direct.data?.threads || []).filter(
            (t) => t.project_id === project.id && t.version === version?.version
          )
        ]
      : all.filter((t) => !target || t.run_id === target)
  const threads = matches.filter(
    (t, i) =>
      i ===
      matches.findIndex(
        (x) => x.session_id === t.session_id && x.agent === t.agent && x.project_id === t.project_id
      )
  )
  const key = (t: Thread) => [t.project_id, t.agent, t.session_id].join(':')
  const active = draft === undefined ? threads.find((t) => key(t) === selected) || threads[0] : undefined
  const otherProject = active && active.project_id !== project.id ? active.project_id : null
  const otherEvidence = useResource<{ evidence: Evidence[] }>(
    otherProject ? '/projects/' + encodeURIComponent(otherProject) + '/evidence' : null
  )
  const agentName = (p: string) => agents.find((a) => a.profile === p)?.name || '에이전트'
  const related = active ? all.filter((t) => key(t) === key(active)) : []
  const runs = new Set(related.map((t) => t.run_id).filter(Boolean))
  const approvals = items.filter(
    (i) =>
      i.tag === 'approval' &&
      (axis === '산출물'
        ? i.artifact_id === current?.artifact_id && i.version === version?.version
        : runs.has(i.run_id))
  )
  const delegated = active && !related.some((t) => !t.run_id && !t.artifact_id)
  const destination = active?.agent || recipient
  const canSend = agents.some((a) => a.profile === destination && !a.disabled && a.installed)
  function reset() {
    dismiss()
    select('')
    compose(undefined)
    setRun(undefined)
  }
  function create(p: string) {
    reset()
    choose('프로젝트')
    setProfile(p)
    compose('')
  }
  const cmo = agents.find((a) => a.id === 'cmo')
  return (
    <div className="hv-chat">
      <div className="hv-section">
        <div className="hv-actions">
          {['프로젝트', '에이전트', '산출물'].map((t) => (
            <button
              key={t}
              aria-current={axis === t ? 'page' : undefined}
              onClick={() => {
                reset()
                choose(t)
              }}
            >
              {t}
            </button>
          ))}
        </div>
        {axis === '산출물' && (
          <>
            <label>
              산출물 선택
              <select
                value={current?.artifact_id || ''}
                onChange={(e) => {
                  reset()
                  setArtifact(e.target.value)
                  setNumber(undefined)
                }}
              >
                {list.map((x) => (
                  <option key={x.artifact_id} value={x.artifact_id}>
                    {x.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              버전 선택
              <select
                value={version?.version || ''}
                onChange={(e) => {
                  reset()
                  setNumber(Number(e.target.value))
                }}
              >
                {current?.versions.map((v) => (
                  <option key={v.version} value={v.version}>
                    v{v.version}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        {axis === '에이전트' && (
          <label className="hv-check">
            <input
              type="checkbox"
              checked={filter}
              onChange={(e) => {
                reset()
                setFilter(e.target.checked)
              }}
            />
            이 프로젝트만
          </label>
        )}
        {axis !== '산출물' && (
          <>
            <label>
              대화 상대
              <select
                value={recipient}
                onChange={(e) => {
                  reset()
                  setProfile(e.target.value)
                }}
              >
                {agents.map((a) => (
                  <option key={a.id} value={a.profile}>
                    {a.name}
                    {a.disabled ? ' · 꺼짐' : ''}
                  </option>
                ))}
              </select>
            </label>
            <button disabled={!recipient} onClick={() => create(recipient)}>
              새 대화
            </button>
          </>
        )}
        {run && <button onClick={reset}>실행 필터 해제</button>}
        {!roster.data ? (
          <Wait resource={roster} />
        ) : !links.data ? (
          <Wait resource={links} />
        ) : axis === '산출물' && current && !direct.data ? (
          <Wait resource={direct} />
        ) : threads.length ? (
          threads.map((t) => (
            <button
              key={key(t)}
              aria-pressed={active && key(active) === key(t)}
              onClick={() => {
                dismiss()
                select(key(t))
                compose(undefined)
              }}
            >
              {axis === '에이전트' &&
                !filter &&
                (projects.find((p) => p.id === t.project_id)?.name || '다른 프로젝트') + ' · '}
              {agentName(t.agent)} · {new Date(t.created_at).toLocaleString('ko-KR')}
            </button>
          ))
        ) : (
          <p className="hv-empty">연결된 대화가 없습니다.</p>
        )}
      </div>
      <section className="hv-section">
        {active && (
          <>
            <h2>
              {agentName(active.agent)} · {delegated ? '위임 대화 · 읽기 전용' : '직접 대화'}
            </h2>
            {delegated && !otherProject && cmo && (
              <button onClick={() => create(cmo.profile)}>CMO에게 지시하기</button>
            )}
            {otherProject && !otherEvidence.data ? (
              <Wait resource={otherEvidence} />
            ) : (
              <Sources.Provider
                value={otherEvidence.data ? { ...sources, list: otherEvidence.data.evidence } : sources}
              >
                <History thread={active} name={agentName(active.agent)} />
              </Sources.Provider>
            )}
            {active.project_id === project.id && (
              <>
                {list
                  .filter((x) => x.type === 'research')
                  .flatMap((x) =>
                    x.versions
                      .filter((v) =>
                        axis === '산출물'
                          ? x === current && v === version
                          : runs.has(v.run_id) ||
                            related.some((t) => t.artifact_id === x.artifact_id && t.version === v.version)
                      )
                      .map((v) => (
                        <div className="hv-stack" key={x.artifact_id + v.version}>
                          <h3>
                            {x.title} · v{v.version}
                          </h3>
                          <VersionSources id={x.artifact_id} n={v.version} />
                        </div>
                      ))
                  )}
                {approvals.length > 0 && <Inbox items={approvals} project={project} open={open} />}
              </>
            )}
          </>
        )}
        {(draft !== undefined || (active && !delegated && active.project_id === project.id)) && (
          <>
            {draft !== undefined && <h2>{agentName(destination)} · 새 대화</h2>}
            {canSend ? (
              <Composer
                key={active ? key(active) : destination}
                project={project.id}
                profile={destination}
                session={active?.session_id}
                initial={draft}
                sent={(id) => {
                  select([project.id, destination, id].join(':'))
                  compose(undefined)
                }}
              />
            ) : (
              <p>대화 상대를 켜고 다시 시도하세요.</p>
            )}
          </>
        )}
      </section>
    </div>
  )
}
