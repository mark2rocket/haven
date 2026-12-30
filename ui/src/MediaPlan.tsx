import { useContext, useState } from 'react'
import { names, type Detail } from './model'
import { Service, Wait } from './state'
import { Sources } from './Research'
import { Issues, metric, useVocab, Warnings } from './Validation'
import { useRevision, RevisionNotice } from './Revision'
import { formatMetric } from './performance'
import { planMetrics, shares, rates, outcomes, usePreview, type Edits, type Plan } from './mix'

interface Props {
  detail: Detail
  latest?: number
  open: (id: string, n: number) => void
}

export function MediaPlan({ detail, latest, open }: Props) {
  const vocab = useVocab(detail.project_id)
  const { show, dismiss } = useContext(Sources)
  const { labels } = useContext(Service)
  const [edits, edit] = useState<Edits>({})
  const plan = detail.data as unknown as Plan
  const { draft, result, error, retry } = usePreview(plan, edits)
  const revision = useRevision()
  if (!vocab.data) return <Wait resource={vocab} />
  const channelName = (key: string) => vocab.data!.effective.channels[key]?.label || key
  const readOnly = !!revision.saved || latest !== detail.version
  const { allocation, forecast } = result || {}
  const rows = draft?.channels || plan.channels
  const disabled = readOnly || revision.busy
  function input(id: string, name: string, value: number | null) {
    return <input className="hv-number" aria-label={name} inputMode="decimal"
      style={{ width: Math.max(12, String(edits[id] ?? value ?? '').length + 3) + 'ch' }}
      disabled={disabled} value={edits[id] ?? value ?? ''} placeholder="—"
      onChange={e => {
        dismiss()
        revision.clear()
        edit({ ...edits, [id]: e.target.value })
      }} />
  }

  function inspect(key: keyof typeof planMetrics, title: string, value: string) {
    const kind = ['budget', 'share_total', 'unallocated'].includes(key) ? 'allocation' : 'forecast'
    const calc = plan.calculators[kind]
    show({
      id: calc.id, calculation: <>
        <h3>{names[calc.id]} · v{calc.version}</h3>
        <strong>{title} · {value}</strong>
        <p>{draft?.dirty ? '미리보기' : '저장된 계산'} · 총예산 {formatMetric('spend', draft?.total ?? null, plan.currency)}</p>
        {rows.map(row => <div key={row.channel} className="hv-sheet">
          <strong>{channelName(row.channel)}</strong>
          {kind === 'allocation' ? shares.map(k => <p key={k}>{names[k]} · {formatMetric('ctr', row[k], plan.currency)}</p>) : <>
            <p>예산 · {formatMetric('spend', allocation?.rows.find(r => r.channel === row.channel)?.budget ?? null, plan.currency)}</p>
            {rates.map(k => {
              const g = row.assumptions[k]
              return <p key={k}>{metric(k)} · {formatMetric(k === 'incrementality' ? 'ctr' : k, g?.value ?? null, plan.currency)} {g && labels[g.source]}</p>
            })}
          </>}
        </div>)}
      </>
    })
  }
  function number(key: keyof typeof planMetrics, title: string, value?: number | null) {
    if (value == null) return '—'
    const text = formatMetric(planMetrics[key], value, plan.currency)
    return <button className="hv-result" key={value} aria-label={title + ' ' + text + ' 계산 보기'}
      onClick={() => inspect(key, title, text)}>{text}</button>
  }
  function output(name: string, row?: Record<string, number | string | null>) {
    return outcomes.map(k => <td className="hv-number" key={k}>{number(k, name + ' ' + names[k], row?.[k] as number | null)}</td>)
  }
  return <section className="hv-section hv-mix">
    <div className="hv-between">
      <h3>배분표 · {plan.currency}</h3>
      {plan.period && <span>{plan.period.start} ~ {plan.period.end}</span>}
    </div>
    {latest && latest > detail.version && !revision.saved &&
      <div>이전 버전입니다. <button onClick={() => open(detail.artifact_id, latest)}>최신 버전 v{latest} 열기</button></div>}
    <div className="hv-actions">
      <label>총예산{input('total_budget', '총예산', plan.total_budget)}</label>
      <strong>예상 전환 {number('conversions', '예상 전환', forecast?.total.conversions)}</strong>
      <strong>통합 CPA {number('cpa', '통합 CPA', forecast?.total.cpa)}</strong>
      <span>미배분 {number('unallocated', '미배분', allocation?.unallocated)}</span>
    </div>
    <p className="hv-meta">비중과 비율은 0~1로 입력하세요. 비중은 소수 4자리, 금액은 2자리, 비율은 6자리까지입니다. 결과를 누르면 계산기와 입력값이 열립니다.</p>
    <div className="hv-scroll" tabIndex={0} aria-label="채널별 배분과 가정치">
      <table aria-label="배분표">
        <thead><tr><th scope="col">채널</th><th scope="col">예산</th>
          {[...shares, ...rates].map(k => <th scope="col" key={k}>{metric(k)}</th>)}
        </tr></thead>
        <tbody>{rows.map((row, i) => {
          const name = channelName(row.channel)
          return <tr key={row.channel}>
            <th scope="row">{name}</th>
            <td className="hv-number">{number('budget', name + ' 예산', allocation?.rows.find(r => r.channel === row.channel)?.budget)}</td>
            {shares.map(k => <td key={k}>{input(i + k, name + ' ' + names[k], row[k])}</td>)}
            {rates.map(k => {
              const given = row.assumptions[k]
              const id = given?.evidence_id
              const source = given ? labels[given.source] : '값 없음'
              return <td key={k}>
                {input(i + k, name + ' ' + metric(k), given?.value ?? null)}
                {id ? <button className="hv-source" aria-label={name + ' ' + metric(k) + ' ' + source + ' 근거'}
                  onClick={() => show({ id })}>{source}</button> :
                  <span className="hv-meta">{given?.source === 'llm_guess' && '⚠ '}{source}</span>}
                {k === 'incrementality' && given?.source !== 'measured' && <div className="hv-meta">미측정 가정</div>}
              </td>
            })}
          </tr>
        })}</tbody>
        <tfoot><tr><th scope="row">합계</th>
          <td>{number('budget', '배분 합계', allocation?.allocated)}</td>
          <td>{number('share_total', '비중 합계', allocation?.share_total)}</td>
          <td colSpan={7} />
        </tr></tfoot>
      </table>
    </div>
    <div className="hv-actions">
      {!readOnly && <>
        <button className="hv-primary"
          disabled={!draft?.dirty || !result || !!allocation?.warnings.length || revision.busy}
          onClick={() => draft && void revision.save(detail.artifact_id, detail.version, draft.patch)}>새 버전 저장</button>
        <button disabled={revision.busy || !Object.keys(edits).length}
          onClick={() => { dismiss(); edit({}); revision.clear() }}>편집 취소</button>
      </>}
      <span role="status">{error ? '계산 중단' : !result ? '계산 중…' : draft?.dirty ? '계산기 미리보기' : '저장된 계산 결과'}</span>
    </div>
    <Issues error={error} />
    {retry && <button onClick={retry}>다시 계산</button>}
    <RevisionNotice state={revision} open={open} />
    <Warnings items={allocation?.warnings} />
    <Warnings items={forecast?.warnings} compact />
    <h3>예상 결과</h3>
    <div className="hv-scroll" tabIndex={0} aria-label="채널별 예상 결과">
      <table aria-label="예상 결과">
        <thead><tr><th scope="col">채널</th>{outcomes.map(k => <th scope="col" key={k}>{names[k]}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.channel}>
          <th scope="row">{channelName(row.channel)}</th>
          {output(channelName(row.channel), forecast?.rows.find(r => r.channel === row.channel))}
        </tr>)}</tbody>
        <tfoot><tr><th scope="row">합계</th>{output('합계', forecast?.total)}</tr></tfoot>
      </table>
    </div>
    <h3>최초 제안 근거</h3>
    <p>{plan.rationale.summary}</p>
    {plan.rationale.channels.map(c => <p key={c.channel}>{channelName(c.channel)} · {c.reason}</p>)}
  </section>
}
