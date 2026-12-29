import { useContext, useState } from 'react'
import { names, type Detail } from './model'
import { Sources } from './Research'
import { Wait } from './state'
import { useVocab } from './Validation'
import { columns, formatMetric, media, range, type Channels, type Output, type RecordData, type Values } from './performance'

type Props = { output: Output; channels: Channels }

function Numbers({ values, currency }: { values: Values; currency: string }) {
  return columns.map(key => <td key={key} className="hv-number">{formatMetric(key, values[key], currency)}</td>)
}

export function PerformanceTable({ output, channels, group }: Props & { group: 'rows' | 'weekly' | 'campaigns' }) {
  const [expanded, set] = useState(false)
  const rows = output[group]
  if (!rows.length) return null
  const title = { rows: '매체별', weekly: '주별', campaigns: '캠페인별' }[group]
  const campaign = group === 'campaigns'
  const limit = 10
  const fold = campaign && rows.length > limit
  return <section className="hv-stack hv-perf-table">
    <div className="hv-between">
      <h3>{title}</h3>
      {campaign && <span className="hv-meta">캠페인 이름이 있는 줄만 · 지출 큰 순</span>}
    </div>
    <div className="hv-scroll" tabIndex={0} aria-label={title + ' 표 스크롤'}>
      <table aria-label={title}>
        <thead><tr>
          {campaign && <th scope="col">캠페인</th>}
          <th scope="col">{group === 'weekly' ? '주 시작일' : '매체'}</th>
          {columns.map(k => <th scope="col" className="hv-number" key={k}>{names[k]}</th>)}
        </tr></thead>
        <tbody>{(fold && !expanded ? rows.slice(0, limit) : rows).map((row, i) =>
          <tr key={i}>
            {'campaign' in row && <th scope="row">{String(row.campaign)}</th>}
            {'week_start' in row ? <th scope="row">{row.week_start}</th>
              : campaign ? <td className="hv-media-name">{media(channels, row.channel)}</td>
              : <th scope="row" className="hv-media-name">{media(channels, row.channel)}</th>}
            <Numbers values={row} currency={output.currency} />
          </tr>)}
        </tbody>
        {group === 'rows' && <tfoot><tr><th scope="row">합계</th>
          <Numbers values={output.total} currency={output.currency} /></tr></tfoot>}
      </table>
    </div>
    {fold && <button aria-expanded={expanded} onClick={() => set(!expanded)}>
      {expanded ? '캠페인 접기' : '캠페인 ' + rows.length + '개 모두 보기'}</button>}
  </section>
}

export function MediaTable(props: Props) {
  const { output, channels } = props
  // 경고의 위치와 줄 수는 계산기에서 온다. 합계와 매체 외의 묶음은 접어 둔다.
  const main: string[] = [], other: string[] = []
  let missing = false
  for (const warning of output.warnings) {
    const parts = warning.field.split('/')
    const group = parts[1], i = Number(parts[2]), key = parts.at(-1)!
    if (warning.kind === 'undefined_ratio' && !columns.some(column => column === key)) continue
    if (warning.kind === 'missing_values') missing = true
    const label = group === 'total' ? '합계' : group === 'rows' ? media(channels, output.rows[i].channel)
      : group === 'daily' ? output.daily[i].date : group === 'weekly' ? output.weekly[i].week_start + ' 시작 주'
      : media(channels, output.campaigns[i].channel) + ' · ' + output.campaigns[i].campaign
    const text = label + ' · ' + names[key] + (warning.kind === 'missing_values'
      ? ' ' + warning.value + '줄 비어 있음' : ' 계산 불가 (분모가 0)')
    if (group === 'total' || group === 'rows') main.push(text)
    else other.push(text)
  }
  return <div className="hv-stack">
    <PerformanceTable {...props} group="rows" />
    {(main.length > 0 || other.length > 0) && <div className="hv-meta hv-perf-note">
      <p>— 는 값을 구할 수 없는 칸입니다.{missing && ' 빈 줄이 있는 열은 일부만 더하지 않습니다.'}</p>
      {main.map((text, i) => <p key={i}>{text}</p>)}
      {!!other.length && <WarningDetails rows={other} />}
    </div>}
  </div>
}

function WarningDetails({ rows }: { rows: string[] }) {
  const [open, set] = useState(false)
  return <details onToggle={e => set(e.currentTarget.open)}>
    <summary>날짜·주·캠페인별 계산 경고 {rows.length}개</summary>
    {open && <div className="hv-scroll" tabIndex={0}>{rows.map((text, i) => <p key={i}>{text}</p>)}</div>}
  </details>
}

const unused = { excluded: '사용자가 뺌', currency_mismatch: '통화가 다름', damaged: '파일 손상' }
export function SavedTables({ data, project, calc }: { data: RecordData; project: string; calc?: string }) {
  const { list, show } = useContext(Sources)
  const vocab = useVocab(project)
  if (!vocab.data) return <Wait resource={vocab} />
  const props = { output: data.output, channels: vocab.data.effective.channels }
  return <section className="hv-section">
    <div className="hv-actions">
      <strong>쓰인 파일 {data.files.length}개</strong>
      {data.files.map(({ evidence_id: id }, i) => <button key={id} className="hv-source" onClick={() => show({ id })}>
        {list.find(e => e.id === id)?.title || '입력 파일 ' + (i + 1)}</button>)}
      <span className="hv-meta">금액 {data.output.currency}</span>
      {calc && <button className="hv-source" onClick={() => show({ id: calc })}>계산 기록 보기</button>}
    </div>
    {data.unused_files.map((f, i) => <p className="hv-meta" key={i}>쓰지 않은 파일 · {f.file_name} · {unused[f.reason]}</p>)}
    {range(data.period) !== range(data.output.period) && <p>자료가 있는 기간 · {range(data.output.period)}</p>}
    <MediaTable {...props} />
    <PerformanceTable {...props} group="weekly" />
    <PerformanceTable {...props} group="campaigns" />
  </section>
}

export function PerformanceSummary({ detail }: { detail: Detail }) {
  const data = detail.data as unknown as RecordData & {
    calc_evidence_id: string
    interpretation: { summary: string; cautions: string[] }
  }
  return <section className="hv-section">
    <p className="hv-meta">매체가 보고한 수치이며 광고의 증분 효과를 뜻하지 않습니다.</p>
    <SavedTables data={data} project={detail.project_id} calc={data.calc_evidence_id} />
    <h3>해석</h3>
    <p className="hv-prose">{data.interpretation.summary}</p>
    <h3>주의할 점</h3>
    {data.interpretation.cautions.map((text, i) => <p className="hv-prose" key={i}>{text}</p>)}
    <p className="hv-meta">프로젝트 폴더의 ‘5 분석’에서 사본을 확인할 수 있습니다.</p>
  </section>
}
