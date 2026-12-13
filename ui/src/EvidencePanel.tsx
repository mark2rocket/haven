import { useContext, useEffect, useRef } from 'react'
import type { Evidence, Source } from './Research'
import { Service, useAction, useResource, Wait } from './state'
import type { Enums } from './enums'
import { connectorStates } from './model'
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
  via: Enums['evidence_via']
  sensitive: boolean
  intact: boolean
  text: string | null
  meta: { final_url?: string; fallback?: string; error?: string }
  cited_by: { quote: string }[]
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
  const result = useResource<Snapshot>(path),
    e = result.data
  const link = e && external(e.meta.final_url || e.source_uri)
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
        {!e ? (
          <Wait resource={result} />
        ) : (
          <>
            <h3>{e.title || '제목 없음'}</h3>
            <span>{e.source_uri}</span>
            <p className="hv-meta">
              {browsers[e.via]} · {new Date(e.captured_at).toLocaleString('ko-KR')}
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
            <p className="hv-meta">외부 페이지에서 수집한 글입니다. 출처와 문맥을 확인하세요.</p>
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
          </>
        )}
      </div>
    </aside>
  )
}
