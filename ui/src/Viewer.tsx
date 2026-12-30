import { AssetDetail, type Asset } from './Assets'
import { Content } from './Content'
import { PerformanceSummary } from './PerformanceTables'
import { Lift } from './Lift'
import { MediaPlan } from './MediaPlan'
import { Strategy } from './Strategy'
import { BasicChecks, resultStatus, TaskBody } from './TaskResult'
import { Research } from './Research'
import { ResultReview } from './Review'
import { useContext, useEffect, useRef, useState } from 'react'
import { Service, useResource, useAction, Wait } from './state'
import { display, staleReason, names, versionPath } from './model'
import type { Artifact, Detail, Dict, Labels, Version } from './model'

// 승인한 것이 사람이 아니라 샘플을 넣은 설치 절차면 그렇게 적는다(부록 C.3).
const approver = (v: Pick<Version, 'approved_by'>, labels: Labels) => (v.approved_by === 'system' ? ' · ' + labels.sample : '')
const versionLabel = (type?: Artifact['type']) => type === 'custom_result' ? '판' : '버전'

export function ArtifactList({ list, open }: { list: Artifact[]; open: (id: string, n: number) => void }) {
  const { labels } = useContext(Service)
  const [type, setType] = useState(''),
    [status, setStatus] = useState(''),
    [stale, setStale] = useState(false)
  const all = list.filter((x) => !x.archived)
  const rows = all
    .filter((x) => !type || x.type === type)
    .flatMap((x) => {
      const v = x.versions.filter((v) => (!status || v.status === status) && (!stale || v.stale)).at(-1)
      return v ? [{ x, v }] : []
    })
  return (
    <section className="hv-section">
      <div className="hv-actions">
        <label>
          유형
          <select value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">모든 유형</option>
            {Array.from(new Set(all.map((x) => x.type))).map((t) => (
              <option key={t} value={t}>
                {names[t] || '산출물'}
              </option>
            ))}
          </select>
        </label>
        <label>
          상태
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">모든 상태</option>
            {Array.from(new Set(all.flatMap((x) => x.versions.map((v) => v.status)))).map((s) => (
              <option key={s} value={s}>
                {s === 'checked' && (type === 'custom_result' || (!type && all.some(a => a.basic_checks_only)))
                  ? '검사 단계 완료' : labels[s]}
              </option>
            ))}
          </select>
        </label>
        <label className="hv-check">
          <input type="checkbox" checked={stale} onChange={(e) => setStale(e.target.checked)} />
          근거 낡음만
        </label>
      </div>
      {rows.map(({ x, v }) => (
        <button className="hv-between" key={x.artifact_id} onClick={() => open(x.artifact_id, v.version)}>
          <strong>{v.task_name || x.title}</strong>
          <BasicChecks item={v} />
          <span>
            v{v.version} · {resultStatus(labels, v.status, v)}
            {approver(v, labels)}
            {v.effective ? ' · 유효 ' + versionLabel(x.type) : ''}
            {v.stale ? ' · ' + labels.stale : ''}
          </span>
        </button>
      ))}
      {!rows.length && <p className="hv-empty">표시할 산출물이 없습니다.</p>}
    </section>
  )
}
export function Table({ detail }: { detail: Detail }) {
  const rows = (detail.data.rows || []) as Dict[]
  const naming = detail.type === 'naming_table'
  const keys = naming
    ? Array.from(
        new Set([
          'level',
          'name',
          ...Array.from(new Set(rows.flatMap((r) => Object.keys(r.tokens as Dict)))).filter(k => k !== 'creative_code').sort(),
          'creative_code'
        ])
      )
    : [
        'landing_url',
        'utm_source',
        'utm_medium',
        'utm_campaign',
        'utm_content',
        'utm_term',
        'final_url',
        'creative_code'
      ]
  return rows.length ? (
    <div className="hv-scroll hv-tracking" role="region" tabIndex={0} aria-label="추적 표 스크롤">
      <table>
        <caption>
          {names[detail.type]} · {rows.length}행
        </caption>
        <thead>
          <tr>
            {keys.map((k) => (
              <th scope="col" key={k}>
                {names[k] || k}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {keys.map((k) => {
                const value = r[k] ?? (r.tokens as Dict)?.[k]
                return (
                  <td
                    key={k}
                    data-url={k === 'landing_url' || k === 'final_url' || undefined}
                    className={typeof value === 'number' ? 'hv-number' : undefined}
                  >
                    {display(value, k)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <p className="hv-empty">표에 행이 없습니다.</p>
  )
}
export function Viewer({
  showApproval,
  project,
  home,
  track,
  id,
  n,
  list,
  select,
  open,
  close,
  converse,
  expand,
  wide = false
}: {
  showApproval?: () => void
  project: string
  home: () => void
  track: (asset: Asset) => void
  converse: () => void
  expand?: () => void
  wide?: boolean
  id: string
  n: number
  list: Artifact[]
  open: (id: string, n: number) => void
  select: (n: number) => void
  close: () => void
}) {
  const { host, labels, refresh, agents, runs, nonGate } = useContext(Service),
    a = useAction()
  const item = list.find((x) => x.artifact_id === id)
  const scope = item?.type === 'asset' || !item ? '?project=' + project : ''
  const path = versionPath(id, n)
  const result = useResource<Detail>(path + scope),
    detail = result.data
  const heading = useRef<HTMLHeadingElement>(null),
    [readError, setReadError] = useState('')
  const run = runs?.find(r => r.id === detail?.run_id)
  const owner = agents?.find(a => a.id === run?.agent)
  const unread = detail?.read_at === null
  const unit = versionLabel(detail?.type)
  useEffect(() => {
    heading.current?.focus()
  }, [id])
  useEffect(() => {
    if (!unread) return
    let active = true
    host.request(path + '/read' + scope, 'POST').then(refresh, (e) => {
      if (active) setReadError(e.message)
    })
    return () => {
      active = false
    }
  }, [host, path, scope, unread, refresh])
  async function download(format: string) {
    if (!detail) return
    const exports = '/projects/' + detail.project_id + '/exports'
    const { file } = await host.request<{ file: string }>(exports, 'POST', { artifact_id: id, version: n, format })
    const buffer = await host.request<ArrayBuffer>(
      exports + '/' + encodeURIComponent(file),
      'GET',
      undefined,
      true
    )
    const url = URL.createObjectURL(new Blob([buffer], { type: format === 'csv' ? 'text/csv' : 'text/html' }))
    const link = document.createElement('a')
    link.href = url
    link.download = detail.basic_checks_only || detail.type === 'performance_summary'
      ? (detail.task_name || detail.title).replace(/[\\/:*?"<>|]/g, ' ') + ' v' + n + '.html' : file
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  }
  return (
    <aside
      className={wide ? 'hv-sheet' : 'hv-panel'}
      role="region"
      aria-label="산출물 상세"
      onKeyDown={(e) => {
        if (e.key === 'Escape') close()
      }}
    >
      <div className="hv-stack">
        <div className="hv-between">
          <h2 ref={heading} tabIndex={-1}>
            산출물 상세
          </h2>
          {expand && <button onClick={expand}>넓게 보기</button>}
          <button onClick={close}>닫기</button>
        </div>
        {!detail ? (
          <Wait resource={result} />
        ) : (
          <>
            {detail.type === 'custom_result' ? <>
              <div className="hv-between">
                <h3>{detail.task_name || detail.title} v{detail.version}</h3>
                <BasicChecks item={detail} />
              </div>
              <p className="hv-lock">Haven이 내용·숫자·출처를 검증하지 않은 결과입니다. 틀의 항목이 채워졌는지와 출처가 실제로 연 페이지인지만 확인했습니다.</p>
            </> : <h3>{detail.title}{detail.type === 'performance_summary' && ' · v' + detail.version}</h3>}
            {owner && <span className="hv-meta">담당 · {owner.name}</span>}
            <label>
              {unit}
              <select value={n} onChange={(e) => select(Number(e.target.value))}>
                {item?.versions.map((v) => (
                  <option key={v.version} value={v.version}>
                    v{v.version} · {resultStatus(labels, v.status, v)}
                    {approver(v, labels)}
                    {v.effective ? ' · 유효 ' + unit : ''}
                    {v.stale ? ' · ' + labels.stale : ''}
                  </option>
                ))}
              </select>
            </label>
            <span>
              {resultStatus(labels, detail.status, detail)}
              {approver(detail, labels)}
              {detail.effective ? ' · 유효 ' + unit : ''}
            </span>
            {showApproval && (detail.status === 'in_review' || detail.status === 'checked') &&
              <button className="hv-primary" onClick={showApproval}>승인 카드로 이동</button>}
            {detail.stale && (
              <p>
                ⚠ {labels.stale} · {detail.stale_reason.map(staleReason).join(' / ')}
              </p>
            )}
            {(detail.basic_checks_only || nonGate?.includes(detail.type)) && <ResultReview detail={detail} />}
            <button onClick={converse}>이 {unit}을 만든 대화</button>
            {detail.type === 'custom_result' ? (
              <>
                <TaskBody detail={detail} />
                <p>승인한 결과는 프로젝트 폴더의 ‘7 내 작업’에 사본으로 저장됩니다. 갱신 상태는 프로젝트 폴더에서 확인하세요.</p>
                <p className="hv-meta">내보내기는 HTML만 가능합니다. 폴더 사본과 HTML에서는 로그인한 페이지의 글이 든 항목 본문을 “로그인 자료를 보호하기 위해 이 글을 가렸습니다.”로 바꿉니다.</p>
                <button disabled={a.busy} onClick={() => void a.act(() => download('html'), '내보냈습니다.')}>HTML 내보내기</button>
              </>
            ) : detail.type === 'asset' ? (
              <AssetDetail key={n} detail={detail} list={list} open={open} track={track} />
            ) : ['content_plan', 'copy', 'creative_brief'].includes(detail.type) ? (
              <Content key={n} detail={detail} home={home} />
            ) : detail.type === 'performance_summary' ? (
              <>
                <PerformanceSummary detail={detail} />
                <button disabled={a.busy} onClick={() => void a.act(() => download('html'), '내보냈습니다.')}>HTML 내보내기</button>
              </>
            ) : detail.type === 'incrementality' ? (
              <Lift key={n} detail={detail} list={list} open={open} />
            ) : detail.type === 'media_plan' ? (
              <MediaPlan key={n} detail={detail} latest={item?.versions.at(-1)?.version} open={open} />
            ) : detail.type === 'strategy' ? (
              <Strategy detail={detail} list={list} />
            ) : detail.type === 'research' ? (
              <Research detail={detail} />
            ) : detail.type === 'brief' ? (
              <dl className="hv-sheet">
                {Object.entries(detail.data)
                  .filter(([k]) => !['schema_version', 'contract_versions', 'playbook_version'].includes(k))
                  .map(([k, v]) => (
                    <div key={k}>
                      <dt>{names[k] || k}</dt>
                      <dd>{display(v)}</dd>
                    </div>
                  ))}
              </dl>
            ) : !['naming_table', 'utm_table'].includes(detail.type) ? (
              <p>이 유형의 상세 보기는 준비 중입니다.</p>
            ) : (
              <>
                <Table detail={detail} />
                <div className="hv-actions">
                  {['csv', 'html'].map((f) => (
                    <button
                      key={f}
                      disabled={a.busy}
                      onClick={() => void a.act(() => download(f), '내보냈습니다.')}
                    >
                      {f.toUpperCase()} 내보내기
                    </button>
                  ))}
                </div>
              </>
            )}
            {readError && (
              <p role="alert">
                {readError}{' '}
                <button
                  onClick={() =>
                    void a.act(async () => {
                      await host.request(path + '/read' + scope, 'POST')
                      setReadError('')
                    })
                  }
                >
                  다시 시도
                </button>
              </p>
            )}
            {a.feedback}
          </>
        )}
      </div>
    </aside>
  )
}
