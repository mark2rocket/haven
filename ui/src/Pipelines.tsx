// 파이프라인 화면: "Haven 기본" 여섯 카드와 "내 파이프라인", 보관한 것, 오른쪽 상세. 새 대화의 시작 버튼도 여기 있다.
import { useContext, useRef, useState } from 'react'
import { Dashboard } from './Dashboard'
import type { Project } from './model'
import { Service, useResource, Wait } from './state'
import { day, flow, type Book, type Pipeline, type PipelineList } from './pipeline'
import type { Written } from './pipelineWrite'
import { Detail, Drawer, Heading, owners } from './PipelineDetail'
import { CustomDetail, type Report } from './CustomPipeline'
import { Editor } from './PipelineEditor'
import { TaskArea, TaskList, type Selection } from './Tasks'
import { Notice } from './PipelineNotice'

export type { Pipeline } from './pipeline'
const works = (pipe: Pipeline) => pipe.playbooks.map((b) => b.title).join(' · ')
type Panel = { kind: 'view'; id: string; made?: Pipeline; initial?: Report } | { kind: 'new' }

export function PipelineStarters({ fill, disabled }: { fill: (text: string) => void; disabled: boolean }) {
  // 보관한 것은 목록 응답에 없다(include_archived 없이 읽는다).
  const list = useResource<PipelineList>('/pipelines')
  if (!list.data) return null
  const mine = list.data.pipelines.filter((p) => p.custom)
  const starter = (pipe: Pipeline) =>
    pipe.request ? (
      <button key={pipe.id} disabled={disabled} onClick={() => fill(pipe.request!)}>{pipe.name}</button>
    ) : (
      <span key={pipe.id} className="hv-meta">
        {pipe.name} · {pipe.view === 'performance' ? '파이프라인에서 열기' : pipe.definition_error ? '읽지 못함' : pipe.custom && pipe.playbooks.every(b => b.available === false) ? '쓸 수 있는 작업 없음' : pipe.custom ? '첫 작업은 화면에서 시작' : '아직 없음'}
      </span>
    )
  return (
    <>
      <div className="hv-actions" role="group" aria-label="파이프라인">
        <span className="hv-meta">파이프라인으로 시작</span>
        {list.data.pipelines.filter((p) => !p.custom).map(starter)}
      </div>
      {mine.length > 0 && (
        <div className="hv-actions" role="group" aria-label="내 파이프라인">
          <span className="hv-meta">내 파이프라인</span>
          {mine.map(starter)}
        </div>
      )}
    </>
  )
}

export function Pipelines({ project: info, open, ask, form }: {
  project: Project
  open: (id: string, n: number) => void
  ask: (prompt: string, keepPanel?: boolean) => void
  form: (playbook: string) => void
}) {
  const project = info.id
  const [dashboard, showDashboard] = useState(false)
  const dashboardButton = useRef<HTMLButtonElement>(null)
  const { agents = [] } = useContext(Service)
  const list = useResource<PipelineList>('/pipelines?project=' + encodeURIComponent(project) + '&include_archived=true')
  const settings = useResource<{ team_mode: string }>('/settings')
  const catalog = useResource<{ playbooks: Book[] }>('/playbooks', false)
  const [selected, select] = useState<Selection>()
  const [panel, setPanel] = useState<Panel>()
  const [copying, setCopying] = useState('')
  const [notice, setNotice] = useState<Report>()
  const trigger = useRef<HTMLElement | null>(null)
  // 쓰기 뒤 목록 다시 읽기가 실패해도 열린 편집·알림을 지우지 않는다. 그 전에 읽은 목록을 그렇다고 밝히고 보인다.
  const last = useRef<PipelineList>(undefined)
  if (list.data) last.current = list.data
  const data = list.data ?? (list.error ? last.current : undefined)
  if (dashboard) return <Dashboard project={info} key={info.currency} ask={ask} close={closeDashboard} />
  function closeDashboard() {
    showDashboard(false)
    requestAnimationFrame(() => dashboardButton.current?.focus())
  }
  if (!data) return <Wait resource={list} />
  // 설정을 읽는 중에는 담당을 비워 두고, 읽지 못했으면 확인 불가로 보인다.
  const mode = settings.data?.team_mode ?? (settings.error ? undefined : '')
  const owner = (agent: string) => mode === undefined ? '담당 확인 불가' : mode === '' ? ''
    : agents.find((a) => a.id === (mode === 'solo' ? 'cmo' : agent))?.name ?? ''
  const all = data.pipelines
  const archived = all.filter((p) => p.custom && p.archived)
  const limits = data.limits
  const can = data.can_create === true && !!limits
  const why = data.can_create === false ? '파이프라인 설정을 저장할 수 없어(읽기 전용) 새로 만들 수 없습니다.'
    : '만들 수 있는지 확인하지 못했습니다.'
  const choose = (next: Panel) => (e: React.MouseEvent<HTMLElement>) => {
    select(undefined)
    trigger.current = e.currentTarget
    setCopying('')
    setNotice(undefined)
    setPanel(next)
  }
  const close = () => {
    setPanel(undefined)
    setCopying('')
    trigger.current?.focus()
  }
  // 만든 뒤에는 다시 읽은 값으로 그 파이프라인 상세를 연다. 다시 읽지 못했으면 단정하지 않고 알림만 남긴다.
  const made = (result: Written) => {
    setCopying('')
    if (result.kind === 'saved') setPanel({ kind: 'view', id: result.pipe.id, made: result.pipe, initial: { result, action: 'create' } })
    else {
      setPanel(undefined)
      setNotice({ result, action: 'create' })
    }
  }
  const current = panel?.kind === 'view' ? all.find((p) => p.id === panel.id) ?? panel.made : undefined
  const custom = (pipe: Pipeline) =>
    pipe.definition_error ? (
      <div key={pipe.id} className="hv-sheet hv-off" aria-disabled="true">
        <strong>{pipe.name}</strong>
        <span role="alert">{pipe.definition_error}</span>
        <span className="hv-meta">고칠 수 없음 · 위임할 수 없음</span>
      </div>
    ) : (
      <button key={pipe.id} className="hv-sheet" aria-expanded={pipe.id === current?.id} onClick={choose({ kind: 'view', id: pipe.id })}>
        <strong>{pipe.name}</strong>
        <span>{flow(pipe.playbooks)}</span>
        <span className="hv-meta">
          작업 {pipe.playbooks.length}개 · {pipe.current ? '내 지침 ' + pipe.current.revision + '판'
            : pipe.instruction_error ? '내 지침 읽지 못함' : '내 지침 없음'}
          {pipe.recent[0] && ' · 최근 ' + day(pipe.recent[0].created_at)}
        </span>
      </button>
    )
  const panels = (
    <>
      {panel?.kind === 'new' && (
        <Drawer label="새 파이프라인" close={close}>
          <Heading text="새 파이프라인" close={close} />
          {catalog.data && limits ? (
            <Editor draft={{ kind: 'pick' }} catalog={catalog.data.playbooks} limits={limits} project={project} owner={owner}
              done={made} cancel={close} />
          ) : <Wait resource={catalog} />}
        </Drawer>
      )}
      {current && (current.custom ? (
        <CustomDetail made={made} key={current.id} pipe={current} catalog={catalog.data?.playbooks} limits={limits} project={project}
          agents={agents} owner={owner} open={open} ask={ask} form={form} close={close}
          initial={panel?.kind === 'view' ? panel.initial : undefined} />
      ) : (
        <Detail key={current.id} copying={copying === current.id} pipe={current} agents={agents} mode={mode} open={open} ask={ask} form={form} close={close}
          copy={start => current.playbooks.length > 0 && (
            <>
              <h3>내 파이프라인으로</h3>
              {!can ? <p className="hv-meta">{why}</p> : copying === current.id ? (
                <Editor draft={{ kind: 'copy', source: current }} catalog={catalog.data?.playbooks ?? []} limits={limits!}
                  project={project} owner={owner} done={made} cancel={() => setCopying('')} />
              ) : (
                <>
                  <button {...start} onClick={() => setCopying(current.id)}>복사해서 내 것 만들기</button>
                  <p className="hv-meta">기본 파이프라인은 고칠 수 없습니다. 복사한 뒤 이름·작업·순서를 고칩니다.</p>
                </>
              )}
            </>
          )} />
      ))}
    </>
  )
  return (
    <TaskArea ask={prompt => {
      select(undefined)
      ask(prompt, !!panel)
    }} selected={selected} select={select} panels={panels}>
      <div className="hv-stack">
        {!list.data && (
          <p role="alert">
            목록을 다시 읽지 못했습니다. 보이는 내용은 그 전에 읽은 것입니다. <button onClick={list.retry}>다시 시도</button>
          </p>
        )}
        {notice && <Notice result={notice.result} action={notice.action} />}
        <h3>Haven 기본</h3>
        <div className="hv-pipelines" aria-label="Haven 기본">
          {all.filter((p) => !p.custom).map((pipe) => {
            if (pipe.view === 'performance') return (
              <button key={pipe.id} className="hv-sheet" ref={dashboardButton} onClick={() => {
                setPanel(undefined)
                select(undefined)
                showDashboard(true)
              }}>
                <strong>{pipe.name}</strong>
                <span>{pipe.description}</span>
                <span className="hv-meta">화면 열기</span>
              </button>
            )
            const disabled = pipe.status === '없음' || !pipe.playbooks.length
            const latest = pipe.recent[0]
            const body = (
              <>
                <strong>{pipe.name}</strong>
                {disabled ? (
                  <span>아직 없음</span>
                ) : (
                  <span>
                    {works(pipe)}
                    {pipe.status === '일부' && '만 있음'}
                  </span>
                )}
                {!disabled && (
                  <span className="hv-meta">
                    {[mode === '' ? '' : owners(pipe, agents, mode),
                      latest ? '최근 ' + day(latest.created_at) : '최근 결과 없음'].filter(Boolean).join(' · ')}
                  </span>
                )}
              </>
            )
            return disabled ? (
              <div key={pipe.id} className="hv-sheet hv-off" aria-disabled="true">
                {body}
                <span className="hv-meta">누를 수 없음</span>
              </div>
            ) : (
              <button key={pipe.id} className="hv-sheet" aria-expanded={pipe.id === current?.id} onClick={choose({ kind: 'view', id: pipe.id })}>
                {body}
              </button>
            )
          })}
        </div>
        <h3>내 파이프라인</h3>
        <div className="hv-pipelines" aria-label="내 파이프라인">
          {all.filter((p) => p.custom && !p.archived).map(custom)}
          {can ? (
            <button className="hv-sheet" aria-expanded={panel?.kind === 'new'} onClick={choose({ kind: 'new' })}>
              <strong>+ 새 파이프라인</strong>
              <span>작업을 골라 만들기</span>
            </button>
          ) : (
            <div className="hv-sheet hv-off" aria-disabled="true">
              <strong>+ 새 파이프라인</strong>
              <span>{why}</span>
            </div>
          )}
        </div>
        {archived.length > 0 && (
          <details>
            <summary>보관한 파이프라인 {archived.length}개</summary>
            <p className="hv-meta">보관한 파이프라인은 위임할 수 없습니다. 눌러서 되살릴 수 있습니다.</p>
            <div className="hv-pipelines" aria-label="보관한 파이프라인">{archived.map(custom)}</div>
          </details>
        )}
        <TaskList owner={owner} />
      </div>
    </TaskArea>
  )
}
