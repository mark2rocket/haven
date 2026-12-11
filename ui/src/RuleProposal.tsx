import type { Dict, Value } from './model'
import { display, names } from './model'

export interface Suggestion {
  rules: Dict
  report: {
    examples: number
    matched: number
    separator: string
    level: string
    unmatched: string[]
    problems: string[]
  }
}

function changedFields(before: Value | undefined, after: Value | undefined, path: string[] = []): string[] {
  if (JSON.stringify(before) === JSON.stringify(after)) return []
  const object = (v: Value | undefined): v is Dict => !!v && typeof v === 'object' && !Array.isArray(v)
  if ((object(before) || before === undefined) && (object(after) || after === undefined)) {
    const keys = new Set([...Object.keys(before || {}), ...Object.keys(after || {})])
    return [...keys].flatMap((k) => changedFields(before?.[k], after?.[k], [...path, k]))
  }
  const format = (v: Value | undefined) => {
    if (v === undefined) return '없음'
    if (path[0] === 'levels' && Array.isArray(v)) return v.map((t) => names[String(t)] || t).join(' · ')
    if (['case', 'charset', 'kind'].includes(path.at(-1)!) && typeof v === 'string') return names[v] || v
    return display(v)
  }
  const title = path.map((k, i) => (path[0] === 'codes' && i === 2 ? k : names[k] || k)).join(' · ')
  return [title + '　' + format(before) + ' → ' + format(after)]
}

export function RuleProposal({
  proposal,
  current,
  disabled,
  apply
}: {
  proposal: Suggestion
  current: Dict
  disabled: boolean
  apply: () => void
}) {
  const { report, rules } = proposal
  const order = (rules.levels as Dict)[report.level] as string[]
  return (
    <section className="hv-sheet">
      <h3>제안한 규칙</h3>
      <p>
        일치 {report.matched}/{report.examples} · 구분자 {report.separator}
      </p>
      <p>
        {names[report.level] || report.level} 토큰 순서 · {order.map((token) => names[token] || token).join(' · ')}
      </p>
      {changedFields(current, rules).map((change) => (
        <p key={change}>{change}</p>
      ))}
      {!!report.unmatched.length && <p>맞지 않는 예시 · {report.unmatched.join(', ')}</p>}
      {report.problems.map((problem) => (
        <p role="alert" key={problem}>
          {problem}
        </p>
      ))}
      <button disabled={disabled || !!report.problems.length} onClick={apply}>
        제안 적용
      </button>
    </section>
  )
}
