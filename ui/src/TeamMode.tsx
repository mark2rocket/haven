import agentNames from '../../desktop/src/agent-names.json'
import { useContext, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import type { Agent, Connector } from './Connectors'
import type { Project } from './model'

type Mode = 'team' | 'solo'
interface Props {
  openCenter?: () => void
  project?: Project
  finish?: (mode: Mode) => void
}

export function TeamMode({ project, finish, openCenter }: Props) {
  const { host } = useContext(Service)
  const settings = useResource<{ team_mode: Mode }>('/settings')
  const [draft, select] = useState<Mode>()
  const save = useAction()
  const permission = useAction()
  const busy = save.busy || permission.busy
  if (!settings.data) return <Wait resource={settings} />
  const mode = draft ?? settings.data.team_mode
  if (mode !== 'team' && mode !== 'solo') {
    return <Wait resource={{ error: '운용 방식을 확인할 수 없습니다.', retry: settings.retry }} />
  }
  return (
    <section className="hv-sheet" aria-label="운용 방식">
      {finish ? <>
        <h1>일을 어떻게 위임할까요?</h1>
        <p className="hv-meta">나중에 설정에서 언제든 바꿀 수 있습니다. 진행 중인 일은 바뀌지 않습니다.</p>
      </> : <h2>운용 방식</h2>}
      <fieldset disabled={busy}>
        <legend hidden={!!finish}>모든 프로젝트에서 새 일을 누가 맡을까요?</legend>
        <label className="hv-check">
          <input type="radio" name="mode" checked={mode === 'team'} onChange={() => select('team')} />
          {finish ? <span>
            <strong>팀 · 에이전트 4개</strong> <b>기본</b>
            <small>CMO 에이전트가 일을 나누고 리서치·퍼포먼스·콘텐츠 에이전트가 각자 맡은 일을 합니다.</small>
            <span className="hv-roles">{Object.values(agentNames).map(role => <span key={role}>{role}</span>)}</span>
          </span> : <span><strong>팀</strong> · CMO·리서치·퍼포먼스·콘텐츠 에이전트가 역할에 따라 나눠 맡습니다.</span>}
        </label>
        <label className="hv-check">
          <input type="radio" name="mode" checked={mode === 'solo'} onChange={() => select('solo')} />
          {finish ? <span>
            <strong>1인 · CMO 에이전트</strong>
            <small>CMO 에이전트가 처음부터 끝까지 맡습니다.</small>
          </span> : <span><strong>1인</strong> · CMO 에이전트 혼자 브리프부터 콘텐츠 제작까지 맡습니다.</span>}
        </label>
      </fieldset>
      {!finish && <p>두 방식의 품질 검사는 같습니다. 설정에서 언제든 바꿀 수 있고, 진행 중인 일은 처음 맡은 담당자가 끝냅니다.</p>}
      {mode === 'solo' && <>
        <WebRead browser={project?.settings.research_browser} action={permission} />
        <p>권한 없이도 1인 모드를 저장할 수 있습니다.</p>
      </>}
      {(!finish || mode === 'solo') && <p className="hv-meta">팀으로 바꿔도 권한은 유지됩니다. {host.embedded ? '관리·연동' : '에이전트 → 관리'} → 연동 → 권한에서 확인하거나 거둘 수 있습니다.</p>}
      <div className="hv-actions">
        <button className="hv-primary" disabled={busy} onClick={() => void save.act(async () => {
          await host.request('/settings', 'PUT', { team_mode: mode })
          finish?.(mode)
        }, (mode === 'team' ? '팀' : '1인') + ' 모드로 저장했습니다.')}>
          {save.busy ? '저장 중…' : finish ? '계속' : '운용 방식 저장'}
        </button>
        {openCenter && <button disabled={busy} onClick={openCenter}>연동 센터 열기</button>}
      </div>
      {save.feedback}
      {finish && <p className="hv-notice">어느 쪽이든 승인 규칙은 같습니다. 웹 읽기는 별도로 허용해야 합니다.</p>}
    </section>
  )
}

// 부록 K와 같이 자동 또는 연결이 끊긴 브라우저는 내장 브라우저만 쓴다.
export function WebRead({ browser, action }: { browser?: string; action: ReturnType<typeof useAction> }) {
  const { host } = useContext(Service)
  const roster = useResource<{ agents: Agent[] }>('/agents')
  const list = useResource<{ connectors: Connector[] }>('/connectors')
  if (!roster.data || !list.data) return <Wait resource={!roster.data ? roster : list} />
  const agent = roster.data.agents.find(a => a.id === 'cmo')
  const selected = list.data.connectors.find(c => c.id === browser && c.status === 'connected')
  const target = selected || list.data.connectors.find(c => c.id === 'builtin_chromium')
  const grant = agent?.access.find(g => g.connector_id === target?.id)
  if (!target || !grant) return <Wait resource={{
    error: 'CMO 에이전트의 웹 읽기 권한을 확인할 수 없습니다.',
    retry: () => { roster.retry(); list.retry() }
  }} />
  const allowed = grant.level === 'read'
  return (
    <div className="hv-stack">
      <h3>CMO 에이전트 · {target.title} · {allowed ? '읽기 허용됨' : '읽기 권한 없음'}</h3>
      {target.login_session && <p>로그인 세션을 사용합니다. 로그인한 페이지의 내용도 읽고 민감한 자료로 저장합니다.</p>}
      {!allowed && <>
        <p>1인 모드에서 리서치를 하려면 CMO 에이전트에게 웹 읽기 권한이 필요합니다. 허용하지 않아도 다른 일은 위임할 수 있습니다.</p>
        <p className="hv-meta">허용하면 새 세션부터 모든 프로젝트에서 이 브라우저로 페이지를 열고 내용을 읽을 수 있습니다.</p>
        <div>
          <button type="button" disabled={action.busy} onClick={() => void action.act(
            () => host.request('/access', 'PUT', { agent: 'cmo', connector_id: target.id, level: 'read' }),
            target.title + ' 읽기를 허용했습니다.'
          )}>
            {action.busy ? '허용 중…' : '웹 읽기 허용'}
          </button>
        </div>
      </>}
      {action.feedback}
    </div>
  )
}
