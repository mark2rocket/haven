import { useContext, useState } from 'react'
import { Service, useResource, Wait } from './state'
import { names, versionPath, type Artifact, type Detail, type Dict, type Run } from './model'
import { shares, rates, numeric, type Row } from './mix'
import { Issues, metric, useVocab, type Failure } from './Validation'
import { kinds, type Files } from './Imports'

interface Props {
  playbook: string
  project: string
  run?: Run
  done: () => void
}

export function PlanningForm({ playbook, project, run, done }: Props) {
  const { host, refresh, labels } = useContext(Service)
  const mix = playbook === 'mix.plan'
  const design = playbook === 'lift.design'
  const prefix = '/projects/' + project
  const files = useResource<Files>(design ? null : prefix + '/imports')
  const artifacts = useResource<{ artifacts: Artifact[] }>(prefix + '/artifacts')
  const vocab = useVocab(project)
  const [error, fail] = useState<Failure>()
  const [busy, wait] = useState(false)
  const prior = run?.args || {}
  const [mode, choose] = useState(prior.sample_per_group ? 'sample_per_group' : 'mde_relative')
  const [planId, select] = useState(String(prior.media_plan_id || ''))
  const [fileId, file] = useState(String(prior.import_evidence_id || ''))
  const list = artifacts.data?.artifacts.filter(a => !a.archived && a.effective_version) || []
  const plan = list.find(x => x.artifact_id === planId)
  const detail = useResource<Detail>(design && plan ? versionPath(planId, plan.effective_version!) : null)
  if (!artifacts.data) return <Wait resource={artifacts} />
  if (!vocab.data) return <Wait resource={vocab} />
  if (!design && !files.data) return <Wait resource={files} />
  const plans = list.filter(a => a.type === 'media_plan')
  const available = files.data?.imports.filter(f => mix ? f.kind === 'performance' :
    ['lift_geo', 'lift_two_group'].includes(f.kind)) || []
  const geo = available.find(f => f.evidence_id === fileId)?.kind === 'lift_geo'
  const channels = Object.entries(vocab.data.effective.channels)
  const choices = design ? channels.filter(([code]) =>
    (detail.data?.data.channels as unknown as Row[])?.some(row => row.channel === code)) : channels
  const fields = design ? ['baseline_rate', 'daily_users', mode, 'alpha', 'power'] :
    mix ? ['total_budget'] : geo ? ['alpha'] : ['alpha', 'design_days', 'observed_days']
  const oldChannels = (prior.channels || []) as Dict[]
  const oldRates = (prior.assumptions || []) as Dict[]
  function number(name: string, required = false, value = prior[name]) {
    return <label key={name}>{metric(name.split(':').at(-1)!)}
      <input name={name} inputMode="decimal" defaultValue={String(value ?? '')} required={required} />
    </label>
  }
  async function start(data: FormData) {
    if (busy) return
    wait(true)
    fail(undefined)
    try {
      const args: Dict = {}
      // 사용자 전용 수와 제목은 이 양식에서 확인한 값만 보낸다.
      if (prior.artifact_id) args.artifact_id = prior.artifact_id
      if (mix && prior.currency) args.currency = prior.currency
      for (const k of ['title', 'strategy_id', 'media_plan_id', 'channel', 'import_evidence_id', 'date_from', 'date_to', 'request', ...fields]) {
        const text = String(data.get(k) || '').trim()
        if (text) args[k] = fields.includes(k) ? numeric(text) : text
      }
      if (mix) {
        const rows: Dict[] = [], values: Dict[] = []
        for (const [channel] of channels) {
          const row: Dict = { channel }
          for (const k of shares) {
            const text = data.get(channel + ':' + k)
            if (text) row[k] = numeric(String(text))
          }
          for (const key of rates) {
            const name = channel + ':' + key
            const text = data.get(name)
            if (text) values.push({ channel, key, value: numeric(String(text)), source: String(data.get(name + ':source')) })
          }
          if (Object.keys(row).length > 1 || values.some(v => v.channel === channel)) rows.push(row)
        }
        if (rows.length) args.channels = rows
        if (values.length) args.assumptions = values
      }
      await host.request(run ? '/runs/' + run.id + '/resume' : '/runs', 'POST', run ? { args } : { project, playbook, args })
      done()
      refresh()
    } catch (e) {
      fail(e as Failure)
    } finally {
      wait(false)
    }
  }
  const option = (a: Artifact) => <option key={a.artifact_id} value={a.artifact_id}>{a.title} · v{a.effective_version}</option>
  return <form className="hv-sheet" onSubmit={e => { e.preventDefault(); void start(new FormData(e.currentTarget)) }}>
    <h3>{names[playbook]}</h3>
    <p className="hv-meta">제목과 수치는 직접 입력하세요. 비율은 0~1로 씁니다. 예를 들어 5%는 0.05입니다.</p>
    <fieldset disabled={busy}>
      <legend>실행 조건</legend>
      <div className="hv-fields">
        <label>제목 (선택)<input name="title" defaultValue={String(prior.title || '')} /></label>
        {mix ? <label>기준 전략<select name="strategy_id" required defaultValue={String(prior.strategy_id || '')}>
          {list.filter(a => a.type === 'strategy').map(option)}
        </select></label> : <label>미디어 플랜<select name="media_plan_id" required={design}
          value={planId} onChange={e => select(e.target.value)}>
          <option value="">{design ? '플랜 선택' : '연결 안 함'}</option>{plans.map(option)}
        </select></label>}
        {!design && <label>{mix ? '성과 CSV' : '증분 CSV'}
          <select name="import_evidence_id" required={!mix} value={fileId} onChange={e => file(e.target.value)}>
            <option value="">{mix ? '최근 같은 통화 파일 사용' : '파일 선택'}</option>
            {available.map(f => <option key={f.evidence_id} value={f.evidence_id}>
              {kinds[f.kind]} · {f.file_name} · {f.currency} · {new Date(f.captured_at).toLocaleString('ko-KR')}
            </option>)}
          </select></label>}
        {!mix && <label>실험 채널<select key={planId} name="channel" required defaultValue={String(prior.channel || '')}>
          <option value="">채널 선택</option>
          {choices.map(([key, value]) => <option key={key} value={key}>{value.label}</option>)}
        </select></label>}
      </div>
      {design && plan && !detail.data && <Wait resource={detail} />}
      {!design && !mix && !available.length && <p>산출물에서 증분 CSV를 먼저 가져오세요.</p>}
      {design && <label>설계 기준<select value={mode} onChange={e => choose(e.target.value)}>
        <option value="mde_relative">최소 검출 효과로 표본 구하기</option>
        <option value="sample_per_group">표본으로 최소 검출 효과 구하기</option>
      </select></label>}
      <div className="hv-fields">
        {fields.map(k => number(k, design && !['alpha', 'power'].includes(k)))}
        {mix && <>
          <label>성과 시작일<input name="date_from" type="date" defaultValue={String(prior.date_from || '')} /></label>
          <label>성과 종료일<input name="date_to" type="date" defaultValue={String(prior.date_to || '')} /></label>
        </>}
      </div>
      {mix ? <>
        <label>계획 방향 (선택)<input name="request" defaultValue={String(prior.request || '')} /></label>
        <p>총예산을 비우면 브리프 예산을 씁니다. 비중은 모든 채널에 입력하거나 모두 비워 두세요.</p>
        {channels.map(([code, channel]) => <details key={code}>
          <summary>{channel.label} 비중과 가정치 (선택)</summary>
          <div className="hv-fields">
            {shares.map(k => number(code + ':' + k, false, oldChannels.find(c => c.channel === code)?.[k]))}
          </div>
          <div className="hv-fields">
            {rates.map(k => {
              const given = oldRates.find(a => a.channel === code && a.key === k)
              return <div key={k}>
                {number(code + ':' + k, false, given?.value)}
                <select name={code + ':' + k + ':source'} aria-label={channel.label + ' ' + metric(k) + ' 출처'}
                  defaultValue={String(given?.source || 'user_input')}>
                  {['user_input', 'benchmark'].map(s => <option key={s} value={s}>{labels[s]}</option>)}
                </select>
              </div>
            })}
          </div>
        </details>)}
      </> : <p>실험 하나에는 채널 하나만 연결됩니다. 유의수준 기본값은 0.05입니다.{design && ' 검정력 기본값은 0.8입니다.'}</p>}
    </fieldset>
    <Issues error={error} />
    <div className="hv-actions">
      <button className="hv-primary" disabled={busy}>{run ? '입력을 고쳐 재개' : '실행 시작'}</button>
      <button type="button" disabled={busy} onClick={done}>닫기</button>
    </div>
    {busy && <span role="status">실행을 요청하는 중…</span>}
  </form>
}
