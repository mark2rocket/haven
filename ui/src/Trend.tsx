import { useState, type KeyboardEvent } from 'react'
import { names } from './model'
import { formatMetric, type Output, type Period } from './performance'

const day = 86400000
const monday = (date: string) => Date.parse(date) - ((new Date(date).getUTCDay() + 6) % 7) * day

export function Trend({ output, period }: { output: Output; period: Period }) {
  const [weekly, group] = useState(false)
  const [key, choose] = useState<'spend' | 'conversions'>('spend')
  const [cursor, move] = useState(0)
  const [focused, focus] = useState(false)
  const [hovered, hover] = useState<string>()
  const rows = weekly ? output.weekly : output.daily
  const title = (weekly ? '주별 ' : '일별 ') + names[key] + ' 추이'
  const label = (n: number | null) => formatMetric(key, n, output.currency)
  const start = weekly ? monday(period.date_from) : Date.parse(period.date_from)
  const end = weekly ? monday(period.date_to) : Date.parse(period.date_to)
  const step = (weekly ? 7 : 1) * day
  // 위치만 계산한다. 주별 값과 빈 칸도 계산기가 준 그대로 쓴다.
  const max = rows.reduce((top, row) => Math.max(top, row[key] ?? 0), 0)
  const points = rows.map(row => {
    const date = 'date' in row ? row.date : row.week_start
    const time = Date.parse(date)
    const value = row[key]
    const x = start === end ? '50%' : (time - start) / (end - start) * 100 + '%'
    const y = max && value !== null ? (1 - value / max) * 100 + '%' : '100%'
    return { date, time, value, x, y, text: date + ' · ' + label(value) }
  })
  const dots = points.filter(p => p.value !== null)
  const count = dots.length
  const selected = hovered ? dots.find(p => p.date === hovered) : focused ? dots[cursor] : undefined
  function navigate(e: KeyboardEvent<SVGCircleElement>, index: number) {
    if (e.altKey || e.ctrlKey || e.metaKey) return
    const next = e.key === 'ArrowLeft' ? index - 1 : e.key === 'ArrowRight' ? index + 1
      : e.key === 'Home' ? 0 : e.key === 'End' ? count - 1 : undefined
    if (next === undefined) return
    e.preventDefault()
    hover(undefined)
    e.currentTarget.ownerSVGElement?.querySelectorAll('circle')[next]?.focus()
  }
  const first = new Date(start).toISOString().slice(0, 10)
  const last = new Date(end).toISOString().slice(0, 10)
  return <section className="hv-stack">
    <div className="hv-between">
      <h3>날짜별 추이</h3>
      <div className="hv-actions" onClick={() => move(0)}>
        <div role="group" aria-label="집계 기간">
          <button aria-pressed={!weekly} onClick={() => group(false)}>일</button>
          <button aria-pressed={weekly} onClick={() => group(true)}>주</button>
        </div>
        <div role="group" aria-label="추이 지표">
          {(['spend', 'conversions'] as const).map(k => <button key={k}
            aria-pressed={key === k} onClick={() => choose(k)}>{names[k]}</button>)}
        </div>
      </div>
    </div>
    {count ? <div className="hv-trend">
      <div className="hv-between"><strong>{title}</strong><output>{selected?.text}</output></div>
      <div className="hv-plot">
        <div className="hv-axis">{max > 0 && <span>{label(max)}</span>}<span>{label(0)}</span></div>
        <svg role="group" aria-label={title} width="100%" height="144">
          <desc>자료가 없는 구간은 선을 잇지 않습니다. 점에 초점을 두면 날짜와 값이 보입니다. 좌우 화살표로 점을 옮기고 Home과 End로 처음과 끝에 갈 수 있습니다. 아래 표에서도 확인할 수 있습니다.</desc>
          {points.map((p, i) => {
            const prev = points[i - 1]
            return p.value !== null && prev && prev.value !== null && p.time - prev.time === step
              ? <line key={p.date} x1={prev.x} y1={prev.y} x2={p.x} y2={p.y} /> : null
          })}
          {dots.map((p, i) =>
            <circle key={p.date} cx={p.x} cy={p.y} r="4" role="img" tabIndex={i === cursor ? 0 : -1} aria-label={p.text}
              onKeyDown={e => navigate(e, i)}
              onFocus={() => { move(i); focus(true); hover(undefined) }} onBlur={() => focus(false)}
              onMouseEnter={() => hover(p.date)} onMouseLeave={() => hover(undefined)}>
              <title>{p.text}</title>
            </circle>)}
        </svg>
        <div className="hv-dates">
          {start === end ? <span>{first}</span> : <><span>{first}</span><span>{last}</span></>}
        </div>
      </div>
      <p className="hv-meta">{weekly && '월요일이 주 시작일입니다. '}
        {count === 1 ? '값이 하나여서 점으로 표시합니다.' : '자료가 없는 구간은 선을 잇지 않습니다. 점 사이는 좌우 화살표로, 처음과 끝은 Home과 End로 이동합니다.'}</p>
    </div> : <p className="hv-empty">이 기간에 표시할 {names[key]} 값이 없습니다.</p>}
    <details>
      <summary>추이를 표로 보기</summary>
      <div className="hv-scroll" tabIndex={0}><table aria-label={title}>
        <thead><tr><th scope="col">{weekly ? '주 시작일' : '날짜'}</th><th scope="col" className="hv-number">{names[key]}</th></tr></thead>
        <tbody>{points.map(p => <tr key={p.date}>
          <th scope="row">{p.date}</th><td className="hv-number">{label(p.value)}</td>
        </tr>)}</tbody>
      </table></div>
    </details>
  </section>
}
