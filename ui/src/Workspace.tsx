import { ProjectFolders } from './ProjectFolders'
import { TeamFlow, Chips, Members, allTeam, type Filters } from './TeamFlow'
import { AssetHub, type Asset } from './Assets'
import { Trust } from './Lift'
import { Imports } from './Imports'
import { Board, type Card } from './Board'
import { Pipelines } from './Pipelines'
import { Management } from './Management'
import { Activity, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { Service, useResource, useAction, Wait } from './state'
import { names, showsCurrentStep, versionPath } from './model'
import type { Project, Approval, Artifact, Input, Run } from './model'
import type { Enums } from './enums'
import { Chat } from './Chat'
import { Sidebar, projectTabs, type Destination, type Thread } from './Threads'
import { Sources, type Source, type Evidence } from './Research'
import { EvidencePanel } from './EvidencePanel'
import type { Agent, Connector } from './Connectors'
import { Inbox } from './Inbox'
import { ArtifactList, Viewer } from './Viewer'
import { contentBooks } from './ContentForm'
import { RunForm } from './RunForm'
import { Settings } from './Settings'

const tabs = ['채팅', ...projectTabs, '에이전트', '파이프라인', '관리·연동', '설정']
export function Workspace({
  project,
  openTeam, changeProject,
  projects,
  nonGate,
  live
}: {
  project: Project
  openTeam: boolean
  changeProject: (id: string, team: boolean) => void
  projects: Project[]
  nonGate: Enums['artifact_type'][]
  live: boolean
}) {
  const service = useContext(Service)
  const roster = useResource<{ agents: Agent[] }>('/agents')
  const { host, refresh } = service,
    a = useAction()
  const [tab, setTab] = useState(openTeam ? '에이전트' : '채팅'),
    [form, setForm] = useState(''),
    [detail, setDetail] = useState<{ id: string; n: number } | null>(null)
  const [expandedFrom, expandFrom] = useState('')
  const [keepPipeline, keepPanel] = useState(false)
  const [center, showCenter] = useState(false)
  const [settingsTab, openSettings] = useState<string>()
  const [hub, showHub] = useState(false)
  const [review, showReview] = useState(false)
  const [link, setLink] = useState<Asset>()
  function start(book: string, asset?: Asset) {
    go('홈')
    setLink(asset)
    setForm(book)
  }
  const track = (asset: Asset) => start('tracking.build', asset)
  const [filters, filter] = useState(allTeam)
  const [talking, talk] = useState<string>()
  const team = tab === '에이전트'
  function apply(next: Filters) {
    if (!team) go('에이전트')
    filter(next)
  }
  const members = team && <Members selected={filters.agent} choose={agent => apply({ ...filters, agent })}
    talking={talking} manage={() => go('관리·연동')} />
  const [chat, setChat] = useState<Destination>({})
  const [chatVisit, setChatVisit] = useState(0)
  const [titles, setTitles] = useState<Record<string, string | undefined>>({})
  const remember = useCallback((key: string, title?: string) => {
    setTitles(old => key in old && (title === undefined || old[key] === title) ? old : { ...old, [key]: title })
  }, [])
  const [active, setActive] = useState<string>()
  const links = useResource<{ threads: Thread[] }>('/threads?project=' + encodeURIComponent(project.id))
  const [source, show] = useState<Source>()
  const fromChip = useRef<HTMLElement | null>(null)
  const connectors = useResource<{ connectors: Connector[] }>('/connectors')
  const evidence = useResource<{ evidence: Evidence[] }>('/projects/' + project.id + '/evidence')
  function showSource(s: Source) {
    const focused = document.activeElement as HTMLElement
    if (!source || !focused?.closest('.hv-panel')) fromChip.current = focused
    show(s)
  }
  function converse(start: Destination) {
    go('채팅')
    setChat(start)
  }
  const opener = useRef<HTMLElement | null>(null),
    palette = useRef<HTMLDialogElement>(null)
  const prefix = '/projects/' + project.id
  const inbox = useResource<{ items: (Input | Approval)[]; unread: { artifact_id: string; version: number; title: string }[] }>('/inbox?project=' + project.id)
  const artifacts = useResource<{ artifacts: Artifact[] }>(prefix + '/artifacts')
  const runs = useResource<{ runs: Run[] }>(prefix + '/runs')
  const board = useResource<{ cards: Card[] }>(prefix + '/board')
  const [approvalTarget, targetApproval] = useState<string>()
  const approval = inbox.data?.items.find(i => i.tag === 'approval' && i.artifact_id === detail?.id &&
    i.version === detail.n && (i.status === 'pending' || i.status === 'drifted'))
  const showApproval = approval && (() => {
    go('홈')
    targetApproval(approval.ref.id)
  })
  const [failureVisit, visitFailure] = useState(0)
  const failed = board.data?.cards.filter(card => card.flag === 'failed') ?? []
  const failures = failed.length > 0 && <button onClick={() => {
    go('작업 보드')
    visitFailure(failureVisit + 1)
  }}>확인 필요 {failed.length}건</button>
  const go = (t: string) => {
    targetApproval(undefined)
    visitFailure(0)
    if (t === '파이프라인') keepPanel(false)
    if (t === '에이전트') {
      filter(allTeam)
      // 다른 창에서 기존 방에 이어 쓴 경우 연결 이벤트가 없다.
      links.retry()
    }
    expandFrom('')
    setTab(t)
    showCenter(false)
    openSettings(undefined)
    showHub(false)
    showReview(false)
    setLink(undefined)
    if (t === '채팅') setChatVisit(n => n + 1)
    setChat({})
    show(undefined)
    setDetail(null)
    setForm('')
    if (palette.current?.open) palette.current.close()
  }
  const open = (id: string, n: number) => {
    const type = list.find(x => x.artifact_id === id)?.type
    if (!team && tab !== '채팅' && type && ['strategy', 'media_plan', 'incrementality', 'performance_summary', 'content_plan', 'copy', 'creative_brief', 'asset'].includes(type)) setTab('산출물')
    opener.current = document.activeElement as HTMLElement
    show(undefined)
    setDetail({ id, n })
  }
  const close = () => {
    if (expandedFrom) {
      setTab(expandedFrom)
      expandFrom('')
    }
    show(undefined)
    setDetail(null)
    opener.current?.focus()
  }
  const list = artifacts.data?.artifacts || []
  const unread = inbox.data?.unread ?? []
  const count = inbox.data?.items.length
  const approvals = inbox.data?.items.filter((item): item is Approval => item.tag === 'approval') ?? []
  const batches = inbox.data && approvals.filter(item => item.type === 'asset')
  const approvalRuns = approvals.flatMap(item => item.run_id ? [item.run_id] : [])
  const multiple = new Set(approvalRuns).size < approvalRuns.length
  const navButton = (t: string) => (
    <button key={t} aria-current={tab === t ? 'page' : undefined} onClick={() => go(t)}>
      {t}
    </button>
  )
  const nav = tabs.map(navButton)
  const processing = runs.data?.runs.filter((r) => ['running', 'queued', 'reviewing'].includes(r.status)).length
  // 정체는 로그가 멈춘 뒤 실행·인박스를 다시 읽을 때 판정된다.
  useEffect(() => {
    if (!live) return
    // 실행 목록이 먼저 갱신되고 마지막 인박스 알림이 빠져도 다시 읽는다.
    const timer = setInterval(refresh, processing ? 5000 : 30000)
    return () => clearInterval(timer)
  }, [live, processing, refresh])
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
    <Service.Provider value={{ ...service, nonGate, agents: roster.data?.agents, runs: runs.data?.runs, talk }}>
    <Sources.Provider
      value={{ list: evidence.data?.evidence || [], show: showSource, dismiss: () => show(undefined) }}
    >
      <div className="hv-workspace">
        {host.embedded && (
          <nav aria-label="작업 공간" className="hv-tabs">
            {nav}
          </nav>
        )}
        <div className="hv-layout">
          {!host.embedded && (
            <Sidebar failures={failures} board={board} members={members} titles={titles} remember={remember} tab={tab} go={go} links={links} list={list} count={count} active={active} converse={converse} />
          )}
          <main className="hv-work">
            <div className="hv-content">
              <div className="hv-between">
                <h1>{team ? (roster.data?.agents.find(a => a.id === filters.agent)?.name || '팀 전체') : tab === '홈' || tab === '채팅' ? project.name : tab}</h1>
                <span className="hv-meta">
                  {live ? '이벤트 수신 중' : '주기적 새로고침'}
                  {connectors.data &&
                    ' · 연동 오류 ' +
                    connectors.data.connectors.filter((c) => c.status === 'error').length +
                    '건'}
                  {processing !== undefined && ' · 이 프로젝트 실행·시작 대기·CMO 검수 ' + processing + '건'}
                  {count !== undefined && ' · 내 차례 ' + count + '건'}
                  {multiple && ' · 승인할 결과 ' + approvals.length + '개'}
                  {failures && <> · {failures}</>}
                </span>
                {!host.embedded && <button onClick={() => palette.current?.showModal()}>빠른 이동 ⌘K</button>}
              </div>
              {!host.embedded && projectTabs.includes(tab) &&
                <nav className="hv-actions" aria-label="프로젝트">{projectTabs.map(navButton)}</nav>}
              {tab === '홈' && (
                <>
                  <ProjectFolders project={project.id} />
                  <section className="hv-section">
                    <div className="hv-between">
                      <h2>내 차례 {count ?? ''}</h2>
                      <div className="hv-actions">
                        {list.some(x => !x.archived && x.type === 'strategy' && x.effective_version) &&
                          <button onClick={() => setForm('mix.plan')}>{names['mix.plan']}</button>}
                        {list.some(x => !x.archived && x.type === 'media_plan' && x.effective_version) &&
                          <button onClick={() => setForm('lift.design')}>{names['lift.design']}</button>}
                        <button onClick={() => setForm('lift.analyze')}>{names['lift.analyze']}</button>
                        <button onClick={() => setForm('brief.create')}>브리프 시작</button>
                        {list.some((x) => !x.archived && x.type === 'brief' && x.effective_version) && (
                          <>
                            <button onClick={() => setForm('strategy.build')}>{names['strategy.build']}</button>
                            <button onClick={() => setForm('research.run')}>리서치 시작</button>
                            <button onClick={() => start('tracking.build')}>추적 표 만들기</button>
                          </>
                        )}
                      </div>
                    </div>
                    <div className="hv-actions" aria-label="콘텐츠 제작">
                      {contentBooks.map(book => <button key={book} onClick={() => setForm(book)}>{names[book]}</button>)}
                    </div>
                    {form && (
                      <RunForm
                        key={form}
                        playbook={form}
                        project={project.id}
                        browser={project.settings.research_browser}
                        briefs={list}
                        link={link}
                        done={() => setForm('')}
                      />
                    )}
                    {inbox.data ? (
                      <Inbox items={inbox.data.items} project={project} open={open}
                        target={approvalTarget} onFocused={() => targetApproval(undefined)} />
                    ) : (
                      <Wait resource={inbox} />
                    )}
                  </section>
                  <section className="hv-section">
                    <div className="hv-between">
                      <h2>완료·안 읽음 {inbox.data ? unread.length : '…'}</h2>
                      {unread.length > 0 && (
                        <button
                          disabled={a.busy}
                          onClick={() =>
                            void a.act(async () => {
                              for (const x of unread)
                                await host.request(versionPath(x.artifact_id, x.version) + '/read', 'POST')
                            })
                          }
                        >
                          모두 읽음
                        </button>
                      )}
                    </div>
                    {!inbox.data ? null : !unread.length ? (
                      <p className="hv-empty">새로 읽을 산출물이 없습니다.</p>
                    ) : (
                      unread.map((x) => (
                        <button
                          key={x.artifact_id + ':' + x.version}
                          onClick={() => open(x.artifact_id, x.version)}
                        >
                          ● {x.title} · v{x.version}
                        </button>
                      ))
                    )}
                    {a.feedback}
                  </section>
                  <section className="hv-section">
                    <h2>프로젝트 진행</h2>
                    {list.some(x => x.type === 'media_plan') && <Trust project={project.id} />}
                    {!runs.data ? (
                      <Wait resource={runs} />
                    ) : runs.data.runs.length ? (
                      runs.data.runs.map((r) => (
                        <div className="hv-between hv-sheet" key={r.id}>
                          <span>{r.task_name || names[r.playbook_id] || '플레이북'}{showsCurrentStep(r) && r.step_title && ' · ' + r.step_title}</span>
                          <span>{roster.data?.agents.find(a => a.id === r.agent)?.name}</span>
                          <span className="hv-chip">{names[r.status]}</span>
                        </div>
                      ))
                    ) : (
                      <p className="hv-empty">브리프를 시작하면 진행 상황이 여기에 표시됩니다.</p>
                    )}
                  </section>
                </>
              )}
              {tab === '산출물' && !detail && <>
                <div className="hv-actions">
                  <button aria-pressed={hub} onClick={() => { showHub(!hub); showReview(false) }}>
                    {hub ? '산출물 목록' : '소재 허브'}
                  </button>
                  {hub && <button aria-pressed={review} onClick={() => showReview(!review)}>
                    {review ? '소재 목록' : '승인 대기 ' + (batches?.length ?? '…') + '개'}
                  </button>}
                  {!hub && <Imports key={project.currency} project={project} />}
                </div>
                {hub && review && (batches ? <Inbox items={batches} project={project} open={open} /> : <Wait resource={inbox} />)}
                {hub && !review && <AssetHub project={project.id} open={open} track={track} start={start} />}
              </>}
              {tab === '산출물' &&
                !detail && !hub &&
                (artifacts.data ? <ArtifactList list={list} open={open} /> : <Wait resource={artifacts} />)}
              {tab === '산출물' && detail && (
                <Viewer showApproval={showApproval}
                  project={project.id} home={() => go('홈')} track={track}
                  open={open}
                  wide
                  key={detail.id}
                  id={detail.id}
                  n={detail.n}
                  list={list}
                  converse={() => converse(detail)}
                  select={(n) => {
                    show(undefined)
                    setDetail({ ...detail, n })
                  }}
                  close={close}
                />
              )}
              {evidence.error && (detail || tab === '채팅') && <Wait resource={evidence} />}
              {host.embedded && members}
              {(team || tab === '채팅') &&
                <Chips filters={team ? filters : allTeam} apply={apply} project={project.id}
                  projects={projects} change={id => changeProject(id, team)} list={list} />}
              {team && (roster.data && inbox.data && artifacts.data && links.data ?
                <TeamFlow filters={filters} project={project} list={list} items={inbox.data.items}
                  links={links.data.threads} open={open} brief={() => start('brief.create')} /> :
                <Wait resource={!roster.data ? roster : !inbox.data ? inbox : !artifacts.data ? artifacts : links} />)}
              {tab === '채팅' &&
                (inbox.data && artifacts.data ? (
                  <Chat
                    key={chatVisit}
                    projects={projects}
                    project={project}
                    list={list}
                    start={chat}
                    links={links}
                    roster={roster}
                    onTitle={remember}
                    onActive={setActive}
                    brief={() => start('brief.create')}
                    items={inbox.data.items}
                    open={open}
                  />
                ) : (
                  <Wait resource={inbox.data ? artifacts : inbox} />
                ))}
              {(tab === '파이프라인' || keepPipeline) && (
                // 작업 칸에서 채팅으로 넘어갈 때 뒤에 열어 둔 편집 내용과 기준 판을 함께 보존한다.
                <Activity mode={tab === '파이프라인' ? 'visible' : 'hidden'}>
                  <Pipelines project={project} open={open} ask={(prompt, keep = false) => {
                    keepPanel(keep)
                    converse({ prompt })
                  }} form={(book) => start(book)} />
                </Activity>
              )}
              {tab === '작업 보드' &&
                (inbox.data ? (
                  <Board
                    key={failureVisit}
                    initialRun={failureVisit && failed.length ? failed[(failureVisit - 1) % failed.length].run_id : undefined}
                    ask={prompt => converse({ prompt })}
                    board={board}
                    project={project}
                    items={inbox.data.items}
                    open={open}
                    converse={(run) => converse({ run })}
                  />
                ) : (
                  <Wait resource={inbox} />
                ))}
              {tab === '설정' && <Settings key={settingsTab} initial={settingsTab} project={project} openCenter={() => {
                go('관리·연동')
                showCenter(true)
              }} />}
              {tab === '관리·연동' && (
                <Management center={center} project={project} models={() => {
                  go('설정')
                  openSettings('AI 계정')
                }} />
              )}
            </div>
          </main>
          {source && (
            <EvidencePanel
              key={source.id}
              source={source}
              close={() => {
                // 숨겼던 상세가 다시 보인 다음 그 안의 근거 버튼에 초점을 돌린다.
                flushSync(() => show(undefined))
                fromChip.current?.focus()
              }}
            />
          )}
          {detail && tab !== '산출물' && (
            <div hidden={!!source} className="hv-detail-host">
              <Viewer showApproval={showApproval}
                project={project.id} home={() => go('홈')} track={track}
                open={open}
                expand={() => { if (team) expandFrom(tab); setTab('산출물') }}
                key={detail.id}
                id={detail.id}
                n={detail.n}
                list={list}
                converse={() => converse(detail)}
                select={(n) => {
                  show(undefined)
                  setDetail({ ...detail, n })
                }}
                close={close}
              />
            </div>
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
    </Sources.Provider>
    </Service.Provider>
  )
}
