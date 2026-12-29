import { useFileChoice, importTimes, kept, PerformanceWait } from './PerformanceFiles'
import { media, range, type Channels, type Period, type Performance } from './performance'
import { readBase64 } from './uploads'
import { useContext, useState } from 'react'
import { Service, useResource, Wait } from './state'
import { names, type Labels, type Project, type Violation } from './model'
import { Sources } from './Research'
import { Issues, Warnings, useVocab, type Failure } from './Validation'

export const kinds: Labels = { performance: '성과', lift_two_group: '증분 2집단', lift_geo: '증분 지역' }
export interface Files {
  imports: {
    kind: string; file_name: string; currency: string; rows: number; evidence_id: string; captured_at: string
    excluded: boolean; summary: (Period & { channels: string[] }) | null
  }[]
  columns: Record<string, { name: string; type: string; required: boolean }[]>
  presets: { id: string; title: string; verified: boolean }[]
  limits: { bytes: number; rows: number }
}
interface Preview {
  columns: string[]
  missing: string[]
  unmapped: string[]
  mapping: Labels
  constants: Labels
  rows: number
  rounded_cells: { line: number; column: string; from: string; to: number }[]
  warnings: Violation[]
  preview: Record<string, string | number | null>[]
  evidence_id: string | null
}

export function Imports({ project }: { project: Project }) {
  const [open, toggle] = useState(false)
  return <section className="hv-section">
    <div><button aria-expanded={open} onClick={() => toggle(!open)}>CSV 가져오기</button></div>
    {open && <ImportForm project={project} />}
  </section>
}

export function ImportForm({ project, manage = false }: { project: Project; manage?: boolean }) {
  const { host, refresh } = useContext(Service)
  const { show } = useContext(Sources)
  const path = '/projects/' + project.id + '/imports'
  const files = useResource<Files>(path)
  const vocab = useVocab(project.id)
  const [kind, choose] = useState('performance')
  const [preset, pick] = useState('')
  const [file, setFile] = useState<File>()
  const [currency, setCurrency] = useState(project.currency)
  const [confirmed, confirm] = useState(false)
  const [result, setResult] = useState<Preview>()
  const [mapping, map] = useState<Labels>({})
  const [channel, fix] = useState('')
  const [aliases, link] = useState<Labels>({})
  const [valid, validate] = useState(false)
  const [error, fail] = useState<Failure>()
  const [busy, wait] = useState(false)
  if (!files.data) return <Wait resource={files} />
  if (!vocab.data) return <Wait resource={vocab} />
  const { presets, columns, imports, limits } = files.data
  const channels = vocab.data.effective.channels
  const options = Object.entries(channels).map(([key, v]) => <option key={key} value={key}>{v.label}</option>)
  const unknown = new Set([...Object.keys(aliases), ...(error?.violations || [])
    .filter(v => v.kind === 'vocab' && v.column === 'channel').map(v => String(v.value))])
  const saved = result?.evidence_id

  function reset() {
    map({})
    fix('')
    link({})
    setResult(undefined)
    fail(undefined)
    validate(false)
    confirm(false)
  }
  async function submit(save: boolean) {
    if (busy || !file || !confirmed || (save && !valid)) return
    wait(true)
    fail(undefined)
    try {
      if (file.size > limits.bytes) throw Error('파일 크기를 ' + limits.bytes + '바이트 이하로 줄여 주세요.')
      const data = await host.request<Preview>(path, 'POST', {
        kind, currency, file_name: file.name, content_base64: await readBase64(file),
        dry_run: !save, preset: preset || undefined, mapping,
        constants: channel ? { channel } : undefined, channel_map: aliases
      })
      setResult(data)
      map(data.mapping)
      fix(data.constants.channel || '')
      validate(!save && data.missing.length === 0)
      if (save) refresh()
    } catch (e) {
      validate(false)
      fail(e as Failure)
    } finally {
      wait(false)
    }
  }
  const list = <FileList project={project.id} files={imports} channels={channels}
    expanded={manage} />
  return <div className="hv-sheet">
    {manage && list}
    <fieldset disabled={busy}>
      <legend>파일과 통화</legend>
      <div className="hv-fields">
        <label>종류<select value={kind} onChange={e => {
          choose(e.target.value)
          pick('')
          setFile(undefined)
          reset()
        }}>{Object.entries(kinds).map(([k, title]) => <option value={k} key={k}>{title}</option>)}</select></label>
        {kind === 'performance' && <label>프리셋<select value={preset} onChange={e => {
          pick(e.target.value)
          reset()
        }}><option value="">표준 열 이름으로 찾기</option>
          {presets.map(p => <option value={p.id} key={p.id}>{p.title}{!p.verified && ' · 확인되지 않은 프리셋'}</option>)}
        </select></label>}
        <label>CSV 파일<input type="file" key={kind} accept=".csv,text/csv" onChange={e => {
          setFile(e.target.files?.[0])
          reset()
        }} /></label>
        <label>파일 통화<input value={currency} maxLength={3} onChange={e => {
          setCurrency(e.target.value.toUpperCase())
          reset()
        }} /></label>
      </div>
      {presets.find(p => p.id === preset)?.verified === false &&
        <p role="status">확인되지 않은 프리셋입니다. 저장 전에 원본 열과 미리보기를 대조하세요.</p>}
      <p className="hv-meta">첫 줄은 열 이름입니다. 최대 {limits.rows}줄 · 프로젝트 통화({project.currency})와 다르면 서버가 거부합니다. 환산하지 않습니다.</p>
      <label className="hv-check"><input type="checkbox" disabled={!file || !!saved}
        checked={confirmed} onChange={e => { confirm(e.target.checked); validate(false) }} />
        이 파일의 금액은 {currency}입니다.</label>
    </fieldset>
    {!saved && <>
      {result && <fieldset disabled={busy}>
        <legend>열 매핑 · {result.rows}줄</legend>
        {!!result.missing.length && <p role="status">원본 열을 골라 주세요 · {result.missing.map(k => names[k]).join(', ')}</p>}
        <div className="hv-fields">
          {columns[kind].map(({ name, required }) =>
            <label key={name}>{names[name]}{required && ' (필수)'}
              <select value={mapping[name] || ''} onChange={e => {
                const next = { ...mapping }
                if (e.target.value) next[name] = e.target.value
                else delete next[name]
                if (name === 'channel') { fix(''); link({}) }
                map(next)
                validate(false)
              }}>
                <option value="">{name === 'channel' && channel ? '고정 채널 사용' : '자동 찾기'}</option>
                {result.columns.map(c => <option key={c}>{c}</option>)}
              </select>
            </label>)}
        </div>
        {!!result.unmapped.length && <p>직전 미리보기에서 쓰지 않은 열 · {result.unmapped.join(', ')}</p>}
      </fieldset>}
      {kind === 'performance' && !!file && <div className="hv-fields">
        <label>고정 채널 (모든 줄)<select disabled={busy} value={channel} onChange={e => {
          const next = { ...mapping }
          if (e.target.value) delete next.channel
          map(next)
          fix(e.target.value)
          link({})
          validate(false)
        }}><option value="">파일 또는 프리셋 따르기</option>{options}</select></label>
        {[...unknown].map(key => <label key={key}>{key} 연결
          <select disabled={busy} value={Object.hasOwn(aliases, key) ? aliases[key] : ''} onChange={e => {
            link({ ...aliases, [key]: e.target.value })
            validate(false)
          }}><option value="">채널 선택</option>{options}</select>
        </label>)}
      </div>}
      {result && valid && <>
        <Warnings items={result.warnings} />
        {!!result.rounded_cells.length && <details><summary>반올림한 칸 보기 (최대 100칸)</summary>
          {result.rounded_cells.map((x, i) => <p key={i}>{x.line}줄 · {names[x.column]} · {x.from} → {x.to}</p>)}
        </details>}
        <div className="hv-scroll" tabIndex={0}>
          <table aria-label="가져올 내용"><thead><tr>{columns[kind].map(c => <th scope="col" key={c.name}>{names[c.name]}</th>)}</tr></thead>
            <tbody>{result.preview.map((row, i) => <tr key={i}>{columns[kind].map(({ name }) => {
              const value = row[name]
              return <td key={name} className={typeof value === 'number' ? 'hv-number' : undefined}>
                {name === 'channel' ? channels[String(value)]?.label : ['group', 'period'].includes(name) ? names[String(value)] : value ?? '—'}
              </td>
            })}</tr>)}</tbody>
          </table>
        </div>
      </>}
      <Issues error={error} />
      <div className="hv-actions">
        <button disabled={busy || !confirmed || !/^[A-Z]{3}$/.test(currency)} onClick={() => void submit(false)}>미리보기</button>
        <button className="hv-primary" disabled={busy || !valid} onClick={() => void submit(true)}>매핑 확인 후 저장</button>
        {busy && <span role="status">파일을 확인하는 중…</span>}
      </div>
    </>}
    {saved && <p role="status">{file?.name} · {result.rows}줄을 저장했습니다. <button onClick={() => show({ id: saved })}>파일 증거 보기</button></p>}
    {!manage && list}
  </div>
}

function FileList({ project, files, channels, expanded }: {
  project: string
  files: Files['imports']
  channels: Channels
  expanded: boolean
}) {
  const { show } = useContext(Sources)
  const choice = useFileChoice(project)
  // 변경 신호로 목록을 다시 읽어도 성과는 파일 선택이 달라질 때만 읽는다.
  const selection = files.map(f => f.evidence_id + ':' + f.excluded).join(',')
  return <div className="hv-stack">
    {choice.notice}
    <ListRows key={selection} project={project} files={files} channels={channels} expanded={expanded}
      action={choice.button} open={id => show({ id })} />
  </div>
}

function ListRows({ project, files, channels, expanded, action, open }: {
  project: string
  files: Files['imports']
  channels: Channels
  expanded: boolean
  action: ReturnType<typeof useFileChoice>['button']
  open: (id: string) => void
}) {
  const needsStatus = files.some(f => f.kind === 'performance' || !f.kind)
  const status = useResource<Performance>(needsStatus ? '/projects/' + project + '/performance' : null, false)
  const times = importTimes(files)
  const excluded = files.filter(f => f.excluded)
  function row(f: Files['imports'][number]) {
    const time = times.get(f.evidence_id)
    const damaged = status.data?.damaged.find(d => d.evidence_id === f.evidence_id)
    const mismatch = status.data?.currency_mismatch.some(d => d.evidence_id === f.evidence_id)
    const summary = f.kind === 'performance' && !damaged && f.summary
    return <div key={f.evidence_id} className="hv-between hv-file-row">
      <div className="hv-stack">
        <button onClick={() => open(f.evidence_id)}>{damaged ? damaged.file_name :
          [kinds[f.kind], f.file_name, f.rows != null && f.rows + '줄', f.currency].filter(Boolean).join(' · ') || '파일 정보 확인 불가'}</button>
        {time && <p className="hv-meta">{time}</p>}
        {summary && <p className="hv-meta">{range(summary)} · {summary.channels.map(id => media(channels, id)).join(', ')}</p>}
        {mismatch && <p>프로젝트와 통화가 달라 쓰지 않습니다.</p>}
        {damaged && <p>파일이 손상되어 쓰지 않습니다. 다시 가져와 주세요.</p>}
      </div>
      {(damaged || f.kind === 'performance') && action(damaged || f, { restore: f.excluded, time })}
    </div>
  }
  return <details open={expanded}>
    <summary>가져온 파일 {files.length}개</summary>
    {!files.length ? <p>아직 가져온 파일이 없습니다.</p> : <>
      {needsStatus && !status.data && <PerformanceWait resource={status} />}
      {(!needsStatus || status.data || status.error) && <>
        {files.filter(f => !f.excluded).map(row)}
        {!!excluded.length && <details>
          <summary>뺀 파일 {excluded.length}개</summary>
          <p className="hv-meta">{kept}</p>
          {excluded.map(row)}
        </details>}
      </>}
    </>}
  </details>
}
