import { useContext, useState } from 'react'
import { Service, useResource, useAction, Wait } from './state'
import { uploadImage } from './uploads'
import schema from '../../plugin/haven_marketing/contracts/schemas/brand_kit.schema.json'
import initial from '../../plugin/haven_marketing/contracts/defaults/brand_kit.json'

type Kit = Omit<typeof initial, 'logo'> & { logo: { placement: string; file?: string } }
const positions: Record<string, string> = {
  top_left: '왼쪽 위', top_right: '오른쪽 위', bottom_left: '왼쪽 아래', bottom_right: '오른쪽 아래'
}
const colors = { primary: '주색', secondary: '보조색', background: '배경', text: '글자' }
const sides = { top_pct: '위', right_pct: '오른쪽', bottom_pct: '아래', left_pct: '왼쪽' }
const fonts = schema.properties.fonts.properties.heading.enum.filter(f => f !== null)

export const kitPath = (project: string) => '/contracts/brand_kit?project=' + project

export function BrandKit({ project }: { project: string }) {
  const path = kitPath(project)
  const resource = useResource<{ effective: Kit; versions: { project: number | null } }>(path, false)
  const old = resource.failure?.status === 422 && resource.failure.project_layer as Partial<Kit>
  const [notice, setNotice] = useState('')
  if (!resource.data && !old) return <Wait resource={resource} />
  const version = old ? old.version : resource.data?.versions.project
  const kit = old ? { ...initial, ...old, logo: { placement: old.logo?.placement || initial.logo.placement } }
    : resource.data!.effective
  return <section className="hv-section" onChange={() => setNotice('')}>
    <h2>브랜드 키트 · 이 프로젝트 {version ? 'v' + version : ''}</h2>
    {!version && <p>키트를 저장해야 소재 합성을 시작할 수 있습니다.</p>}
    {old && <p role="alert">이전 키트의 로고를 다시 올리거나 생략하세요. 지원하지 않는 글꼴은 기본 글꼴로 바뀝니다.</p>}
    {notice && <p role="status">{notice}</p>}
    <KitForm key={version} kit={kit} project={project} version={version} saved={() => {
      resource.retry()
      setNotice('이 프로젝트에 브랜드 키트를 저장했습니다.')
    }} />
  </section>
}

function KitForm({ kit, project, version, saved }: {
  kit: Kit; project: string; version?: number | null; saved: () => void
}) {
  const { host } = useContext(Service)
  const a = useAction()
  const [examples, set] = useState(kit.reference_examples)
  const [file, choose] = useState<File>()
  const [remove, clear] = useState(false)
  return <form className="hv-sheet" onSubmit={e => {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    const text = (key: string) => String(data.get(key) ?? '')
    const words = text('banned_words').split('\n').map(x => x.trim()).filter(Boolean)
    void a.act(async () => {
      if (new Set(words).size !== words.length) throw Error('중복된 금지어를 지워 주세요.')
      const logo = file ? await uploadImage(host, project, file) : !remove && kit.logo.file
      const content = {
        logo: { placement: text('placement'), ...(logo ? { file: logo } : {}) },
        fonts: { heading: text('heading'), body: text('body') },
        colors: Object.fromEntries(Object.keys(colors).map(k => [k, text(k)])),
        safe_zone: Object.fromEntries(Object.keys(sides).map(k => [k, Number(text(k))])),
        tone_rules: text('tone_rules').split('\n').filter(Boolean),
        banned_words: words,
        reference_examples: examples
      }
      await host.request(kitPath(project), 'PUT', { content, ...(version && { expected_version: version }) })
      saved()
    })
  }}>
    <fieldset className="hv-fields">
      <legend>로고</legend>
      <label>로고 파일 (선택)
        <input type="file" accept="image/png,image/jpeg" onChange={e => choose(e.target.files?.[0])} />
      </label>
      <label>배치
        <select name="placement" defaultValue={kit.logo.placement}>
          {Object.entries(positions).map(([k, title]) => <option key={k} value={k}>{title}</option>)}
        </select>
      </label>
      {kit.logo.file && !file && <label className="hv-check">
        <input type="checkbox" checked={remove} onChange={e => clear(e.target.checked)} />기존 로고 제거
      </label>}
    </fieldset>
    <fieldset className="hv-fields">
      <legend>글꼴</legend>
      {(['heading', 'body'] as const).map(k => <label key={k}>{k === 'heading' ? '제목' : '본문'}
        <select name={k} defaultValue={fonts.includes(kit.fonts?.[k]) ? kit.fonts[k] : 'default'}>
          {fonts.map(f => <option value={f} key={f}>{f === 'default' ? '기본 글꼴' : f}</option>)}
        </select>
      </label>)}
    </fieldset>
    <fieldset className="hv-fields">
      <legend>색</legend>
      {(Object.keys(colors) as (keyof typeof colors)[]).map(k => <label key={k}>{colors[k]}
        <input name={k} required pattern="#[0-9a-fA-F]{6}" defaultValue={kit.colors?.[k] ?? initial.colors[k]} />
      </label>)}
    </fieldset>
    <fieldset className="hv-fields">
      <legend>안전 영역 (%)</legend>
      {(Object.keys(sides) as (keyof typeof sides)[]).map(k => <label key={k}>{sides[k]}
        <input name={k} type="number" required min="0" max="50" defaultValue={kit.safe_zone?.[k] ?? initial.safe_zone[k]} />
      </label>)}
    </fieldset>
    <div className="hv-fields">
      <label>톤 규칙 (자유롭게 작성)
        <textarea name="tone_rules" defaultValue={kit.tone_rules.join('\n')} />
      </label>
      <label>금지어 (한 줄에 하나)
        <textarea name="banned_words" defaultValue={kit.banned_words.join('\n')} />
      </label>
    </div>
    <fieldset>
      <legend>참고 예시</legend>
      {examples.map((example, i) => <div className="hv-fields" key={i}>
        {(['text', 'note'] as const).map(k => <label key={k}>{k === 'text' ? '문구' : '설명'} {i + 1}
          <input required={k === 'text'} value={example[k] ?? ''} onChange={e =>
            set(examples.map((x, j) => i === j ? { ...x, [k]: e.target.value } : x))} />
        </label>)}
        <button type="button" onClick={() => set(examples.filter(x => x !== example))}>예시 {i + 1} 삭제</button>
      </div>)}
      <button type="button" onClick={() => set([...examples, { text: '', note: '' }])}>예시 추가</button>
    </fieldset>
    <div className="hv-actions">
      <button className="hv-primary" disabled={a.busy}>브랜드 키트 저장</button>
    </div>
    {a.feedback}
  </form>
}
