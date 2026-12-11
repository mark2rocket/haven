import { useCallback, useContext, useEffect, useRef, useState } from 'react'
import { Service, useResource, useAction, Wait } from './state'
import { names, versionPath } from './model'
import type { Host, Project, Approval, Artifact, Input, Labels, Run } from './model'
import type { Enums } from './enums'
import { GatewayStatus } from './GatewayStatus'
import { Inbox } from './Inbox'
import { ArtifactList, Viewer } from './Viewer'
import { RunForm } from './RunForm'
import { Settings } from './Settings'

const tabs = ['홈', '칸반', '채팅', '산출물', '에이전트·연동', '설정']
export function App({ host }: { host: Host }) {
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
    })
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
        <Bootstrap live={live} theme={theme} toggle={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))} />
      </Service.Provider>
    </div>
  )
}
interface Theme {
  theme: string
  toggle: () => void
  live: boolean
}
function Bootstrap(props: Theme) {
  const service = useContext(Service)
  const enums = useResource<{ enums: { non_gate_artifact_type: Enums['artifact_type'][] }; labels: Labels }>(
    '/enums',
    false
  )
  const projects = useResource<{ projects: Project[] }>('/projects')
  const health = useResource<{ ok: boolean; version: string; hermes: { version: string }; problems: string[] }>(
    '/health',
    false
  )
  const [selected, select] = useState(''),
    [creating, create] = useState(false)
  const project = projects.data?.projects.find((p) => p.id === selected) || projects.data?.projects[0]
  if (!enums.data || !projects.data || !health.data)
    return <Wait resource={!enums.data ? enums : !projects.data ? projects : health} />
  return (
    <Service.Provider value={{ ...service, labels: enums.data.labels }}>
      <header className={service.host.embedded ? 'hv-toolbar' : 'hv-bar'}>
        <strong className="hv-title">Haven</strong>
        {!service.host.embedded && (
          <span className="hv-status" data-state={health.data.ok ? 'ok' : 'error'}>
            {health.data.ok
              ? '연결됨 · Haven ' + health.data.version + ' · Hermes ' + health.data.hermes.version
              : health.data.problems.join(' · ')}
          </span>
        )}
        {service.host.gatewayRunning && <GatewayStatus read={service.host.gatewayRunning} />}
        {service.host.mode && <span>{service.host.mode}</span>}
        <label>
          프로젝트
          <select
            value={project?.id || ''}
            onChange={(e) => {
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
            select(p.id)
            create(false)
          }}
        />
      ) : (
        <Workspace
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
function Workspace({
  project,
  nonGate,
  live
}: {
  project: Project
  nonGate: Enums['artifact_type'][]
  live: boolean
}) {
  const { host } = useContext(Service),
    a = useAction()
  const [tab, setTab] = useState('홈'),
    [form, setForm] = useState(''),
    [detail, setDetail] = useState<{ id: string; n: number } | null>(null)
  const opener = useRef<HTMLElement | null>(null),
    palette = useRef<HTMLDialogElement>(null)
  const prefix = '/projects/' + project.id
  const inbox = useResource<{ items: (Input | Approval)[] }>('/inbox?project=' + project.id)
  const artifacts = useResource<{ artifacts: Artifact[] }>(prefix + '/artifacts')
  const runs = useResource<{ runs: Run[] }>(prefix + '/runs')
  const go = (t: string) => {
    setTab(t)
    setDetail(null)
    setForm('')
    if (palette.current?.open) palette.current.close()
  }
  const open = (id: string, n: number) => {
    opener.current = document.activeElement as HTMLElement
    setDetail({ id, n })
  }
  const close = () => {
    setDetail(null)
    opener.current?.focus()
  }
  const list = artifacts.data?.artifacts || []
  const unread = list
    .filter((x) => !x.archived && nonGate.includes(x.type))
    .flatMap((x) => x.versions.filter((v) => v.status === 'checked' && !v.read_at).map((v) => ({ x, v })))
  const count = inbox.data?.items.length
  const nav = tabs.map((t) => (
    <button key={t} aria-current={tab === t ? 'page' : undefined} onClick={() => go(t)}>
      {t}
    </button>
  ))
  const processing = runs.data?.runs.filter((r) => ['running', 'queued'].includes(r.status)).length
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        palette.current?.showModal()
      }
    }
    document.addEventListener('keydown', key)
    return () => document.removeEventListener('keydown', key)
  }, [])
  return (
    <div className="hv-workspace">
      {host.embedded && (
        <nav aria-label="작업 공간" className="hv-tabs">
          {nav}
        </nav>
      )}
      <div className="hv-layout">
        {!host.embedded && (
          <aside className="hv-sidebar">
            <nav className="hv-nav" aria-label="작업 공간">
              <button className="hv-attention" onClick={() => go('홈')}>
                ● 내 차례 {count ?? '…'}
              </button>
              {nav}
              <button onClick={() => palette.current?.showModal()}>빠른 이동 ⌘K</button>
            </nav>
          </aside>
        )}
        <main className="hv-work">
          <div className="hv-content">
            <div className="hv-between">
              <h1>{tab === '홈' ? project.name : tab}</h1>
              <span className="hv-meta">
                {live ? '이벤트 수신 중' : '주기적 새로고침'}
                {processing !== undefined && ' · 실행 ' + processing + '건'}
                {count !== undefined && ' · 내 차례 ' + count + '건'}
              </span>
            </div>
            {tab === '홈' && (
              <>
                <section className="hv-section">
                  <div className="hv-between">
                    <h2>내 차례 {count ?? ''}</h2>
                    <div className="hv-actions">
                      <button onClick={() => setForm('brief.create')}>브리프 시작</button>
                      {list.some((x) => !x.archived && x.type === 'brief' && x.effective_version) && (
                        <button onClick={() => setForm('tracking.build')}>추적 표 만들기</button>
                      )}
                    </div>
                  </div>
                  {form && (
                    <RunForm
                      key={form}
                      playbook={form}
                      project={project.id}
                      briefs={list}
                      done={() => setForm('')}
                    />
                  )}
                  {inbox.data ? (
                    <Inbox items={inbox.data.items} project={project} open={open} />
                  ) : (
                    <Wait resource={inbox} />
                  )}
                </section>
                <section className="hv-section">
                  <div className="hv-between">
                    <h2>완료·안 읽음 {artifacts.data ? unread.length : '…'}</h2>
                    {unread.length > 0 && (
                      <button
                        disabled={a.busy}
                        onClick={() =>
                          void a.act(async () => {
                            for (const { x, v } of unread)
                              await host.request(versionPath(x.artifact_id, v.version) + '/read', 'POST')
                          })
                        }
                      >
                        모두 읽음
                      </button>
                    )}
                  </div>
                  {!artifacts.data ? (
                    <Wait resource={artifacts} />
                  ) : !unread.length ? (
                    <p className="hv-empty">새로 읽을 산출물이 없습니다.</p>
                  ) : (
                    unread.map(({ x, v }) => (
                      <button key={x.artifact_id + ':' + v.version} onClick={() => open(x.artifact_id, v.version)}>
                        ● {x.title} · v{v.version}
                      </button>
                    ))
                  )}
                  {a.feedback}
                </section>
                <section className="hv-section">
                  <h2>프로젝트 진행</h2>
                  {!runs.data ? (
                    <Wait resource={runs} />
                  ) : runs.data.runs.length ? (
                    runs.data.runs.map((r) => (
                      <div className="hv-between hv-sheet" key={r.id}>
                        <span>{names[r.playbook_id] || '플레이북'}</span>
                        <span className="hv-chip">{names[r.status]}</span>
                      </div>
                    ))
                  ) : (
                    <p className="hv-empty">브리프를 시작하면 진행 상황이 여기에 표시됩니다.</p>
                  )}
                </section>
              </>
            )}
            {tab === '산출물' &&
              !detail &&
              (artifacts.data ? <ArtifactList list={list} open={open} /> : <Wait resource={artifacts} />)}
            {tab === '산출물' && detail && (
              <Viewer
                wide
                key={detail.id}
                id={detail.id}
                n={detail.n}
                list={list}
                select={(n) => setDetail({ ...detail, n })}
                close={close}
              />
            )}
            {tab === '설정' && <Settings project={project} />}
            {!['홈', '산출물', '설정'].includes(tab) && <p className="hv-empty">준비 중</p>}
          </div>
        </main>
        {detail && tab !== '산출물' && (
          <Viewer
            key={detail.id}
            id={detail.id}
            n={detail.n}
            list={list}
            select={(n) => setDetail({ ...detail, n })}
            close={close}
          />
        )}
      </div>
      <dialog ref={palette}>
        <h2>빠른 이동</h2>
        <div className="hv-nav">
          {nav}
          {list.map((x) => (
            <button
              key={x.artifact_id}
              onClick={() => {
                go('산출물')
                open(x.artifact_id, x.effective_version || x.versions.at(-1)!.version)
              }}
            >
              {x.title}
            </button>
          ))}
          <button onClick={() => palette.current?.close()}>닫기</button>
        </div>
      </dialog>
    </div>
  )
}
