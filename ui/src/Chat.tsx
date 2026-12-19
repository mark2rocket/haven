import { useContext, useEffect, useRef, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import { type Artifact, type Project, type Approval, type Input } from './model'
import type { Agent } from './Connectors'
import { chatEvents } from './ChatEvents'
import { History } from './History'
import { Sources, type Evidence } from './Research'
import { conversations, directLink, threadKey as key, threadLabel, type Thread, type Destination } from './Threads'

interface Props {
  links: ReturnType<typeof useResource<{ threads: Thread[] }>>
  roster: ReturnType<typeof useResource<{ agents: Agent[] }>>
  onTitle: (key: string, title?: string) => void
  onActive: (key?: string) => void
  brief: () => void
  project: Project
  projects: Project[]
  list: Artifact[]
  start: Destination
  items: (Approval | Input)[]
  open: (id: string, n: number) => void
}
function Composer({
  name,
  examples,
  brief,
  profile,
  project,
  session,
  initial,
  sent
}: {
  examples: boolean
  name: string
  brief: () => void
  profile: string
  project: string
  session?: string
  initial?: string
  sent: (id: string) => void
}) {
  const { host } = useContext(Service),
    a = useAction()
  const [text, set] = useState(initial || '')
  const field = useRef<HTMLTextAreaElement>(null)
  function suggest(question: string) {
    set(question)
    field.current?.focus()
  }
  return (
    <>
      {examples && !a.busy && <div className="hv-starters">
        <h3>어떤 캠페인을 준비하고 계세요?</h3>
        <div className="hv-actions">
          <button onClick={brief}>브리프 만들기</button>
          <button disabled={!!text} onClick={() => suggest('캠페인 목표를 구체화하고 싶어요. 어떤 것부터 정하면 될까요?')}>목표 정리하기</button>
          <button disabled={!!text} onClick={() => suggest('우리 제품의 핵심 고객을 정하고 싶어요. 필요한 정보를 질문해 주세요.')}>핵심 고객 찾기</button>
        </div>
      </div>}
      <form className="hv-composer"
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
        <div className="hv-row">
          <textarea ref={field} aria-label="메시지" placeholder={name + '에게 말하기…'} rows={1} required value={text} disabled={a.busy} onChange={(e) => set(e.target.value)} />
          <button type="button" onClick={brief}>브리프 시작</button>
          <button className="hv-primary" disabled={a.busy || !text.trim()}>보내기</button>
        </div>
        {a.busy && <p role="status">답변을 기다리고 있습니다…</p>}
        {a.feedback}
      </form>
    </>
  )
}
export function Chat({ project, projects, list, start, items, open, links: projectLinks, roster, onActive, onTitle, brief }: Props) {
  const sources = useContext(Sources)
  const { dismiss } = sources
  const [axis, choose] = useState(start.id ? '산출물' : '프로젝트')
  const [profile, setProfile] = useState(''),
    [filter, setFilter] = useState(true)
  const [artifact, setArtifact] = useState(start.id),
    [number, setNumber] = useState(start.n)
  const [selected, select] = useState(start.thread),
    [run, setRun] = useState(start.run)
  const [draft, compose] = useState<string | undefined>(start.prompt)
  const { host, runs, labels } = useContext(Service)
  const agents = roster.data?.agents || []
  const recipient = profile || agents.find((a) => a.id === 'cmo')?.profile || agents[0]?.profile || ''
  const current = list.find((a) => a.artifact_id === artifact) || list[0]
  const version = current?.versions.find((v) => v.version === number) || current?.versions.at(-1)
  const target = axis === '산출물' ? version?.run_id : run
  const scope = 'project=' + encodeURIComponent(project.id)
  const byAgent = useResource<{ threads: Thread[] }>(axis === '에이전트' && recipient
    ? '/threads?agent=' + encodeURIComponent(recipient) + (filter ? '&' + scope : '') : null)
  const links = axis === '에이전트' ? byAgent : projectLinks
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
  const threads = conversations(matches)
  const cmo = agents.find((a) => a.id === 'cmo')
  const home = selected === undefined && axis === '프로젝트' && !run
  const directCMO = new Set(all.filter(t => t.agent === cmo?.profile && directLink(t)).map(key))
  const latest = threads.find(t => directCMO.has(key(t)))
  const active = draft !== undefined ? undefined : home ? latest :
    selected ? threads.find(t => key(t) === selected) : threads[0]
  const activeKey = active && key(active)
  useEffect(() => onActive(activeKey), [onActive, activeKey])
  // 최신 대화는 진입할 때만 고른다. 새 연결 알림이 작성 중인 대화 상대를 바꾸면 안 된다.
  useEffect(() => {
    if (!home || draft !== undefined || !roster.data || !links.data) return
    if (activeKey) select(activeKey)
    else compose('')
  }, [home, draft, roster.data, links.data, activeKey])
  const otherProject = active && active.project_id !== project.id ? active.project_id : null
  const otherEvidence = useResource<{ evidence: Evidence[] }>(
    otherProject ? '/projects/' + encodeURIComponent(otherProject) + '/evidence' : null
  )
  const agentName = (p: string) => agents.find((a) => a.profile === p)?.name || '에이전트'
  const related = active ? all.filter((t) => key(t) === key(active)) : []
  const delegated = active && !related.some(directLink)
  const destination = active?.agent || (home ? cmo?.profile || '' : recipient)
  const isNew = !active && (draft !== undefined || (home && !!links.data))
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
  return (
    <div className="hv-chat">
      <details className="hv-find" open={host.embedded || !!start.run || !!start.id}>
        <summary>대화 찾기</summary>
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
                {agentName(t.agent)} · {threadLabel(t, t.project_id === project.id ? list : [])}
              </button>
            ))
          ) : (
            <p className="hv-empty">연결된 대화가 없습니다.</p>
          )}
        </div>
      </details>
      <section className="hv-conversation">
        {!host.embedded && !roster.data && <Wait resource={roster} />}
        {active && (
          <>
            <h2>
              {agentName(active.agent)}{delegated ? ' · ' + labels.delegation + ' 대화 · 읽기 전용' : '와 대화'}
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
                <History onTitle={onTitle} thread={active} name={agentName(active.agent)}
                  events={otherProject ? [] : chatEvents({
                    project, list, items, related, agents, runs, open, delegation: labels.delegation,
                    version: axis === '산출물' && current && version
                      ? { id: current.artifact_id, n: version.version } : undefined,
                    run
                  })} />
              </Sources.Provider>
            )}
          </>
        )}
        {roster.data && links.data && (isNew || (active && !delegated && active.project_id === project.id)) && (
          <>
            {isNew && <h2>{agentName(destination)} · 새 대화</h2>}
            {canSend ? (
              <Composer
                examples={isNew && !draft && destination === cmo?.profile}
                name={agentName(destination)}
                brief={brief}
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
