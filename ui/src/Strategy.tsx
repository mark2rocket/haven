import type { Artifact, Detail, Violation } from './model'
import { VersionSources } from './Research'
import { Wait } from './state'
import { useVocab, Warnings } from './Validation'

interface StrategyData {
  research_id: string | null
  positioning: { target: string; category: string; benefit: string; reason_to_believe: string }
  kpis: { id: string; name: string; baseline: string | null; target: string | null }[]
  segments: { id: string; name: string; description: string; targeting: { key: string; value: string }[] }[]
  messages: { id: string; segment_id: string; message: string; proof: string; channel: string; placement: string; bid_strategy: string; cta: string }[]
  hypotheses: { id: string; if: string; then: string; measured_by: string; kpi_id: string }[]
  not_doing: { item: string; reason: string }[]
  warnings: Violation[]
}

export function Strategy({ detail, list }: { detail: Detail; list: Artifact[] }) {
  const vocab = useVocab(detail.project_id)
  if (!vocab.data) return <Wait resource={vocab} />
  const terms = vocab.data.effective
  const data = detail.data as unknown as StrategyData
  const report = list.find(x => x.artifact_id === data.research_id && !x.archived)
  const p = data.positioning
  return <section className="hv-section">
    <p className="hv-meta">전략 본문의 숫자와 목표는 계산기로 검증하지 않았습니다. 미디어 플랜과 증분 분석의 결과는 계산기 값입니다.</p>
    <Warnings items={data.warnings} />
    <h3>포지셔닝</h3>
    <div className="hv-fields">
      <p>대상 · {p.target}<br />범주 · {p.category}</p>
      <p>이점 · {p.benefit}<br />근거 · {p.reason_to_believe}</p>
    </div>
    {report?.effective_version ? <>
      <h3>참고 리서치의 현재 출처 · {report.title} v{report.effective_version}</h3>
      <VersionSources id={report.artifact_id} n={report.effective_version} />
    </> : <p className="hv-meta">표시할 리서치 출처가 없습니다.</p>}
    <h3>핵심 지표</h3>
    {data.kpis.map(k => <p key={k.id}>{k.name} · 기준선 {k.baseline ?? '없음'} → 목표 {k.target ?? '미정'}</p>)}
    <h3>세그먼트</h3>
    {data.segments.map(s => <p key={s.id}>
      <strong>{s.name}</strong> · {s.description}
      {s.targeting.map((t, i) => <span key={i}> · {terms.targeting_keys[t.key]?.label || '타기팅'} {t.value}</span>)}
    </p>)}
    <h3>메시지 매트릭스</h3>
    <div className="hv-scroll" tabIndex={0}>
      <table aria-label="메시지 매트릭스">
        <thead><tr>{['세그먼트', '메시지', '근거', '채널 · 게재위치', '입찰 방식', '행동 유도'].map(t => <th key={t} scope="col">{t}</th>)}</tr></thead>
        <tbody>{data.messages.map(m => <tr key={m.id}>
          <th scope="row">{data.segments.find(s => s.id === m.segment_id)?.name}</th>
          <td>{m.message}</td><td>{m.proof}</td>
          <td>{terms.channels[m.channel]?.label || m.channel} · {terms.placements[m.channel]?.[m.placement]?.label || '등록 해제'}</td>
          <td>{terms.bid_strategies[m.bid_strategy]?.label || '등록 해제'}</td>
          <td>{terms.cta[m.cta]?.label || '등록 해제'}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <h3>가설</h3>
    <div className="hv-scroll" tabIndex={0}>
      <table aria-label="가설">
        <thead><tr>{['조건', '기대 결과', '측정 방법', '핵심 지표'].map(t => <th key={t} scope="col">{t}</th>)}</tr></thead>
        <tbody>{data.hypotheses.map(h => <tr key={h.id}>
          <th scope="row">{h.if}</th><td>{h.then}</td><td>{h.measured_by}</td>
          <td>{data.kpis.find(k => k.id === h.kpi_id)?.name}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <h3>포기 항목</h3>
    {data.not_doing.map((x, i) => <p key={i}>{x.item} · {x.reason}</p>)}
  </section>
}
