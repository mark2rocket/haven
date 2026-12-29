import { useState } from 'react'
import { Heading } from './PipelineDetail'
import { ImportForm, type Files } from './Imports'
import { useFileChoice, duplicateNames, importTimes, PerformanceWait } from './PerformanceFiles'
import { MediaTable, PerformanceTable } from './PerformanceTables'
import { Trend } from './Trend'
import { useVocab } from './Validation'
import { useResource, Wait } from './state'
import type { Project } from './model'
import { formatMetric, media, range, type Period, type Performance } from './performance'

type Props = { project: Project; ask: (text: string) => void; close: () => void }

export function Dashboard({ project, close, ask }: Props) {
  const [page, set] = useState<'파일 관리' | '성과 CSV 가져오기'>()
  const [revision, reload] = useState(0)
  const choice = useFileChoice(project.id, () => reload(n => n + 1))
  if (page) return <section className="hv-section">
    <div className="hv-between">
      <h2>{page} · {project.name}</h2>
      <button onClick={() => set(undefined)}>대시보드로 돌아가기</button>
    </div>
    <ImportForm project={project} manage={page === '파일 관리'} />
  </section>
  return <section className="hv-section hv-performance" aria-label="대시보드">
    <Heading text={'대시보드 · ' + project.name} close={close} />
    {choice.notice}
    <Overview key={revision} project={project.id} ask={ask} exclude={choice.button}
      manage={() => set('파일 관리')} upload={() => set('성과 CSV 가져오기')} />
  </section>
}

function Dates({ period, available, apply }: { period: Period; available: Period; apply: (query: string) => void }) {
  const [start, from] = useState(period.date_from)
  const [end, to] = useState(period.date_to)
  const invalid = !start || !end || start > end || start < available.date_from || end > available.date_to
  return <form className="hv-actions hv-dates-form" onSubmit={e => {
    e.preventDefault()
    if (!invalid) apply('?date_from=' + start + '&date_to=' + end)
  }}>
    <label>시작일<input type="date" min={available.date_from} max={available.date_to}
      value={start} required onChange={e => from(e.target.value)} /></label>
    <label>종료일<input type="date" min={available.date_from} max={available.date_to}
      value={end} required onChange={e => to(e.target.value)} /></label>
    <button disabled={invalid || (start === period.date_from && end === period.date_to)}>기간 적용</button>
    <button type="button" onClick={() => {
      from(available.date_from)
      to(available.date_to)
      apply('')
    }}>전체 기간</button>
    {invalid && <p role="alert">{range(available)} 안에서 시작일과 종료일을 순서대로 골라 주세요.</p>}
  </form>
}

function Overview({ project, ask, exclude, manage, upload }: {
  project: string
  ask: Props['ask']
  exclude: ReturnType<typeof useFileChoice>['button']
  manage: () => void
  upload: () => void
}) {
  const [query, apply] = useState('')
  const result = useResource<Performance>('/projects/' + project + '/performance' + query, false)
  const vocab = useVocab(project)
  const data = result.data
  const repeated = duplicateNames(data?.state === 'overlap' ? data.files : [])
  const imports = useResource<Files>(repeated.size ? '/projects/' + project + '/imports' : null, false)
  const times = importTimes(imports.data?.imports ?? [])
  const files = <button onClick={manage}>파일 관리</button>
  if (!data) return <>
    <PerformanceWait resource={result} />
    {result.error && <div className="hv-actions">{files}{query && <button onClick={() => apply('')}>전체 기간</button>}</div>}
  </>
  if (!vocab.data) return <Wait resource={vocab} />
  const { output, currency, available, period, state } = data
  const channels = vocab.data.effective.channels
  const unused = [...data.excluded, ...data.damaged, ...data.currency_mismatch]
  return <>
    {period && available && state !== 'overlap' && <Dates period={period} available={available} apply={apply} />}
    <div className="hv-between">
      <span className="hv-meta">
        {output && <>쓰인 파일 {data.files.length}개 · {data.files.map(f => f.file_name).join(', ')} · </>}
        금액 {currency}
      </span>
      {files}
    </div>
    {!!unused.length && <div className="hv-perf-note">
      {data.excluded.map(f => <p key={f.evidence_id}>{f.file_name} · 뺀 파일입니다. 파일 관리에서 다시 넣을 수 있습니다.</p>)}
      {data.currency_mismatch.map(f => <p key={f.evidence_id}>{f.file_name} · 프로젝트와 통화가 달라 쓰지 않습니다.</p>)}
      {data.damaged.map(f => <p key={f.evidence_id}>{f.file_name} · 파일이 손상되어 쓰지 않습니다. 다시 가져와 주세요.</p>)}
    </div>}
    {state === 'empty' && (available ? <p className="hv-empty">선택한 기간에 성과 자료가 없습니다. 다른 기간을 골라 주세요.</p> :
      <div className="hv-sheet">
        <h2>{unused.length ? '지금 쓸 수 있는 성과 자료가 없습니다.' : '아직 가져온 성과 자료가 없습니다.'}</h2>
        <p>매체에서 내려받은 성과 CSV를 가져오면 지출과 전환의 합계와 추이를 볼 수 있습니다.</p>
        <div><button className="hv-primary" onClick={upload}>성과 CSV 가져오기</button></div>
      </div>)}
    {state === 'overlap' && <div className="hv-sheet">
      <h2>같은 매체·같은 날짜가 두 파일에 있습니다.</h2>
      <p>두 번 세지 않도록 합계를 내지 않았습니다. 한쪽을 빼 주세요.</p>
      {!!repeated.size && !imports.data && <Wait resource={imports} />}
      {data.overlaps.map((pair, i) => <div className="hv-stack" key={i}>
        <strong>{media(channels, pair.channel)} · {range(pair)}</strong>
        <div className="hv-actions">{pair.evidence_ids.map(id => {
          const file = data.files.find(f => f.evidence_id === id)!
          const time = times.get(id)
          if (repeated.has(file.file_name) && !time) return imports.data
            ? <span key={id}>{file.file_name} · 가져온 시각을 확인할 수 없습니다. 파일 관리를 확인해 주세요.</span> : null
          return <div key={id}>{exclude(file, { full: true, time })}</div>
        })}</div>
      </div>)}
      <p className="hv-meta">파일은 지워지지 않습니다. 파일 관리에서 다시 넣을 수 있습니다.</p>
    </div>}
    {output && period && <>
      <dl className="hv-kpis">
        {(['spend', 'conversions', 'cpa', 'roas'] as const).map((key, i) =>
          <div key={key}><dt>{['지출', '전환', '전환당 비용(CPA)', '광고 수익률(ROAS)'][i]}</dt>
            <dd>{formatMetric(key, output.total[key], currency)}</dd></div>)}
      </dl>
      <p className="hv-meta">매체가 보고한 수치이며 증분 효과가 아닙니다.</p>
      <MediaTable output={output} channels={channels} />
      <Trend output={output} period={period} />
      <PerformanceTable group="campaigns" output={output} channels={channels} />
      <div className="hv-actions">
        <button className="hv-primary" onClick={() => ask(period.date_from + '부터 ' + period.date_to + '까지 성과 요약을 부탁합니다.')}>
          CMO 에이전트에게 성과 요약 요청</button>
        <span className="hv-meta">채팅 입력창에 요청을 채웁니다. 보내기 전에 고칠 수 있습니다.</span>
      </div>
    </>}
  </>
}
