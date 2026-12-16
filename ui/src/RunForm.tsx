import { useContext, useState } from 'react'
import { ContentForm, contentBooks } from './ContentForm'
import { available, useAssets, type Asset } from './Assets'
import { PlanningForm } from './PlanningForm'
import { WebRead } from './TeamMode'
import { names } from './model'
import type { Artifact, Contract, Dict, Run } from './model'
import { Service, useAction, useResource, Wait } from './state'

interface Props {
  project: string
  playbook: string
  browser?: string
  briefs?: Artifact[]
  link?: Asset
  run?: Run
  done: () => void
}
export function RunForm(props: Props) {
  const { agents } = useContext(Service)
  const settings = useResource<{ team_mode: string }>(props.run ? null : '/settings')
  const team = settings.data?.team_mode === 'team'
  const books = useResource<{ playbooks: { id: string; agent: string }[] }>(team ? '/playbooks' : null, false)
  const id = props.run?.agent ?? (settings.data?.team_mode === 'solo' ? 'cmo' :
    books.data?.playbooks.find(book => book.id === props.playbook)?.agent)
  const owner = agents?.find(a => a.id === id)
  return <>
    {owner && <p className="hv-meta">{props.run ? '담당' : '예정 담당'} · {owner.name}</p>}
    {contentBooks.includes(props.playbook) ? <ContentForm {...props} /> :
      ['mix.plan', 'lift.design', 'lift.analyze'].includes(props.playbook)
        ? <PlanningForm {...props} /> : <BriefForm {...props} />}
  </>
}

function BriefForm(props: Props) {
  const { host } = useContext(Service),
    a = useAction(),
    [rows, setRows] = useState(() => {
      const initial = props.run?.args.items as Dict[] | undefined
      if (props.link) return [{ id: 0, row: { level: 'ad', creative_code: props.link.artifact_id } as Dict }]
      return initial?.map((row, i) => ({ id: i, row })) || [{ id: 0, row: { level: 'campaign' } as Dict }]
    })
  const permission = useAction()
  const strategy = props.playbook === 'strategy.build'
  const research = props.playbook === 'research.run'
  const tracking = props.playbook === 'tracking.build'
  const rules = useResource<Contract>(
    tracking ? '/contracts/naming_rules?project=' + props.project : null,
    false
  )
  const artifacts = useResource<{ artifacts: Artifact[] }>(tracking && !props.briefs ? '/projects/' + props.project + '/artifacts' : null)
  const list = props.briefs || artifacts.data?.artifacts
  const hasAssets = tracking && list?.some(x => x.type === 'asset')
  const assets = useAssets(hasAssets ? props.project : undefined)
  const briefs = list?.filter(x => !x.archived && x.type === 'brief' && x.effective_version)
  const [choice, select] = useState(String(props.run?.args.brief_id || props.link?.data.brief_id || ''))
  const brief = briefs?.find(x => x.artifact_id === choice)?.artifact_id || briefs?.[0]?.artifact_id
  if (tracking && !list) return <Wait resource={artifacts} />
  if (hasAssets && !assets.data) return <Wait resource={assets} />
  const approved = assets.data?.assets.filter(v => available(v) && (!v.data.brief_id || v.data.brief_id === brief)) || []
  const tokens = rules.data?.effective.tokens as Record<string, { kind: string }>
  const isCode = (k: string) => tokens?.[k]?.kind === 'creative_code'
  const keys = (level: string) => levels[level].filter(k => !hasAssets || !isCode(k))
  if (tracking && !rules.data) return <Wait resource={rules} />
  const levels = (rules.data?.effective.levels || {}) as Record<string, string[]>
  const choices = (row: Dict) => Object.keys(levels).filter(level =>
    !props.link || !row.creative_code || levels[level].some(isCode))
  const levelFor = (row: Dict) =>
    choices(row).includes(String(row.level)) ? String(row.level) : choices(row)[0]
  if (tracking && props.link && (!brief || !choices(rows[0].row).length)) {
    return <div className="hv-sheet">
      <p role="alert">{!brief ? '승인된 브리프가 필요합니다.' : '네이밍 규칙에 소재 코드를 쓰는 단계가 없습니다.'}</p>
      <button onClick={props.done}>닫기</button>
    </div>
  }
  return (
    <>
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
                      keys(level).map((k) => [k, String(data.get(id + '-token-' + k)).trim()])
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
      {(tracking || research || strategy) && !!briefs?.length && (
        <label>
          기준 브리프
          <select name="brief_id" required value={brief} onChange={e => select(e.target.value)}>
            {briefs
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
                  {choices(row).map((l) => (
                    <option value={l} key={l}>
                      {names[l] || l}
                    </option>
                  ))}
                </select>
              </label>
              <div className="hv-fields">
                {hasAssets && levels[levelFor(row)].some(isCode) && <label>소재 코드
                  <select key={brief} name={id + '-creative_code'} required
                    defaultValue={String(row.creative_code || (row.tokens as Dict)?.[levels[levelFor(row)].find(isCode)!] || '')}>
                    <option value="">{approved.length ? '승인된 소재 선택' : '연결할 승인 소재가 없습니다'}</option>
                    {approved.map(x => <option key={x.artifact_id} value={x.artifact_id}>
                      {x.artifact_id} · v{x.version} · {x.origin_kind === 'imported' ? '가져옴' : '합성'}
                    </option>)}
                  </select>
                </label>}
                {keys(levelFor(row)).map((k) => (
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
                {['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term', 'creative_code'].filter(k => (!hasAssets || k !== 'creative_code') &&
                  !(k === 'utm_content' && hasAssets && levels[levelFor(row)].some(isCode))).map(
                  (k) => (
                    <label key={k}>
                      {names[k] || k}
                      <input name={id + '-' + k} defaultValue={String(row[k] ?? '')} />
                    </label>
                  )
                )}
              </div>
              {hasAssets && levels[levelFor(row)].some(isCode) && (
                <p className="hv-meta">UTM 콘텐츠는 소재 코드가 포함된 이름으로 자동 입력됩니다.</p>
              )}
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
    {research && a.error.includes('읽기 권한') && a.error.includes('CMO') && (
      <details className="hv-sheet">
        <summary>권한 주기</summary>
        <WebRead browser={props.browser} action={permission} />
      </details>
    )}
    </>
  )
}
