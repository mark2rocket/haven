import { useContext, useState } from 'react'
import { names, type Artifact, type Contract, type Dict, type Run } from './model'
import { Service, useAction, useResource, Wait } from './state'
import { kitPath } from './BrandKit'
import { uploadImage } from './uploads'
import { explain } from './Validation'

export const contentBooks = ['content.plan', 'copy.write', 'creative.brief', 'asset.compose', 'asset.import']
const requirements: Record<string, string[]> = {
  'content.plan': ['strategy_id'], 'copy.write': ['plan_id'], 'creative.brief': ['plan_id', 'copy_id'],
  'asset.compose': ['creative_brief_id'], 'asset.import': []
}
interface Props {
  project: string
  playbook: string
  run?: Run
  initial?: Dict
  done: () => void
  cancel?: () => void
}
export function ContentForm({ project, playbook, run, initial, done, cancel }: Props) {
  const { host } = useContext(Service)
  const action = useAction()
  const compose = playbook === 'asset.compose'
  const importing = playbook === 'asset.import'
  const plan = playbook === 'content.plan'
  const copy = playbook === 'copy.write'
  const prior = run?.args || initial || {}
  const kit = useResource<Contract>(compose ? kitPath(project) : null)
  const catalog = useResource<{ angle_type: string[]; copy_frame: string[] }>(plan || copy ? '/content/catalog' : null, false)
  const artifacts = useResource<{ artifacts: Artifact[] }>(importing ? null : '/projects/' + project + '/artifacts')
  const [files, select] = useState<File[]>([])
  const [folder, toggle] = useState(false)
  if (!importing && !artifacts.data) return <Wait resource={artifacts} />
  if ((plan || copy) && !catalog.data) return <Wait resource={catalog} />
  if (compose && !kit.data && !kit.failure?.project_layer) return <Wait resource={kit} />

  const ready = !compose || !!kit.data?.versions.project
  const fields = requirements[playbook].map(key => {
    const type = key === 'plan_id' ? 'content_plan' : key.slice(0, -3)
    const choices = artifacts.data!.artifacts.filter(x => x.type === type && !x.archived &&
      x.versions.some(v => v.version === x.effective_version && !v.stale && (type !== 'strategy' || v.status === 'approved')))
    return { key, choices }
  })
  const options = plan ? catalog.data?.angle_type : catalog.data?.copy_frame
  const field = plan ? 'angle_type' : 'frame'
  const previous = importing ? prior.source_ids as string[] : prior.source_id ? [prior.source_id] : []
  async function send(data: FormData) {
    const args: Dict = {}
    if (prior.artifact_id) args.artifact_id = prior.artifact_id
    for (const [key, value] of data) {
      if (typeof value === 'string' && value.trim()) args[key] = key === 'count' ? Number(value) : value.trim()
    }
    if (compose || importing) {
      if (files.length > 10) throw Error('한 묶음은 최대 10장입니다.')
      if (previous?.length && files.length && previous.length !== files.length)
        throw Error('기존 묶음과 같은 순서로 ' + previous.length + '장을 선택하세요.')
      const ids = files.length ? [] : previous
      for (const file of files) ids.push(await uploadImage(host, project, file))
      if (importing) args.source_ids = ids
      else args.source_id = ids[0]
    }
    try {
      await host.request(run ? '/runs/' + run.id + '/resume' : '/runs', 'POST',
        run ? { args } : { project, playbook, args })
      done()
    } catch (error) {
      throw Error(explain((error as Error).message))
    }
  }
  return <form className="hv-sheet" onSubmit={e => {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    void action.act(() => send(data))
  }}>
    <h3>{names[playbook]}{prior.artifact_id ? ' · 새 버전' : ''}</h3>
    {!ready && <p role="alert">설정에서 이 프로젝트의 브랜드 키트를 먼저 저장하세요. 저장 후 소재 합성을 시작할 수 있습니다.</p>}
    {fields.map(({ key, choices }) => choices.length ?
      <label key={key}>{names[key]}
        <select name={key} required defaultValue={String(prior[key] || (choices.length === 1 ? choices[0].artifact_id : ''))}>
          <option value="">선택하세요</option>
          {choices.map(x => <option key={x.artifact_id} value={x.artifact_id}>
            {x.title} · v{x.effective_version} · {new Date(x.versions.find(v => v.version === x.effective_version)!.created_at).toLocaleString('ko-KR')}
          </option>)}
        </select>
      </label> : <p key={key}>먼저 {names[key]}{plan ? ' 승인이' : '의 유효 버전이'} 필요합니다.</p>)}
    {options && <label>{names[field]}
      <select name={field} defaultValue={String(prior[field] || '')}>
        <option value="">{plan ? '점수로 선정' : '기본 구조'}</option>
        {options.map(k => <option value={k} key={k}>{names[k]}</option>)}
      </select>
    </label>}
    {copy && <label>카피 변형 수 (1~10개)
      <input name="count" type="number" min="1" max="10" placeholder="기본 2개" defaultValue={run?.args.count as number} />
    </label>}
    {compose || importing ? <>
      <p>{compose ? '브리프에 지정한 1:1 또는 4:5 템플릿마다 한 장씩 합성합니다.' :
        '1080 × 1080 또는 1080 × 1350 이미지 1~10장을 선택하세요.'} PNG·JPEG, 원본당 최대 8MiB입니다.</p>
      {!!previous?.length && <p>기존 원본 {previous.length}장을 유지하거나 같은 순서와 수량으로 교체하세요. 승인된 원본은 유지하세요.</p>}
      {importing && <label className="hv-check">
        <input type="checkbox" checked={folder} onChange={e => { toggle(e.target.checked); select([]) }} />폴더로 선택
      </label>}
      <label>{compose ? '원본 이미지' : '가져올 이미지'}
        <input key={String(folder)} type="file" multiple={importing} required={!previous?.length}
          {...(folder ? { webkitdirectory: '' } : {})} accept="image/png,image/jpeg"
          onChange={e => select(Array.from(e.target.files || []))} />
      </label>
      {files.map((f, i) => <span className="hv-meta" key={i}>{i + 1}. {f.name} · {f.size.toLocaleString()}바이트</span>)}
    </> : <label>요청 사항 (선택)
      <textarea name="request" placeholder="채널과 목적, 강조할 내용을 알려 주세요." defaultValue={String(prior.request || '')} />
    </label>}
    <div className="hv-actions">
      <button className="hv-primary" disabled={action.busy || !ready || fields.some(f => !f.choices.length)}>
        {action.busy ? '처리 중…' : run ? '입력을 고쳐 재개' : '실행 시작'}
      </button>
      <button type="button" onClick={cancel || done} disabled={action.busy}>닫기</button>
    </div>
    {action.feedback}
  </form>
}
