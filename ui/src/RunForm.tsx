import { useContext, useState } from 'react'
import { PlanningForm } from './PlanningForm'
import { names } from './model'
import type { Artifact, Contract, Dict, Run } from './model'
import { Service, useAction, useResource, Wait } from './state'

interface Props {
  project: string
  playbook: string
  briefs?: Artifact[]
  run?: Run
  done: () => void
}
export function RunForm(props: Props) {
  return ['mix.plan', 'lift.design', 'lift.analyze'].includes(props.playbook)
    ? <PlanningForm {...props} /> : <BriefForm {...props} />
}

function BriefForm(props: Props) {
  const { host } = useContext(Service),
    a = useAction(),
    [rows, setRows] = useState(() => {
      const initial = props.run?.args.items as Dict[] | undefined
      return initial?.map((row, i) => ({ id: i, row })) || [{ id: 0, row: { level: 'campaign' } as Dict }]
    })
  const strategy = props.playbook === 'strategy.build'
  const research = props.playbook === 'research.run'
  const tracking = props.playbook === 'tracking.build'
  const rules = useResource<Contract>(
    tracking ? '/contracts/naming_rules?project=' + props.project : null,
    false
  )
  if (tracking && !rules.data) return <Wait resource={rules} />
  const levels = (rules.data?.effective.levels || {}) as Record<string, string[]>
  const levelFor = (row: Dict) =>
    Object.hasOwn(levels, String(row.level)) ? String(row.level) : Object.keys(levels)[0]
  return (
    <form
      className="hv-sheet"
      onSubmit={(e) => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        const args = tracking
          ? {
              ...(props.run?.args || {}),
              ...(data.get('brief_id') ? { brief_id: data.get('brief_id') } : {}),
              items: rows.map(({ id, row }) => {
                const level = levelFor(row),
                  item: Dict = {
                    level,
                    tokens: Object.fromEntries(
                      levels[level].map((k) => [k, String(data.get(id + '-token-' + k)).trim()])
                    )
                  }
                for (const k of [
                  'creative_code',
                  'landing_url',
                  'utm_source',
                  'utm_medium',
                  'utm_campaign',
                  'utm_content',
                  'utm_term'
                ]) {
                  const v = data.get(id + '-' + k)
                  if (v) item[k] = String(v).trim()
                }
                return item
              })
            }
          : {
              ...props.run?.args,
              ...(strategy && data.get('brief_id') ? { brief_id: data.get('brief_id') } : {}),
              ...(research
                ? {
                    urls: String(data.get('urls')).split(/\s+/).filter(Boolean),
                    ...(data.get('brief_id') ? { brief_id: data.get('brief_id') } : {})
                  }
                : {}),
              ...(strategy && !String(data.get('request')).trim() ? {} : { request: String(data.get('request')).trim() }),
              ...(data.get('title') ? { title: String(data.get('title')).trim() } : {})
            }
        void a.act(async () => {
          await host.request(
            props.run ? '/runs/' + props.run.id + '/resume' : '/runs',
            'POST',
            props.run ? { args } : { project: props.project, playbook: props.playbook, args }
          )
          props.done()
        })
      }}
    >
      <h3>{props.run ? '입력 수정' : names[props.playbook]}</h3>
      {(tracking || research || strategy) && !!props.briefs?.length && (
        <label>
          기준 브리프
          <select name="brief_id" required>
            {props.briefs
              .filter((b) => !b.archived && b.type === 'brief' && b.effective_version)
              .map((b) => (
                <option key={b.artifact_id} value={b.artifact_id}>
                  {b.title} · v{b.effective_version}
                </option>
              ))}
          </select>
        </label>
      )}
      {tracking ? (
        <>
          {rows.map(({ id, row }, index) => (
            <fieldset key={id}>
              <legend>{index + 1}번째 이름</legend>
              <label>
                단계
                <select
                  value={levelFor(row)}
                  onChange={(e) =>
                    setRows(
                      rows.map((r) => (r.id === id ? { id, row: { ...row, level: e.target.value } } : r))
                    )
                  }
                >
                  {Object.keys(levels).map((l) => (
                    <option value={l} key={l}>
                      {names[l] || l}
                    </option>
                  ))}
                </select>
              </label>
              <div className="hv-fields">
                {(levels[levelFor(row)] || []).map((k) => (
                  <label key={k}>
                    {names[k] || k}
                    <input
                      required
                      name={id + '-token-' + k}
                      defaultValue={String((row.tokens as Dict)?.[k] ?? '')}
                    />
                  </label>
                ))}
              </div>
              <label>
                랜딩 URL
                <input
                  type="url"
                  name={id + '-landing_url'}
                  defaultValue={String(row.landing_url ?? '')}
                  placeholder="https://"
                />
              </label>
              <div className="hv-fields">
                {['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term', 'creative_code'].map(
                  (k) => (
                    <label key={k}>
                      {names[k] || k}
                      <input name={id + '-' + k} defaultValue={String(row[k] ?? '')} />
                    </label>
                  )
                )}
              </div>
              {rows.length > 1 && (
                <button type="button" onClick={() => setRows(rows.filter((r) => r.id !== id))}>
                  이 행 삭제
                </button>
              )}
            </fieldset>
          ))}
          <button
            type="button"
            onClick={() =>
              setRows([
                ...rows,
                { id: Math.max(...rows.map((r) => r.id)) + 1, row: { level: Object.keys(levels)[0] } }
              ])
            }
          >
            행 추가
          </button>
        </>
      ) : (
        <>
          <label>
            {strategy ? '전략 제목' : research ? '리서치 제목' : '브리프 제목'}
            <input name="title" defaultValue={String(props.run?.args.title ?? '')} />
          </label>
          <label>
            {strategy ? '전략 방향 (선택)' : research ? '조사 질문' : '목표·기간·예산·제약'}
            <textarea name="request" required={!strategy} defaultValue={String(props.run?.args.request ?? '')} />
          </label>
          {research && (
            <label>
              출처 주소 (한 줄에 하나, 최대 8개)
              <textarea
                name="urls"
                defaultValue={(props.run?.args.urls as string[] | undefined)?.join('\n')}
              />
            </label>
          )}
        </>
      )}
      <div className="hv-actions">
        <button className="hv-primary" disabled={a.busy}>
          {props.run ? '입력을 고쳐 재개' : '실행 시작'}
        </button>
        <button type="button" onClick={props.done}>
          닫기
        </button>
      </div>
      {a.feedback}
    </form>
  )
}
