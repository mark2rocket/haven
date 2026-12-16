import { useContext, useState } from 'react'
import { Sources } from './Research'
import { useResource, Wait } from './state'
import { RevisionNotice, useRevision } from './Revision'
import { names, type Artifact, type Detail, type Dict, type Violation } from './model'
import { useVocab, Warnings } from './Validation'

export function Trust({ project }: { project: string }) {
  const result = useResource<{ unmeasured: null | { count: number; llm_guess: number; not_measured: number; plans: number } }>(
    '/projects/' + project + '/trust')
  if (!result.data) return <Wait resource={result} />
  const u = result.data.unmeasured
  return u ? <p>유효 미디어 플랜 {u.plans}개 · <strong>미측정·추정 {u.count}건</strong> · 추정 가정치 {u.llm_guess}건 · 미측정 증분 계수 {u.not_measured}건</p>
    : <p className="hv-meta">승인된 미디어 플랜이 생기면 미측정·추정 건수가 표시됩니다.</p>
}

interface Props {
  detail: Detail
  list: Artifact[]
  open: (id: string, n: number) => void
}
function Apply({ detail, list, open }: Props) {
  const plans = list.filter(a => a.type === 'media_plan' && !a.archived && a.versions.length)
  const [target, set] = useState(() => plans.find(a => a.artifact_id === detail.data.media_plan_id)?.artifact_id || '')
  const revision = useRevision()
  const { saved, failure, busy } = revision
  const plan = plans.find(p => p.artifact_id === target)
  const base = plan?.versions.at(-1)?.version
  const [requested, remember] = useState<number>()
  const ack = failure?.violations?.find(v => v.kind === 'needs_acknowledgement')
  if (!detail.effective) return <p>유효 버전의 분석 결과만 배분표에 반영할 수 있습니다.</p>
  if (!plans.length) return <p>먼저 홈에서 미디어 플랜을 만드세요.</p>
  function apply(confirm: boolean) {
    if (!plan || !base) return
    remember(base)
    void revision.save(plan.artifact_id, base, {
      apply_lift: {
        artifact_id: detail.artifact_id, ...(confirm ? { acknowledge_warnings: true } : {})
      }
    })
  }
  return <section className="hv-section">
    {!saved && <div className="hv-actions">
      <label>반영할 미디어 플랜<select disabled={busy} value={target}
        onChange={e => { revision.clear(); set(e.target.value) }}>
        <option value="">플랜 선택</option>
        {plans.map(p => <option key={p.artifact_id} value={p.artifact_id}>{p.title} · v{p.versions.at(-1)!.version}</option>)}
      </select></label>
      {!ack && <button className="hv-primary" disabled={busy || !base} onClick={() => apply(false)}>배분표에 반영</button>}
    </div>}
    {ack ? <div className="hv-sheet" role="alert">
      {requested === base ? <>
        <p>{ack.message}</p>
        <button className="hv-primary" onClick={() => apply(true)}>경고를 확인하고 반영</button>
      </> : <p>다른 곳에서 먼저 고쳤습니다. 대상 버전을 다시 확인하세요.</p>}
      <button onClick={revision.clear}>취소</button>
    </div> : <RevisionNotice state={revision} open={open} />}
  </section>
}

export function Lift(props: Props) {
  const { detail } = props
  const { show } = useContext(Sources)
  const vocab = useVocab(detail.project_id)
  if (!vocab.data) return <Wait resource={vocab} />
  const data = detail.data
  const kind = String(data.kind)
  const output = data[kind] as Dict
  const calc = data.calculator as { id: string; version: string }
  const title = names[calc.id] + ' · v' + calc.version
  const channel = vocab.data.effective.channels[String(data.channel)]?.label || String(data.channel)
  const text = data.interpretation as { summary: string; cautions: string[] } | null
  const recordId = data.calc_evidence_id
  const inputs = Object.entries(data.params as Dict).filter(([, v]) => v != null)
  const intervals: Record<string, string> = { rate_diff: 'rate_diff', lift: 'lift', estimate: 'ci', incremental_conversions: 'incremental_conversions' }
  const fields = kind === 'design' ? ['sample_per_group', 'days', 'total_sample', 'baseline_rate', 'expected_rate',
    'mde_absolute', 'mde_relative', 'alpha', 'power'] : [
    ...(kind === 'two_group' ? ['lift', 'rate_diff', 'rate_test', 'rate_control'] : ['estimate', 'test_change', 'control_change']),
    'incremental_conversions', 'incrementality_factor', 'icpa', 'incremental_revenue', 'iroas', 'p_value', 'alpha',
    ...(kind === 'two_group' ? ['z'] : ['t', 'df'])
  ]
  function value(key: string, label: string) {
    const v = output[key]
    if (typeof v !== 'number') return '—'
    return <button className="hv-result" aria-label={label + ' ' + v + ' 계산 보기'} onClick={() => show(typeof recordId === 'string' ? { id: recordId } : {
      id: calc.id,
      calculation: <>
        <h3>{title}</h3>
        <p>{channel} · {label} {v}</p>
        <h3>계산 입력</h3>
        {inputs.map(([k, n]) => <p key={k}>{names[k]} · {String(n)}</p>)}
        {typeof data.import_evidence_id === 'string' && <button onClick={() => show({ id: String(data.import_evidence_id) })}>입력 파일 보기</button>}
      </>
    })}>{v}</button>
  }
  return <section className="hv-section">
    <div className="hv-between">
      <h3>{channel} · {title}</h3>
      <div className="hv-actions">
        {typeof data.import_evidence_id === 'string' && <button className="hv-source" onClick={() => show({ id: String(data.import_evidence_id) })}>입력 파일 보기</button>}
        {typeof recordId === 'string' && <button className="hv-source" onClick={() => show({ id: recordId })}>계산 기록 보기</button>}
      </div>
    </div>
    <p className="hv-meta">계산기 결과 · 비율은 소수로 표시합니다. — 표시는 값을 구할 수 없는 항목입니다.</p>
    <Warnings items={output.warnings as unknown as Violation[]} />
    {kind !== 'design' && <p>통계적 유의성 · {output.significant == null ? '검정 불가' : output.significant ? '유의함' : '유의하지 않음'}</p>}
    {kind === 'geo_did' && <p>지역 수 · 실험 {String((output.geos as Dict).test)} / 대조 {String((output.geos as Dict).control)}
      {' '}· 기간 · 사전 {String((output.days as Dict).pre)}일 / 사후 {String((output.days as Dict).post)}일</p>}
    <div className="hv-scroll" tabIndex={0}>
      <table aria-label="증분 계산 결과">
        <thead><tr><th scope="col">지표</th><th className="hv-number" scope="col">계산값</th>
          {kind !== 'design' && <th className="hv-number" scope="col">{output.alpha === 0.05 ? '95% ' : ''}신뢰구간</th>}
        </tr></thead>
        <tbody>{fields.map(k => <tr key={k}><th scope="row">{names[k]}</th>
          <td className="hv-number">{value(k, names[k])}</td>
          {kind !== 'design' && <td className="hv-number">{intervals[k] && <>
            {value(intervals[k] + '_low', names[k] + ' 하한')} ~ {value(intervals[k] + '_high', names[k] + ' 상한')}
          </>}</td>}
        </tr>)}</tbody>
      </table>
    </div>
    {text && <><h3>증분 분석 해석 초안</h3><p>{text.summary}</p>
      {text.cautions.map((v, i) => <p key={i}>유의 사항 · {v}</p>)}</>}
    <Trust project={detail.project_id} />
    {kind !== 'design' && output.incrementality_factor != null && <Apply {...props} />}
  </section>
}
