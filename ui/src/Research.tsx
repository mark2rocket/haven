import { useContext, createContext } from 'react'
import { Service, useResource, Wait } from './state'
import { versionPath, type Detail } from './model'
import type { Enums } from './enums'

type Claim = {
  id: string
  text: string
  quote?: string
  evidence_ids?: string[]
  demoted?: { from: 'fact' | 'inference'; reasons: string[] }
}
type Report = {
  questions: string[]
  summary?: string
  facts: Claim[]
  inferences: { text: string; id: string; fact_ids: string[] }[]
  open_questions: Claim[]
}
export type Source = { id: string; quote?: string; calculation?: React.ReactNode }
export type Evidence = { id: string; level: Enums['evidence_level']; title: string; source_uri: string }
export const Sources = createContext<{
  list: Evidence[]
  show: (source: Source) => void
  dismiss: () => void
}>(null!)
function citations(claim: Claim) {
  return (claim.evidence_ids || []).map((id) => ({ id, quote: claim.quote }))
}
export function Chip({ source }: { source: Source }) {
  const { list, show } = useContext(Sources)
  const { labels } = useContext(Service)
  const i = list.findIndex((e) => e.id === source.id)
  const level = i >= 0 ? labels[list[i].level] : ''
  return (
    <button className="hv-source" onClick={() => show(source)}>
      출처{i >= 0 ? ' ' + (i + 1) : ''}
      {level && ' · ' + level}
    </button>
  )
}
function Chips({ items }: { items: Source[] }) {
  return (
    <div className="hv-actions">
      {items.map((s) => (
        <Chip key={s.id} source={s} />
      ))}
    </div>
  )
}
// 수치가 든 사실은 원문 문장 그대로다(부록 L). 마침표 없는 제목 줄이 문장 앞에 딸려 올 수 있어, 글은 바꾸지 않고 그 줄만 떼어 흐리게 보인다.
function FactText({ number, text }: { number: number; text: string }) {
  const lines = text.split('\n')
  const sentence = lines.pop()
  return (
    <>
      {lines.map((line, i) => (
        <div className="hv-meta" key={i}>
          {line}
        </div>
      ))}
      <div className="hv-fact">
        {number}. {sentence}
      </div>
    </>
  )
}
export function VersionSources({ id, n }: { id: string; n: number }) {
  const version = useResource<Detail>(versionPath(id, n))
  if (!version.data) return <Wait resource={version} />
  return <ResearchSources detail={version.data} />
}
export function ResearchSources({ detail }: { detail: Detail }) {
  if (detail.type !== 'research') return null
  const data = detail.data as unknown as Report
  const items = [...data.facts, ...data.open_questions].flatMap(citations)
  const unique = items.filter((s, i) => items.findIndex((x) => x.id === s.id) === i)
  return unique.length ? <Chips items={unique} /> : <p>인용한 증거가 없습니다.</p>
}

export function Research({ detail }: { detail: Detail }) {
  const data = detail.data as unknown as Report
  const { list, show } = useContext(Sources)
  const ids = new Set([...data.facts, ...data.open_questions].flatMap((c) => c.evidence_ids || []))
  return (
    <section className="hv-section">
      <h3>조사 질문</h3>
      {data.questions.map((q, i) => (
        <p key={i}>{q}</p>
      ))}
      {data.summary && <p>{data.summary}</p>}
      <h3>사실 {data.facts.length}건</h3>
      <p className="hv-meta">
        원문 대조는 인용구와 저장한 글을 비교합니다. 내용의 진위와 맥락은 직접 확인하세요.
      </p>
      {data.facts.length > 0 && (
        <div className="hv-scroll" tabIndex={0}>
          <table aria-label="사실과 인용구">
            <thead>
              <tr>
                <th scope="col">사실</th>
                <th scope="col">인용구와 출처</th>
              </tr>
            </thead>
            <tbody>
              {data.facts.map((f, i) => (
                <tr key={f.id}>
                  <td>
                    <FactText number={i + 1} text={f.text} />
                  </td>
                  <td>
                    <q>{f.quote}</q>
                    <Chips items={citations(f)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h3>추론 {data.inferences.length}건</h3>
      {data.inferences.map((item) => (
        <p key={item.id}>
          {item.text}{' '}
          <span className="hv-meta">
            근거 ·{' '}
            {data.facts
              .flatMap((f, i) => (item.fact_ids.includes(f.id) ? ['사실 ' + (i + 1)] : []))
              .join(', ')}
          </span>
        </p>
      ))}
      <h3>미확인 {data.open_questions.length}건</h3>
      {data.open_questions.map((item) => (
        <div className="hv-sheet" key={item.id}>
          <strong>{item.text}</strong>
          {item.demoted?.reasons.map((reason, i) => (
            <p key={i}>
              미확인 사유 ·{' '}
              {reason
                .replace(/ \(증거 [\w-]+\)$/, '')
                .replace(
                  /^근거 사실 [\w-]+ 가 미확인으로 내려갔다$/,
                  '근거로 든 사실이 원문 대조를 통과하지 못했습니다.'
                )}
            </p>
          ))}
          {item.quote && <q>{item.quote}</q>}
          <Chips items={citations(item)} />
        </div>
      ))}
      <h3>저장한 출처</h3>
      {list.map(
        (e, i) =>
          ids.has(e.id) && (
            <button key={e.id} onClick={() => show({ id: e.id })}>
              출처 {i + 1} · {e.title || e.source_uri}
            </button>
          )
      )}
      {!ids.size && <p>인용한 출처가 없습니다.</p>}
    </section>
  )
}
