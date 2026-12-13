import { useContext, useEffect, useState } from 'react'
import type { Enums } from './enums'
import { names, versionPath, type Artifact, type Detail, type Dict, type Version } from './model'
import { Service, useResource, Wait } from './state'

export interface Asset extends Version {
  artifact_id: string
  origin_kind: Enums['origin_kind']
  image_url: string
  archived: boolean
  data: {
    creative_code: string
    brief_id: string | null
    plan_id: string | null
    creative_brief_id: string | null
    hypothesis_id: string | null
    copy_id: string | null
    template_id: string | null
    qa: { width: number; height: number; bytes: number; ok: boolean; manual_review: boolean }
  }
}
type Open = (id: string, n: number) => void
export function useAssets(project?: string) {
  return useResource<{ assets: Asset[] }>(project ? '/projects/' + project + '/assets' : null)
}
export function available(asset: Asset) {
  return asset.effective && asset.status === 'approved' && !asset.stale && !asset.archived
}

function ImageFile({ asset, project }: { asset: Asset; project: string }) {
  const { host } = useContext(Service)
  const [url, set] = useState('')
  const [error, fail] = useState('')
  const [attempt, retry] = useState(0)
  const { artifact_id, version, image_url } = asset
  useEffect(() => {
    // 인증된 두 호스트 모두 현재 프로젝트·버전에 해당하는 서버 경로만 읽는다.
    if (!/^[a-z0-9][a-z0-9_-]*$/.test(artifact_id) || asset.data.creative_code !== artifact_id ||
        image_url !== '/projects/' + project + '/assets/' + artifact_id + '/versions/' + version + '/image') {
      fail('이 소재의 이미지 경로를 확인할 수 없습니다.')
      return
    }
    let active = true
    let local: string
    set('')
    fail('')
    host.request<ArrayBuffer>(image_url, 'GET', undefined, true).then(bytes => {
      if (!active) return
      local = URL.createObjectURL(new Blob([bytes], { type: 'image/png' }))
      set(local)
    }).catch(e => { if (active) fail(e.message) })
    return () => {
      active = false
      if (local) URL.revokeObjectURL(local)
    }
  }, [host, image_url, project, version, artifact_id, asset.data.creative_code, attempt])
  if (error) return <div role="alert">{error} <button onClick={() => retry(attempt + 1)}>다시 시도</button></div>
  return url ? <img src={url} className="hv-preview" alt={artifact_id + ' 시안 v' + version}
    onError={() => fail('이미지를 표시하지 못했습니다.')} /> : <span role="status">이미지 불러오는 중…</span>
}

export function AssetPreview({ asset, project }: { asset: Asset; project: string }) {
  const { labels } = useContext(Service)
  const { qa, template_id } = asset.data
  const ratio = qa.width === qa.height ? '1:1' : '4:5'
  return <div className="hv-stack">
    <div className="hv-between">
      <strong>{asset.artifact_id} · v{asset.version}</strong>
      <span className="hv-chip">{labels[asset.status]}{asset.archived && ' · 보관'}{asset.stale && ' · 근거 낡음'}</span>
    </div>
    <span className="hv-meta">{asset.origin_kind === 'imported' ? '가져옴' : '합성'} · {template_id ? names[template_id] : ratio}</span>
    <ImageFile key={asset.image_url} asset={asset} project={project} />
    <span className="hv-meta">{asset.artifact_id}-v{asset.version}.png · {qa.width} × {qa.height} · {qa.bytes.toLocaleString()}바이트</span>
  </div>
}

export function VersionComparison({ versions, asset, project }: { versions: Asset[]; asset: Asset; project: string }) {
  const others = versions.filter(v => v.artifact_id === asset.artifact_id && v.version !== asset.version)
  const [selected, set] = useState<number>()
  const previous = others.find(x => x.version === selected) || others.at(-1)
  if (!previous) return null
  return <div className="hv-section">
    <label>비교할 버전
      <select value={previous.version} onChange={e => set(Number(e.target.value))}>
        {others.map(v => <option key={v.version} value={v.version}>v{v.version}</option>)}
      </select>
    </label>
    <div className="hv-pair">{[previous, asset].map(v =>
      <AssetPreview key={v.version} asset={v} project={project} />)}</div>
  </div>
}

interface HubProps {
  project: string
  open: Open
  track: (asset: Asset) => void
  start: (book: string) => void
}

export function AssetHub({ project, open, track, start }: HubProps) {
  const { labels } = useContext(Service)
  const assets = useAssets(project)
  const [table, setTable] = useState(false)
  const [archived, includeArchived] = useState(false)
  const [chosen, choose] = useState<string[]>([])
  const [mode, compare] = useState('')
  if (!assets.data) return <Wait resource={assets} />
  const all = assets.data.assets.filter(v => archived || !v.archived)
  const latest = new Map<string, Asset>()
  for (const v of all) if ((latest.get(v.artifact_id)?.version || 0) < v.version) latest.set(v.artifact_id, v)
  const rows = Array.from(latest.values())
  const selected = rows.filter(x => chosen.includes(x.image_url))
  const comparing = rows.find(x => x.image_url === mode)
  function controls(v: Asset) {
    const id = v.image_url
    return <div className="hv-actions">
      <label className="hv-check">
        <input type="checkbox" checked={chosen.includes(id)} aria-label={v.artifact_id + ' 비교 선택'}
          onChange={e => choose(e.target.checked ? [...chosen, id] : chosen.filter(c => c !== id))} />선택
      </label>
      <button onClick={() => open(v.artifact_id, v.version)}>상세</button>
      {v.version > 1 && <button onClick={() => compare(id)}>버전 비교</button>}
      {available(v) && <button onClick={() => track(v)}>추적 표 연결</button>}
    </div>
  }
  return <section aria-label="소재 허브" className="hv-section">
    <div className="hv-between">
      <h2>소재 허브 · {rows.length}개</h2>
      <div className="hv-actions">
        <button onClick={() => start('asset.compose')}>소재 합성</button>
        <button onClick={() => start('asset.import')}>소재 가져오기</button>
      </div>
    </div>
    {assets.data.assets.some(v => v.archived) && <label className="hv-check">
      <input type="checkbox" checked={archived} onChange={e => includeArchived(e.target.checked)} />보관 소재 포함
    </label>}
    {!rows.length ? <p className="hv-empty">완성한 소재를 가져오거나 브랜드 키트와 소재 브리프로 합성하세요.</p> :
      comparing || (mode === 'side' && selected.length >= 2) ? <>
        <div className="hv-between">
          <h3>{comparing ? '버전 비교' : '나란히 보기'}</h3>
          <button autoFocus onClick={() => compare('')}>비교 닫기</button>
        </div>
        {comparing ? <VersionComparison versions={all} asset={comparing} project={project} /> :
          <div className="hv-pair">{selected.map(x => <AssetPreview key={x.image_url} asset={x} project={project} />)}</div>}
      </> : <>
        <div className="hv-actions">
          <button aria-pressed={!table} onClick={() => setTable(false)}>격자</button>
          <button aria-pressed={table} onClick={() => setTable(true)}>표</button>
          <button disabled={selected.length < 2} onClick={() => compare('side')}>나란히 보기</button>
          <span className="hv-meta">{selected.length}개 선택 · 두 개 이상 선택하세요.</span>
        </div>
        {table ? <div className="hv-scroll" tabIndex={0}>
          <table aria-label="소재 목록">
            <thead><tr>{['소재 코드', '제작 방식', '규격', '상태', '작업'].map(k => <th scope="col" key={k}>{k}</th>)}</tr></thead>
            <tbody>{rows.map(v => <tr key={v.artifact_id}>
              <th scope="row">{v.artifact_id} · v{v.version}</th>
              <td>{v.origin_kind === 'imported' ? '가져옴' : '합성'}</td>
              <td className="hv-number">{v.data.qa.width} × {v.data.qa.height}</td>
              <td>{labels[v.status]}{v.archived && ' · 보관'}{v.stale && ' · 근거 낡음'}</td><td>{controls(v)}</td>
            </tr>)}</tbody>
          </table>
        </div> : <div className="hv-gallery">{rows.map(v => <section key={v.image_url} className="hv-sheet">
          <AssetPreview asset={v} project={project} />{controls(v)}
        </section>)}</div>}
      </>}
  </section>
}

function TrackingRows({ table, code, open }: { table: Artifact; code: string; open: Open }) {
  const n = table.effective_version || table.versions.at(-1)!.version
  const result = useResource<Detail>(versionPath(table.artifact_id, n))
  if (!result.data) return <Wait resource={result} />
  return (result.data.data.rows as Dict[]).map((r, i) => r.creative_code === code &&
    <button key={i} onClick={() => open(table.artifact_id, n)}>
      {names[table.type]} v{n} · {i + 1}행 · {String(r.name || r.final_url)}
    </button>)
}

export function AssetDetail({ detail, list, open, track }: {
  detail: Detail; list: Artifact[]; open: Open; track: HubProps['track']
}) {
  const project = detail.project_id
  const assets = useAssets(project)
  const [compare, set] = useState(false)
  if (!assets.data) return <Wait resource={assets} />
  const asset = assets.data.assets.find(x => x.artifact_id === detail.artifact_id && x.version === detail.version)
  if (!asset) return <p role="alert">이 버전의 소재가 없습니다.</p>
  const { data } = asset
  return <>
    <div className="hv-actions">
      {assets.data.assets.some(v => v.artifact_id === asset.artifact_id && v.version !== asset.version) &&
        <button aria-expanded={compare} onClick={() => set(!compare)}>{compare ? '비교 닫기' : '버전 비교'}</button>}
      {available(asset) && <button className="hv-primary" onClick={() => track(asset)}>추적 표 연결</button>}
    </div>
    {compare ? <VersionComparison versions={assets.data.assets} asset={asset} project={project} /> :
      <AssetPreview asset={asset} project={project} />}
    <p>이미지 {data.qa.ok ? '검사 통과' : '확인 필요'} · 사진 속 문구와 로고 위치는 직접 확인하세요.</p>
    {data.hypothesis_id && <p>가설 · {data.hypothesis_id}</p>}
    <div className="hv-actions">
      {list.filter(x => !x.archived && x.effective_version &&
        [data.brief_id, data.plan_id, data.copy_id, data.creative_brief_id].includes(x.artifact_id)).map(x =>
        <button key={x.artifact_id} onClick={() => open(x.artifact_id, x.effective_version!)}>
          {names[x.type]} · 현재 v{x.effective_version}
        </button>)}
    </div>
    {list.filter(x => !x.archived && ['naming_table', 'utm_table'].includes(x.type)).map(x =>
      <TrackingRows key={x.artifact_id} table={x} code={asset.artifact_id} open={open} />)}
  </>
}
