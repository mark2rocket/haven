import { useCallback, useContext, useEffect, useState } from 'react'
import { Service, useResource, useAction, Wait } from './state'
import type { Host, Labels, Project } from './model'
import type { Enums } from './enums'
import { GatewayStatus } from './GatewayStatus'
import { FirstRun } from './FirstRun'
import { AgentDrafts, type AgentDraft } from './AgentInstructions'
import { TaskDrafts, type TaskDraft } from './Tasks'
import { Workspace } from './Workspace'

export function App({ host }: { host: Host }) {
  const [tasks] = useState(() => new Map<string, TaskDraft>())
  const [drafts] = useState(() => new Map<string, AgentDraft>())
  const [pending, setPending] = useState<boolean | undefined>(host.teamPending ? undefined : false)
  const [setupError, report] = useState('')
  const checkSetup = useCallback(() => {
    report('')
    host.teamPending?.().then(setPending, (e) => report(e.message))
  }, [host])
  useEffect(checkSetup, [checkSetup])
  const [unconfirmed, setUnconfirmed] = useState<boolean | undefined>(host.mode === 'Managed' ? undefined : false)
  const [tick, setTick] = useState(0),
    [live, setLive] = useState(false)
  const refresh = useCallback(() => setTick((n) => n + 1), [])
  const appearance = () => (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
  const [theme, setTheme] = useState(appearance)
  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const sync = () => setTheme(appearance())
    media.addEventListener('change', sync)
    return () => media.removeEventListener('change', sync)
  }, [])
  useEffect(() => {
    let timer: number | undefined
    const changed = () => {
      if (timer === undefined)
        timer = window.setTimeout(() => {
          timer = undefined
          refresh()
        }, 150)
    }
    const stop = host.subscribe(changed, (ok) => {
      setLive(ok)
      if (ok) changed()
    }, setUnconfirmed)
    return () => {
      stop()
      clearTimeout(timer)
    }
  }, [host, refresh])
  useEffect(() => {
    if (!live) {
      const id = setInterval(refresh, 5000)
      return () => clearInterval(id)
    }
  }, [live, refresh])
  return (
    <div className="hv-app" data-theme={theme} data-embedded={host.embedded}>
      <Service.Provider value={{ host, tick, refresh, labels: {} }}>
        {pending === undefined ? <Wait resource={{ error: setupError, retry: checkSetup }} /> : pending ? (
          <FirstRun finish={() => setPending(false)} />
        ) : (
          <TaskDrafts.Provider value={tasks}>
            <AgentDrafts.Provider value={drafts}>
              <Bootstrap
                unconfirmed={unconfirmed}
                live={live}
                theme={theme}
                toggle={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
              />
            </AgentDrafts.Provider>
          </TaskDrafts.Provider>
        )}
      </Service.Provider>
    </div>
  )
}
interface Theme {
  unconfirmed: boolean | undefined
  theme: string
  toggle: () => void
  live: boolean
}
function Bootstrap(props: Theme) {
  const service = useContext(Service)
  const enums = useResource<{ enums: { non_gate_artifact_type: Enums['artifact_type'][]; run_status: Enums['run_status'][] }; labels: Labels }>(
    '/enums',
    false
  )
  const projects = useResource<{ projects: Project[] }>('/projects')
  const health = useResource<{
    ok: boolean
    version: string
    hermes: { version: string }
    problems: string[]
  }>('/health', !service.host.embedded)
  const [openTeam, setTeam] = useState(false)
  const [selected, select] = useState(''),
    [creating, create] = useState(false)
  const project = projects.data?.projects.find((p) => p.id === selected) || projects.data?.projects[0]
  if (!enums.data || !projects.data || !health.data)
    return <Wait resource={!enums.data ? enums : !projects.data ? projects : health} />
  return (
    <Service.Provider value={{ ...service, labels: enums.data.labels, runStatuses: enums.data.enums.run_status }}>
      <header className={service.host.embedded ? 'hv-toolbar' : 'hv-bar'}>
        <strong className="hv-title">Haven</strong>
        {!service.host.embedded && (
          <span className="hv-status" role="status" data-state={!health.data.ok || props.unconfirmed ? 'error' : props.unconfirmed === undefined ? undefined : 'ok'}>
            {health.data.ok && props.unconfirmed === undefined && 'AI 계정 확인 중'}
            {props.unconfirmed && '로그인 확인 불가 · 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 다시 확인'}
            {!health.data.ok && (props.unconfirmed ? ' · ' : '') + health.data.problems.join(' · ')}
            {health.data.ok && props.unconfirmed === false && '연결됨 · Haven ' + health.data.version + ' · Hermes ' + health.data.hermes.version}
          </span>
        )}
        {service.host.gatewayRunning && <GatewayStatus read={service.host.gatewayRunning} />}
        {service.host.mode && <span>{service.host.mode}</span>}
        <label>
          프로젝트
          <select
            value={project?.id || ''}
            onChange={(e) => {
              setTeam(false)
              select(e.target.value)
              create(false)
            }}
          >
            {!project && <option value="">프로젝트 없음</option>}
            {projects.data.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <button onClick={() => create(true)}>새 프로젝트</button>
        <button onClick={props.toggle}>{props.theme === 'dark' ? '라이트 모드' : '다크 모드'}</button>
      </header>
      {creating || !project ? (
        <CreateProject
          cancel={project ? () => create(false) : undefined}
          created={(p) => {
            setTeam(false)
            select(p.id)
            create(false)
          }}
        />
      ) : (
        <Workspace
          openTeam={openTeam}
          changeProject={(id, team) => { setTeam(team); select(id) }}
          projects={projects.data.projects}
          key={project.id}
          project={project}
          nonGate={enums.data.enums.non_gate_artifact_type}
          live={props.live}
        />
      )}
    </Service.Provider>
  )
}
function CreateProject({ created, cancel }: { created: (p: Project) => void; cancel?: () => void }) {
  const { host } = useContext(Service),
    a = useAction()
  return (
    <section className="hv-onboard hv-sheet">
      <h1>첫 프로젝트를 준비하세요</h1>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          const fields = Object.fromEntries(new FormData(e.currentTarget))
          void a.act(async () => created(await host.request<Project>('/projects', 'POST', fields)))
        }}
      >
        <label>
          프로젝트 이름
          <input name="name" required autoFocus />
        </label>
        <label>
          프로젝트 코드
          <input name="slug" required pattern="[a-z0-9][a-z0-9_\-]{0,63}" placeholder="spring-launch" />
        </label>
        <div className="hv-fields">
          <label>
            시장
            <input name="market" required defaultValue="KR" />
          </label>
          <label>
            통화
            <input name="currency" required defaultValue="KRW" />
          </label>
        </div>
        <div className="hv-actions">
          <button className="hv-primary" disabled={a.busy}>
            프로젝트 만들기
          </button>
          {cancel && (
            <button type="button" onClick={cancel}>
              취소
            </button>
          )}
        </div>
        {a.feedback}
      </form>
    </section>
  )
}
