import { useContext, useEffect, useRef } from 'react'
import type { Evidence, Source } from './Research'
import { Service, useAction, useResource, Wait } from './state'
import type { Enums } from './enums'
import { Warnings, useVocab } from './Validation'
import { connectorStates, names, type Dict, type Violation } from './model'
import { SavedTables } from './PerformanceTables'
import { range, type RecordData } from './performance'
import { excerpt } from './quote'

const browsers = { aside: 'Aside 브라우저', ego: 'ego 브라우저', builtin: '내장 브라우저' }
function fallbackReason(reason: string) {
  const labels = {
    builtin_chromium: browsers.builtin,
    aside_browser: browsers.aside,
    ego_browser: browsers.ego
  }
  return reason
    .replace(
      /^(builtin_chromium|aside_browser|ego_browser): /,
      (_, key: keyof typeof labels) => labels[key] + ': '
    )
    .replace(
      /: (connected|disconnected|needs_setup|error)$/,
      (_, key: keyof typeof connectorStates) => ': ' + connectorStates[key]
    )
}

interface Snapshot extends Evidence {
  captured_at: string
  source_type: Enums['evidence_source_type']
  via: Enums['evidence_via'] | null
  sensitive: boolean
  intact: boolean
  text: string | null
  meta: {
    final_url?: string; fallback?: string; error?: string
    import?: { file_name: string; rows: number; currency: string }
  }
  project_id: string
  calc: (RecordData & { calculator_version: string }) | {
    calculator_id: string
    calculator_version: string
    channel: string
    input_evidence_id: string
    params: Record<string, number>
    output: Dict
  } | null
  cited_by: { quote: string }[]
}
function Calculation({ record, project }: { record: NonNullable<Snapshot['calc']>; project: string }) {
  const vocabulary = useVocab(project)
  if ('files' in record) return <>
    <h3>계산 기록 · 성과 요약 v{record.calculator_version}</h3>
    <p>{range(record.period)}</p>
    <SavedTables data={record} project={project} />
  </>
  const { calculator_id, calculator_version, channel, input_evidence_id, params, output } = record
  const entries = Object.entries(params)
  return <>
    <h3>계산 기록 · {names[calculator_id]} v{calculator_version}</h3>
    <p>채널 · {vocabulary.data?.effective.channels[channel]?.label || channel}</p>
    <InputFile id={input_evidence_id} />
    <h3>계산 입력</h3>
    {entries.length ? entries.map(([key, v]) => <p key={key}>{names[key]} · {v}</p>) :
      <p>기본 설정 사용</p>}
    <h3>계산 결과</h3>
    <Warnings items={output.warnings as unknown as Violation[]} compact />
    {Object.entries(output).map(([key, v]) => {
      if (key === 'warnings' || !names[key]) return null
      const text = typeof v === 'boolean' ? (v ? '유의함' : '유의하지 않음') :
        v == null ? '—' : typeof v === 'object' ?
          Object.entries(v).map(([k, n]) => names[k] + ' ' + n).join(' · ') : String(v)
      return <div key={key} className="hv-between">
        <span>{names[key]}</span><span className="hv-number">{text}</span>
      </div>
    })}
  </>
}

function InputFile({ id }: { id: string }) {
  const source = useResource<Snapshot>('/evidence/' + encodeURIComponent(id))
  if (!source.data) return <Wait resource={source} />
  const file = source.data.meta.import
  return !source.data.intact || !file ? <p role="alert">입력 파일을 확인할 수 없습니다.</p> :
    <p>입력 파일 · {file.file_name} · {file.rows}줄 · {file.currency}</p>
}

function external(value: string) {
  try {
    const url = new URL(value)
    if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) return url.href
  } catch {
    return
  }
}
function Excerpt({ text, quote }: { text: string; quote: string }) {
  const rules = useResource<{ effective: { match: { normalize: string[] } } }>(
    quote ? '/contracts/evidence_rules' : null,
    false
  )
  if (quote && !rules.data) return <Wait resource={rules} />
  const found = rules.data && excerpt(text, quote, rules.data.effective.match.normalize)
  if (!found)
    return (
      <>
        {quote && <p>저장한 글에서 인용구를 찾지 못했습니다.</p>}
        <p>{text}</p>
      </>
    )
  const { before, match, after } = found
  return (
    <>
      <p>
        {before.length > 120 ? '…' : ''}
        {before.slice(-120)}
        <mark>{match}</mark>
        {after.slice(0, 120)}
        {after.length > 120 ? '…' : ''}
      </p>
      <details>
        <summary>저장한 글 전체</summary>
        <p className="hv-prose">{text}</p>
      </details>
    </>
  )
}
export function EvidencePanel({ source, close }: { source: Source; close: () => void }) {
  const { host, labels } = useContext(Service),
    a = useAction()
  const ref = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    ref.current?.focus()
  }, [source])
  const path = '/evidence/' + encodeURIComponent(source.id)
  const result = useResource<Snapshot>(source.calculation ? null : path),
    e = result.data
  // 설치 때 동봉한 글만 수집 브라우저가 없다(부록 A). 샘플 안에서도 이후에 웹을 읽을 수 있다.
  const bundled = e?.project_id === 'sample' && e.source_type === 'web_url' && e.via === null
  const link = e && !bundled && external(e.meta.final_url || e.source_uri)
  return (
    <aside
      role="region"
      aria-label="증거 상세"
      className="hv-panel"
      onKeyDown={(ev) => {
        if (ev.key === 'Escape') close()
      }}
    >
      <div className="hv-section">
        <div className="hv-between">
          <h2 tabIndex={-1} ref={ref}>
            증거 상세
          </h2>
          <button onClick={close}>증거 닫기</button>
        </div>
        {source.calculation || (!e ? (
          <Wait resource={result} />
        ) : (
          <>
            {e.source_type === 'local_file' || e.source_type === 'calc' ? (
              <>
                <p className="hv-meta">{new Date(e.captured_at).toLocaleString('ko-KR')}</p>
                {!e.intact ? <p role="alert">⚠ 저장한 뒤 파일이 바뀌어 확인할 수 없습니다.</p> :
                  <>
                    <strong>{labels[e.level]}</strong>
                    {e.meta.import && <>
                      <h3>가져온 파일 · {e.meta.import.file_name}</h3>
                      <p>{e.meta.import.rows}줄 · {e.meta.import.currency}</p>
                    </>}
                    {e.calc && <Calculation record={e.calc} project={e.project_id} />}
                  </>}
              </>
            ) : <>
              <h3>{e.title || '제목 없음'}</h3>
              {!bundled && <span>{e.source_uri}</span>}
              <p className="hv-meta">
                {e.via && `${browsers[e.via]} · `}{new Date(e.captured_at).toLocaleString('ko-KR')}
              </p>
              {e.meta.fallback && <p>대체 브라우저 사용 · {fallbackReason(e.meta.fallback)}</p>}
              {e.sensitive && <strong>민감 자료 · 로그인 세션 사용</strong>}
              {e.meta.error && <p role="alert">{e.meta.error}</p>}
              {!e.intact ? (
                <p role="alert">⚠ 저장한 뒤 파일이 바뀌어 확인할 수 없습니다.</p>
              ) : (
                <strong>
                  {e.level === 'L3' ? '✓ ' : e.level === 'L2' ? '● ' : '○ '}
                  {labels[e.level]}
                </strong>
              )}
              <p className="hv-meta">{bundled
                ? '원문 대조는 인용구가 동봉한 샘플 글과 일치한다는 뜻입니다. 수치와 설문 응답은 가정이며 확실성이 낮습니다.'
                : '외부 페이지에서 수집한 글입니다. 출처와 문맥을 확인하세요.'}</p>
              {e.text ? (
                <Excerpt text={e.text} quote={source.quote || e.cited_by[0]?.quote || ''} />
              ) : (
                <p>저장된 글이 없습니다.</p>
              )}
              <div className="hv-actions">
                {e.level !== 'L3' && (
                  <button
                    disabled={!e.intact || !e.text || a.busy}
                    onClick={() =>
                      void a.act(() => host.request(path + '/confirm', 'POST'), '사람 확인으로 기록했습니다.')
                    }
                  >
                    확인함
                  </button>
                )}
                {link && (
                  <a href={link} target="_blank" rel="noopener noreferrer">
                    원문 열기 ↗
                  </a>
                )}
              </div>
              {a.feedback}
            </>}
          </>
        ))}
      </div>
    </aside>
  )
}
