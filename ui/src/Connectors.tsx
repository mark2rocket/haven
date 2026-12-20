import { useContext, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import type { Enums } from './enums'
import { connectorStates, type Project } from './model'

type Level = Enums['access_level']
type Grant = { agent: string; connector_id: string; level: Level }
export interface Agent {
  id: string
  profile: string
  name: string
  description: string
  disabled: boolean
  guard_pending: boolean
  builtin: boolean
  installed: boolean
  model: string | null
  active_runs: number
  access: Omit<Grant, 'agent'>[]
}
// 기본 설명을 물려받은 복제본도 화면에서만 옛 역할 머리말을 뺀다.
export function roleText(agent: Agent, roster: Agent[]) {
  const { description } = agent
  return roster.some(a => a.builtin && a.description === description)
    ? description.replace(/^Haven [^.]+\. /, '')
    : description
}

export interface Connector {
  id: Enums['connector_provider']
  title: string
  planned: boolean
  status: Enums['connector_status']
  login_session: boolean
  readers: string[]
  last_error: string | null
  last_used_at: string | null
  account_label: string | null
  last_checked_at: string | null
}
type Pair = { agent: Agent; connector: Connector }
const levels: Level[] = ['none', 'read', 'write']

export function Permissions({ rows, reverse = false }: { rows: Pair[]; reverse?: boolean }) {
  const { host, labels } = useContext(Service),
    a = useAction()
  const access = useResource<{ grants: Grant[]; grantable: Level[] }>('/access')
  const [pending, set] = useState<Grant>()
  if (!access.data) return <Wait resource={access} />
  const { grants, grantable } = access.data
  const title = (level: Level) => (level === 'none' ? '없음' : labels[level])
  const choice = rows.find(
    ({ agent, connector }) => agent.id === pending?.agent && connector.id === pending.connector_id
  )
  return (
    <div className="hv-stack">
      <p>회수는 즉시, 부여는 새 세션부터 적용됩니다.</p>
      <div className="hv-scroll" tabIndex={0} aria-label="권한 표">
        <table>
          <thead>
            <tr>
              <th scope="col">{reverse ? '연동' : '에이전트'}</th>
              <th scope="col">없음</th>
              <th scope="col">
                읽기
                <br />
                페이지 열기와 내용 읽기
              </th>
              <th scope="col">쓰기 🔒</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ agent, connector }) => {
              const name = reverse ? connector.title : agent.name
              const current = grants.find((g) => g.agent === agent.id && g.connector_id === connector.id)
              return (
                <tr key={reverse ? connector.id : agent.id}>
                  <th scope="row">{name}</th>
                  {levels.map((level) => (
                    <td key={level}>
                      <button
                        aria-label={name + ' ' + title(level)}
                        aria-pressed={current?.level === level}
                        disabled={!current || a.busy || connector.planned || !grantable.includes(level)}
                        onClick={() =>
                          set(
                            current?.level === level
                              ? undefined
                              : { agent: agent.id, connector_id: connector.id, level }
                          )
                        }
                      >
                        {current?.level === level ? '✓ ' : ''}
                        {title(level)}
                      </button>
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {choice && pending && (
        <div className="hv-actions">
          <strong>
            {choice.connector.title} · {choice.agent.name} · {title(pending.level)}
          </strong>
          <button
            className="hv-primary"
            disabled={a.busy}
            onClick={() =>
              void a.act(async () => {
                await host.request('/access', 'PUT', pending)
                set(undefined)
              }, '권한을 변경했습니다.')
            }
          >
            권한 변경
          </button>
          <button disabled={a.busy} onClick={() => set(undefined)}>
            취소
          </button>
        </div>
      )}
      {a.feedback}
    </div>
  )
}
type Domains = { allow: string[]; block: string[]; default_block: string[] }
function DomainEditor({ path }: { path: string }) {
  const { host } = useContext(Service),
    a = useAction()
  const result = useResource<Domains>(path, false)
  if (!result.data) return <Wait resource={result} />
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        const fields = new FormData(e.currentTarget)
        const read = (name: string) => String(fields.get(name)).split(/\s+/).filter(Boolean)
        void a.act(
          () => host.request(path, 'PUT', { allow: read('allow'), block: read('block') }),
          '도메인을 저장했습니다.'
        )
      }}
    >
      <p>한 줄에 하나씩 입력하세요. 하위 도메인도 포함됩니다. 허용 목록이 있으면 그 안에서만 읽습니다.</p>
      <div className="hv-fields">
        <label>
          허용 도메인
          <textarea name="allow" defaultValue={result.data.allow.join('\n')} />
        </label>
        <label>
          추가 차단 도메인
          <textarea name="block" defaultValue={result.data.block.join('\n')} />
        </label>
      </div>
      <details>
        <summary>항상 차단되는 도메인</summary>
        {result.data.default_block.join(' · ')}
      </details>
      <button disabled={a.busy}>도메인 저장</button>
      {a.feedback}
    </form>
  )
}
function Connection({ connector: c, agents }: { connector: Connector; agents: Agent[] }) {
  const { host } = useContext(Service),
    a = useAction()
  const [tab, set] = useState(''),
    [hint, report] = useState('')
  const path = '/connectors/' + c.id
  function probe(action: string) {
    report('')
    void a.act(async () => {
      const result = await host.request<Connector & { hint: string }>(path + '/' + action, 'POST')
      report(result.hint || connectorStates[result.status])
    })
  }
  return (
    <section className="hv-sheet" aria-label={c.title}>
      <div className="hv-between">
        <h3>{c.title}</h3>
        <strong>
          {c.status === 'error' ? '⚠ ' : ''}
          {connectorStates[c.status]}
        </strong>
      </div>
      <p className="hv-meta">
        {c.login_session ? '로그인 세션 사용' : '로그인 세션 사용 안 함'} · 의존 에이전트 {c.readers.length}개
        {c.account_label && ' · ' + c.account_label} · 마지막 점검{' '}
        {c.last_checked_at ? new Date(c.last_checked_at).toLocaleString('ko-KR') : '없음'}· 마지막 사용{' '}
        {c.last_used_at ? new Date(c.last_used_at).toLocaleString('ko-KR') : '없음'}
      </p>
      {c.last_error && <p role="alert">{c.last_error}</p>}
      <div className="hv-actions">
        {c.status !== 'connected' && (
          <button disabled={a.busy} onClick={() => probe('connect')}>
            {c.status === 'error' ? '다시 연결' : '연결'}
          </button>
        )}
        <button disabled={a.busy} onClick={() => probe('test')}>
          연결 시험
        </button>
        {c.id !== 'builtin_chromium' && c.status !== 'disconnected' && (
          <button disabled={a.busy} onClick={() => probe('disconnect')}>
            연결 해제
          </button>
        )}
        {['권한', '도메인'].map((t) => (
          <button key={t} aria-expanded={tab === t} onClick={() => set(tab === t ? '' : t)}>
            {t}
          </button>
        ))}
      </div>
      {a.busy && <p role="status">연결 상태 확인 중…</p>}
      {hint && <p role="status">{hint}</p>}
      {a.feedback}
      {tab === '권한' && <Permissions rows={agents.map((agent) => ({ agent, connector: c }))} />}
      {tab === '도메인' && <DomainEditor path={path + '/domains'} />}
    </section>
  )
}
export function Connectors({
  connectors,
  agents,
  project
}: {
  connectors: Connector[]
  agents: Agent[]
  project: Project
}) {
  const { host } = useContext(Service),
    a = useAction()
  const active = connectors.filter((c) => !c.planned)
  const [browser, choose] = useState(project.settings.research_browser || 'auto')
  const errors = active.filter((c) => c.status === 'error' || c.status === 'needs_setup')
  return (
    <section className="hv-section">
      <h2>연동 센터 · 확인 필요 {errors.length}건</h2>
      {!connectors.length && <p className="hv-empty">등록된 연동이 없습니다.</p>}
      {[...errors, ...active.filter((c) => !errors.includes(c))].map((c) => (
        <Connection key={c.id} connector={c} agents={agents} />
      ))}
      <div className="hv-actions">
        {connectors
          .filter((c) => c.planned)
          .map((c) => (
            <span key={c.id} className="hv-chip">
              {c.title} 🔒 준비 중
            </span>
          ))}
      </div>
      <section className="hv-sheet">
        <label>
          이 프로젝트의 리서치 브라우저
          <select value={browser} onChange={(e) => choose(e.target.value)}>
            <option value="auto">자동 · 내장 브라우저</option>
            {active.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title}
                {c.login_session ? ' · 로그인 세션 사용' : ''}
              </option>
            ))}
          </select>
        </label>
        <p>
          로그인 세션으로 읽은 내용은 민감한 자료로 저장됩니다. 선택한 브라우저가 끊기면 내장 브라우저를
          사용합니다.
        </p>
        <button
          disabled={a.busy}
          onClick={() =>
            void a.act(async () => {
              const path = '/projects/' + project.id
              const latest = await host.request<Project>(path)
              await host.request(path, 'PATCH', {
                settings: { ...latest.settings, research_browser: browser }
              })
            }, '브라우저 선택을 저장했습니다.')
          }
        >
          브라우저 저장
        </button>
        {a.feedback}
      </section>
    </section>
  )
}
