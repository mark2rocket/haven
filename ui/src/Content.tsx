import { useState } from 'react'
import { fieldLabel, names, type Detail, type Dict, type Violation } from './model'
import { Chip } from './Research'
import { Wait } from './state'
import { useVocab, Warnings } from './Validation'
import { ContentForm } from './ContentForm'

interface Plan {
  purpose: string; target: string; metric: string; stages: string[]; angle_type: string
  candidates: { angle_type: string; idea: string }[]
  scores: { fit: number; feasibility: number; reason: string }[]
}
type Line = { text?: string; code?: string; evidence_ids: string[] }
type Variant = { hook: Line; body: Line; cta: Line } | { sections: { heading: Line; body: Line }[] }
interface Copy {
  variants: Variant[]
  selected: number
  frame: string
  excluded: { index: number; fields: string[]; reason: string }[]
  qa: {
    ok: boolean
    counts: { hook?: number; body: number }[]
    overlaps: { left: number; right: number; percent: number }[]
    violations: Violation[]
  }
}

function Outline({ plan }: { plan: Plan }) {
  return <>
    <h3>{plan.purpose} · {plan.target}</h3>
    <p>성과 지표 · {plan.metric}</p>
    <div className="hv-scroll" tabIndex={0}>
      <table aria-label="앵글 점수표">
        <thead><tr>{['앵글', '아이디어', '적합성', '실행 가능성', '선정 근거'].map(k => <th scope="col" key={k}>{k}</th>)}</tr></thead>
        <tbody>{plan.candidates.map((candidate, i) => {
          const score = plan.scores[i]
          return <tr key={candidate.angle_type}>
            <th scope="row">{names[candidate.angle_type]}{candidate.angle_type === plan.angle_type && ' ✓ 선정'}</th>
            <td>{candidate.idea}</td><td className="hv-number">{score.fit}</td>
            <td className="hv-number">{score.feasibility}</td><td>{score.reason}</td>
          </tr>
        })}</tbody>
      </table>
    </div>
    <h3>구성안 · {names[plan.angle_type]}</h3>
    <ol>{plan.stages.map(s => <li key={s}>{s}</li>)}</ol>
  </>
}

function Variants({ copy, cta }: { copy: Copy; cta: Record<string, { label: string }> }) {
  const { qa, excluded } = copy
  function line(label: string, value: Line) {
    return <div className="hv-actions">
      <span className="hv-meta">{label}</span>
      <span>{value.text ?? cta[value.code!]?.label ?? '등록 해제'}</span>
      {value.evidence_ids.map(id => <Chip key={id} source={{ id }} />)}
    </div>
  }
  return <>
    <div className="hv-between">
      <h3>카피 변형 {copy.variants.length}개 · {names[copy.frame]}</h3>
      <span className="hv-chip">글자 수·금지어·어휘·중복률 {qa.ok ? '검사 통과' : '확인 필요'}</span>
    </div>
    <p className="hv-meta">금지어는 글자와 숫자의 표기를 맞춰 대조합니다. 다른 문자로 바꾼 표현이나 의역은 놓칠 수 있고 다른 말이 걸릴 수도 있습니다. 숫자와 효능은 출처에서 직접 확인하세요.</p>
    <Warnings items={qa.violations} />
    {copy.variants.map((variant, i) => {
      const counts = qa.counts[i]
      return <section key={i} className="hv-sheet">
        <div className="hv-between">
          <strong>변형 {i + 1}{i === copy.selected && ' ✓ 선택'}</strong>
          <span className="hv-meta">{counts.hook !== undefined && '후킹 ' + counts.hook + '자 · '}본문 {counts.body}자</span>
        </div>
        {'sections' in variant ? variant.sections.map((part, j) =>
          <div className="hv-stack" key={j}>{line('제목', part.heading)}{line('본문', part.body)}</div>) :
          <>{line('후킹', variant.hook)}{line('본문', variant.body)}{line('행동 유도', variant.cta)}</>}
      </section>
    })}
    {!!excluded.length && <div className="hv-stack">
      <h3>제외된 초안 {excluded.length}개</h3>
      {excluded.map(x => <p key={x.index}>원래 {x.index + 1}번 · {x.fields.map(fieldLabel).join(', ')} ·
        {x.reason === 'evidence' ? ' 확인 가능한 근거가 부족해 제외했습니다.' : x.reason}</p>)}
    </div>}
    {!!qa.overlaps.length && <details>
      <summary>변형 간 중복률 · {qa.overlaps.length}쌍</summary>
      {qa.overlaps.map(x => <p key={x.left + '-' + x.right}>{x.left + 1}번과 {x.right + 1}번 · {x.percent}%</p>)}
    </details>}
  </>
}

export function Content({ detail, home }: { detail: Detail; home: () => void }) {
  const { data, type, artifact_id, project_id } = detail
  const plan = type === 'content_plan'
  const copy = type === 'copy'
  const vocab = useVocab(plan || copy ? project_id : null)
  const [form, set] = useState<{ playbook: string; initial: Dict }>()
  if ((plan || copy) && !vocab.data) return <Wait resource={vocab} />
  const terms = vocab.data?.effective
  const channel = String(data.channel)
  const next = plan ? 'copy.write' : copy ? 'creative.brief' : 'asset.compose'
  const initial: Dict = plan ? { plan_id: artifact_id } : copy ?
    { plan_id: data.plan_id, copy_id: artifact_id } : { creative_brief_id: artifact_id }
  const revise = plan ? 'content.plan' : copy ? 'copy.write' : 'creative.brief'
  return <section className="hv-section">
    {terms && <p className="hv-meta">{terms.channels[channel]?.label || '등록 해제'} · {
      terms.placements[channel]?.[String(data.placement)]?.label || '등록 해제'} · {data.format === 'post' ? '게시글' : names[String(data.format)]}
      {plan && ' · ' + (terms.cta[String(data.cta)]?.label || '등록 해제')}</p>}
    {plan ? <Outline plan={data as unknown as Plan} /> :
      copy ? <Variants copy={data as unknown as Copy} cta={terms!.cta} /> : <>
        <h3>시각 방향 · {String(data.visual_direction)}</h3>
        <p>원본 조건 · {String(data.source_requirements)}</p>
        <p>금지 요소 · {(data.forbidden as string[]).join(' · ')}</p>
        <p>선택 카피 · 변형 {Number(data.selected) + 1}</p>
        <p>템플릿 · {(data.template_ids as string[]).map(k => names[k]).join(' / ')}</p>
      </>}
    {detail.effective && !form && <div className="hv-actions">
      {!detail.stale && <button className="hv-primary" onClick={() => set({ playbook: next, initial })}>{names[next]}</button>}
      <button onClick={() => set({ playbook: revise, initial: {
        artifact_id, strategy_id: data.strategy_id, plan_id: data.plan_id, copy_id: data.copy_id,
        angle_type: data.angle_type, frame: data.frame
      } })}>{plan ? '다른 앵글로 기획' : '새 버전 만들기'}</button>
    </div>}
    {form && <ContentForm {...form} project={project_id} done={home} cancel={() => set(undefined)} />}
  </section>
}
