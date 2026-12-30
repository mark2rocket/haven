import { useContext, useEffect, useRef, useState } from 'react'
import { roleText, type Agent } from './Connectors'
import presets from '../../desktop/src/key-presets.json'
import { Service, useResource, Wait } from './state'

type Assignments = Record<string, string>
// 부록 F의 GET /team-models. 화면은 이 값을 그대로 그리고 스스로 등급이나 묶음을 정하지 않는다.
export interface TeamModelsView {
  method: 'subscription' | 'key' | 'none'
  provider: string | null
  default_model: string | null
  editable: boolean
  reason: string | null
  models: string[]
  assignments: Assignments
  bundles: Record<string, { assignments: Assignments | null; reason: string | null }>
  selected: string | null
  has_overrides: boolean
}
const bundles = [
  ['quality', '품질 우선', '모든 에이전트가 상위 모델을 씁니다.'],
  ['balanced', '균형', '판단이 많은 CMO·리서치 에이전트는 상위 모델, 반복 작업이 많은 퍼포먼스·콘텐츠 에이전트는 가벼운 모델을 씁니다.'],
  ['economy', '절약', '모든 에이전트가 가벼운 모델을 씁니다. 전략·조사 품질이 낮아질 수 있습니다.']
] as const
const same = (a: Assignments, b: Assignments) =>
  Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([k, v]) => b[k] === v)

function connection(view: TeamModelsView) {
  if (view.method === 'key') {
    const name = presets.find((p) => p.id === view.provider && p.id !== 'custom')?.name
    return name ? name + ' API 키' : '직접 입력한 주소의 API 키'
  }
  return '구독 로그인'
}

// 플러그인의 시험 호출 실패 문장은 데스크탑 진단이 그대로 읽는 계약이라 바꾸지 않고, 이 화면에서만 풀어 쓴다.
const refused = /^모델 연결을 확인하지 못했다(: HTTP \d+)?\. 주소·모델 이름·키를 확인한다$/
const reason = (error: string) =>
  refused.test(error) ? '시험 호출에서 모델 연결을 확인하지 못했습니다. 연결한 계정에서 그 모델을 쓸 수 있는지 확인하세요.' : error

type Result = { saved: Assignments } | { error: string; now?: Assignments; unchanged: boolean }

export function TeamModels() {
  const { host } = useContext(Service)
  const view = useResource<TeamModelsView>('/team-models')
  const roster = useResource<{ agents: Agent[] }>('/agents')
  const [draft, setDraft] = useState<Assignments>()
  const [confirming, confirm] = useState<Assignments>()
  const [saving, setSaving] = useState(false)
  const [result, setResult] = useState<Result>()
  const [reread, setReread] = useState<TeamModelsView>()
  const [editing, edit] = useState(false)
  const confirmRef = useRef<HTMLHeadingElement>(null),
    resultRef = useRef<HTMLDivElement>(null)
  useEffect(() => confirmRef.current?.focus(), [confirming])
  useEffect(() => resultRef.current?.focus(), [result])
  // 저장 직후에는 다시 읽은 값이 화면의 원본이다. 이후의 실시간 갱신이 오면 그것을 쓴다.
  const data = reread || view.data
  useEffect(() => setReread(undefined), [view.data])
  if (!data || !roster.data) return <Wait resource={!data ? view : roster} />
  const agents = roster.data.agents
  const name = (id: string) => agents.find((a) => a.id === id)?.name || id
  const current = data.assignments
  const members = Object.keys(current)
  const shown = draft || current
  const changed = !same(shown, current)
  const editable = data.editable && !saving
  const available = bundles.filter(([key]) => data.bundles[key]?.assignments)
  const matching = bundles.find(([key]) => {
    const values = data.bundles[key]?.assignments
    return values && same(values, shown)
  })
  // Haven 추천은 균형 묶음이다. 자동으로 적용하지 않고 사용자가 눌러 확인해야 바뀐다.
  const recommended = data.bundles.balanced?.assignments

  function choose(values: Assignments) {
    setResult(undefined)
    setDraft(values)
    if (!same(values, current)) confirm(values)
  }
  async function save(values: Assignments) {
    const before = current
    setSaving(true)
    setResult(undefined)
    let error = ''
    try {
      await host.request('/team-models', 'PUT', { assignments: values })
    } catch (e) {
      error = (e as Error).message
    }
    // 성공이든 실패든 화면은 다시 읽은 실제 값만 보인다.
    let fresh: TeamModelsView | undefined
    try {
      fresh = await host.request<TeamModelsView>('/team-models')
    } catch (e) {
      error ||= (e as Error).message
    }
    setSaving(false)
    confirm(undefined)
    if (fresh) setReread(fresh)
    if (!error && fresh) {
      setDraft(undefined)
      setResult({ saved: fresh.assignments })
    } else
      setResult({ error, now: fresh?.assignments, unchanged: !!fresh && same(fresh.assignments, before) })
  }
  // 바뀌는 팀원 가운데 진행 중인 작업이 있는 팀원만 알린다.
  const running = agents.filter((a) => confirming && confirming[a.id] !== current[a.id] && a.active_runs > 0)
  const runningNames = running.map((a, i) =>
    a.builtin && running[i + 1]?.builtin ? a.name.replace(/ 에이전트$/, '') : a.name
  ).join('·')
  // 1인 모드는 CMO만 있어 네 역할을 말하는 균형 설명이 맞지 않는다.
  const describe = (key: string, text: string) =>
    key === 'balanced' && members.length === 1 ? '판단을 맡는 CMO 에이전트가 상위 모델을 씁니다.' : text
  return (
    <section className="hv-section hv-models" aria-labelledby="hv-models-title">
      <div className="hv-between">
        <h2 id="hv-models-title">에이전트별 모델</h2>
        {/* 읽기 전용 설치는 연결을 읽지 않는다(method none). 연결되지 않았다고 단정하지 않는다. */}
        {data.method !== 'none' && <span className="hv-chip">연결: {connection(data)}</span>}
      </div>
      <p className="hv-meta">
        연결한 계정에서 쓸 수 있는 모델만 보입니다. 바꾼 모델은 새 대화와 새 작업부터 적용됩니다. 이어 쓰는 대화와
        진행 중인 작업은 이전 모델을 유지합니다.
        {/* 메뉴의 "AI 계정"은 Haven이 관리하는 설치에만 있다. 바꿀 수 없는 설치에는 안내하지 않는다. */}
        {!host.embedded && data.editable && ' 계정과 기본 모델은 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 바꿉니다.'}
      </p>
      {!data.editable && (
        <p className="hv-sheet" role="note">
          <strong>읽기 전용</strong> {data.reason}
        </p>
      )}
      <div className="hv-bundles">
        <div className="hv-sheet" aria-labelledby="hv-models-now">
          <h3 id="hv-models-now">지금 에이전트별 모델</h3>
          <ul className="hv-meta">
            {members.map((id) => (
              <li key={id}>
                {name(id)} · {current[id]}
              </li>
            ))}
          </ul>
        </div>
        {(data.editable || recommended) && (
          <div className="hv-sheet" aria-labelledby="hv-models-recommend" data-on={recommended && same(recommended, current) ? '' : undefined}>
            <h3 id="hv-models-recommend">
              Haven 추천 {recommended && <span className="hv-chip">균형</span>}
            </h3>
            {recommended ? (
              <>
                <p>{describe('balanced', bundles[1][2])}</p>
                <ul className="hv-meta">
                  {Object.entries(recommended).map(([id, model]) => (
                    <li key={id}>
                      {name(id)} · {model}
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p className="hv-meta">{data.bundles.balanced?.reason}</p>
            )}
            <div className="hv-actions">
              {recommended &&
                (same(recommended, current) ? (
                  <strong>추천 배정과 같음</strong>
                ) : (
                  <button className="hv-primary" disabled={!editable} onClick={() => choose(recommended)}>
                    추천대로 바꾸기
                  </button>
                ))}
              {data.editable && (
                <button
                  aria-expanded={editing}
                  aria-controls="hv-models-edit"
                  disabled={saving}
                  onClick={() => {
                    if (editing) {
                      setDraft(undefined)
                      confirm(undefined)
                    }
                    edit(!editing)
                  }}
                >
                  수정
                </button>
              )}
            </div>
          </div>
        )}
      </div>
      {editing && (
        <div id="hv-models-edit" className="hv-section">
          {available.length > 0 && (
            <div className="hv-bundles" role="group" aria-label="모델 묶음">
              {bundles.map(([key, title, description]) => {
                const row = data.bundles[key]
                const values = row?.assignments
                const now = !draft && data.selected === key
                return (
                  <section key={key} className="hv-sheet" aria-label={title} data-on={values && same(values, shown) ? '' : undefined}>
                    <h3>
                      {title} {key === 'balanced' && <span className="hv-chip">추천</span>}
                    </h3>
                    <p>{describe(key, description)}</p>
                    {values ? (
                      <ul className="hv-meta">
                        {Object.entries(values).map(([id, model]) => (
                          <li key={id}>
                            {name(id)} · {model}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="hv-meta">{row?.reason}</p>
                    )}
                    {now && <strong>지금 배정과 같음</strong>}
                    <div>
                      <button disabled={!values || !editable || same(values, shown)} onClick={() => values && choose(values)}>
                        {title} 적용
                      </button>
                    </div>
                  </section>
                )
              })}
        </div>
      )}
      <div className="hv-sheet">
        <div className="hv-between">
          <h3>에이전트별로 고르기</h3>
          {available.length > 0 && <span className="hv-meta">{matching ? matching[1] + ' 묶음과 같음' : '직접 고름'}</span>}
        </div>
        {members.map((id) => {
          const agent = agents.find((a) => a.id === id)
          const options = data.models.includes(shown[id]) ? data.models : [shown[id], ...data.models]
          return (
            <div key={id} className="hv-between hv-model-row">
              <div>
                <strong>{name(id)}</strong>
                <p className="hv-meta">{agent && roleText(agent, agents)}</p>
              </div>
              <select
                  aria-label={name(id) + ' 모델'}
                  value={shown[id]}
                  disabled={!editable || !data.models.length}
                  onChange={(e) => {
                    setResult(undefined)
                    confirm(undefined)
                    setDraft({ ...shown, [id]: e.target.value })
                  }}
                >
                  {options.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
            </div>
          )
        })}
        {changed && !confirming && (
          <div className="hv-actions">
            <button className="hv-primary" disabled={!editable} onClick={() => confirm(shown)}>
              바뀌는 내용 확인
            </button>
            <button disabled={saving} onClick={() => setDraft(undefined)}>
              되돌리기
            </button>
          </div>
        )}
      </div>
      </div>
      )}
      {confirming && (
        <div className="hv-sheet" role="region" aria-labelledby="hv-models-confirm">
          <h3 id="hv-models-confirm" tabIndex={-1} ref={confirmRef}>
            이렇게 바꿀까요?
          </h3>
          <ul>
            {members
              .filter((id) => confirming[id] !== current[id])
              .map((id) => (
                <li key={id}>
                  {name(id)}: {current[id]} → {confirming[id]}
                </li>
              ))}
          </ul>
          <p className="hv-meta">
            저장하기 전에 바꿀 모델마다 시험 호출을 합니다. 하나라도 실패하면 아무것도 바꾸지 않습니다. 새 대화와 새
            작업부터 적용됩니다.
          </p>
          {data.bundles.economy?.assignments && same(confirming, data.bundles.economy.assignments) && (
            <p>전략·조사 품질이 낮아질 수 있습니다.</p>
          )}
          {running.length > 0 && (
            <p>
              {runningNames}에게 진행 중인 작업이 있습니다. 그 작업은 이전 모델로 이어집니다.
            </p>
          )}
          {saving && <p role="status">모델을 시험 호출로 확인하고 있습니다…</p>}
          <div className="hv-actions">
            <button className="hv-primary" disabled={saving} onClick={() => void save(confirming)}>
              확인하고 저장
            </button>
            <button
              disabled={saving}
              onClick={() => {
                confirm(undefined)
                setDraft(undefined)
              }}
            >
              취소
            </button>
          </div>
        </div>
      )}
      {result && (
        <div className="hv-sheet" tabIndex={-1} ref={resultRef} role={'error' in result ? 'alert' : 'status'}>
          {'saved' in result ? (
            <p>
              <strong>저장했습니다.</strong> 다시 읽은 값입니다. 새 대화와 새 작업부터 적용됩니다.
            </p>
          ) : (
            <p>
              <strong>
                {result.unchanged
                  ? '저장하지 않았습니다. 아무것도 바뀌지 않았습니다.'
                  : result.now
                    ? '저장하지 못했습니다. 지금 값을 다시 읽었습니다.'
                    : '저장 결과를 확인하지 못했습니다. 잠시 후 이 화면을 다시 열어 확인하세요.'}
              </strong>{' '}
              {reason(result.error)}
            </p>
          )}
          <ul className="hv-meta">
            {Object.entries('saved' in result ? result.saved : result.now || {}).map(([id, model]) => (
              <li key={id}>
                {name(id)} · {model}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
