import { useContext, useState } from 'react'
import { Connectors, Permissions, roleText, type Agent, type Connector } from './Connectors'
import type { Project } from './model'
import { Service, useAction, useResource, Wait } from './state'
import { ResponseSettings } from './Settings'

const skills = [
  ['경쟁사 조사', '비교할 제품과 시장을 정하고 경쟁사 주장을 원문과 대조합니다.'],
  ['오디언스 조사', '고객의 문제와 구매 동기를 조사하고 해석을 구분합니다.'],
  ['포지셔닝', '제품의 차별점을 정리합니다.'],
  ['메시지 매트릭스', '고객군별 메시지와 근거를 정리합니다.'],
  ['미디어믹스', '채널별 예산을 나눕니다.'],
  ['홀드아웃 설계', '대조군과 실험 기간을 정합니다.'],
  ['증분 결과 해석', '실험 결과와 불확실성을 설명합니다.'],
  ['콘텐츠 기획', '콘텐츠의 목적과 구성을 정리합니다.'],
  ['카피·원고', '채널에 맞는 문안을 작성합니다.'],
  ['소재 브리프', '소재 제작에 필요한 조건을 정리합니다.'],
  ['네이밍·UTM', '네이밍 규칙에 따라 추적 표를 만듭니다.']
]

function Agents({
  agents,
  connectors,
  project,
  models
}: {
  agents: Agent[]
  connectors: Connector[]
  project: Project
  models: () => void
}) {
  const { host } = useContext(Service),
    a = useAction()
  const [source, edit] = useState<Agent | null>(),
    [checking, check] = useState('')
  const [detail, setDetail] = useState('')
  const sourceText = source ? roleText(source, agents) : undefined
  function submit(path: string, name: string, body?: object) {
    void a.act(async () => {
      if (!path.endsWith('/disable')) check(name)
      try {
        await host.request(path, 'POST', body)
        edit(undefined)
      } finally {
        check('')
      }
    }, name + ' 설정을 반영했습니다.')
  }
  return (
    <section className="hv-section">
      <div className="hv-between">
        <h2>에이전트 {agents.length}개</h2>
        <button className="hv-primary" disabled={a.busy} onClick={() => edit(null)}>
          에이전트 추가
        </button>
      </div>
      {checking && <p role="status">{checking} · 차단 훅 확인 중… 최대 300초 걸릴 수 있습니다.</p>}
      {a.feedback}
      {source !== undefined && (
        <form
          className="hv-sheet"
          key={source?.id || ''}
          onSubmit={(e) => {
            e.preventDefault()
            const form = new FormData(e.currentTarget)
            const id = String(form.get('id')).trim(),
              name = String(form.get('name')).trim(),
              description = String(form.get('description')).trim()
            submit(source ? '/agents/' + source.id + '/clone' : '/agents', name, {
              id,
              name,
              ...(description ? { description: source && description === sourceText ? source.description : description } : {})
            })
          }}
        >
          <h3>{source ? source.name + ' 복제' : '새 에이전트'}</h3>
          <p>
            {source ? '모델과 설명을 복사합니다. ' : ''}처음에는 연동 권한이 없습니다. 차단 훅 확인에 최대
            300초 걸립니다.
          </p>
          <div className="hv-fields">
            <label>
              에이전트 이름
              <input name="name" autoFocus required pattern=".*\S.*" />
            </label>
            <label>
              아이디
              <input name="id" pattern="[a-z][a-z0-9\-]{1,30}" required aria-describedby="hv-id-help" />
            </label>
          </div>
          <p className="hv-meta" id="hv-id-help">
            영문 소문자로 시작하는 소문자·숫자·하이픈 2~31자를 입력하세요.
          </p>
          <label>
            설명
            <textarea name="description" defaultValue={sourceText} />
          </label>
          <div className="hv-actions">
            <button disabled={a.busy}>{source ? '복제하기' : '추가하기'}</button>
            <button type="button" disabled={a.busy} onClick={() => edit(undefined)}>
              취소
            </button>
          </div>
        </form>
      )}
      {!agents.length && <p className="hv-empty">에이전트를 추가해 주세요.</p>}
      {agents.map((agent) => {
        const { id, name, disabled, guard_pending, active_runs, installed } = agent
        const blocked = !disabled && active_runs > 0
        const accessible = connectors.filter((c) =>
          agent.access.some((g) => g.connector_id === c.id && g.level !== 'none')
        )
        return (
          <section key={id} className="hv-sheet" aria-label={name}>
            <div className="hv-between">
              <h3>
                {name} {agent.builtin && <span className="hv-chip">기본</span>}
              </h3>
              <strong>
                {!installed ? '설치 필요' : guard_pending ? '확인 대기 · 꺼짐' : disabled ? '꺼짐' : '켜짐'}
              </strong>
            </div>
            <p>{roleText(agent, agents)}</p>
            <p className="hv-meta">
              모델 {agent.model || '정보 없음'}{' '}
              <button aria-label={name + ' 모델 바꾸기'} onClick={models}>
                바꾸기
              </button>{' '}
              · 진행 중 {active_runs}건 · 읽기 {accessible.map((c) => c.title).join(', ') || '없음'}
            </p>
            {guard_pending && !checking && <p>차단 훅을 확인하지 못했습니다. 잠시 후 다시 켜세요.</p>}
            {blocked && <p>맡은 실행을 끝내거나 취소한 뒤 끌 수 있습니다.</p>}
            <div className="hv-actions">
              <button aria-expanded={detail === id} onClick={() => setDetail(detail === id ? '' : id)}>
                상세 설정
              </button>
              <button disabled={a.busy} onClick={() => edit(agent)}>
                복제
              </button>
              <button
                disabled={a.busy || blocked}
                onClick={() => submit('/agents/' + id + (disabled ? '/enable' : '/disable'), name)}
              >
                {guard_pending ? '다시 켜기' : disabled ? '켜기' : '끄기'}
              </button>
            </div>
            {detail === id && (
              <>
                <h3>연동 권한</h3>
                <Permissions reverse rows={connectors.map((connector) => ({ agent, connector }))} />
                <p>
                  리서치 도구는 허용한 브라우저로 페이지만 읽습니다. 터미널, 코드 실행, 일반 파일 도구는
                  사용할 수 없습니다.
                </p>
                <ResponseSettings project={project} agent={id} />
              </>
            )}
          </section>
        )
      })}
    </section>
  )
}
export function Management({ project, ask, center, models }: { project: Project; center: boolean; ask: (prompt: string) => void; models: () => void }) {
  const [tab, set] = useState(center ? '연동' : '에이전트')
  const agents = useResource<{ agents: Agent[] }>('/agents')
  const list = useResource<{ connectors: Connector[] }>('/connectors')
  return (
    <>
      <nav className="hv-actions" aria-label="관리 항목">
        {['에이전트', '연동', '스킬'].map((t) => (
          <button key={t} aria-current={tab === t ? 'page' : undefined} onClick={() => set(t)}>
            {t}
          </button>
        ))}
      </nav>
      {tab === '스킬' ? (
        <section className="hv-section">
          <h2>기본 스킬</h2>
          {skills.map(([title, description]) => {
            const supported = ['경쟁사 조사', '오디언스 조사', '네이밍·UTM'].includes(title)
            return (
              <details key={title}>
                <summary>
                  {title}
                  {!supported && ' · 홈에서 시작'}
                </summary>
                <div className="hv-between">
                  <p>{description}</p>
                  {supported && (
                    <button onClick={() => ask(title + ' 작업을 부탁합니다. ')}>CMO 에이전트에게 위임하기</button>
                  )}
                </div>
              </details>
            )
          })}
        </section>
      ) : !agents.data || !list.data ? (
        <Wait resource={!agents.data ? agents : list} />
      ) : tab === '연동' ? (
        <Connectors agents={agents.data.agents} connectors={list.data.connectors} project={project} />
      ) : (
        <Agents agents={agents.data.agents} connectors={list.data.connectors} project={project} models={models} />
      )}
    </>
  )
}
