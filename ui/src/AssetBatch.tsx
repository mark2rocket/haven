import { useContext, useEffect, useState } from 'react'
import { AssetPreview, useAssets, VersionComparison } from './Assets'
import { Service, useAction, Wait } from './state'
import { fieldLabel, names, type Approval, type Dict, type Project, type Value } from './model'
import { explain, type Failure } from './Validation'
import { ApprovalReview } from './Review'
import type { CardDetail } from './Inbox'

type Open = (id: string, n: number) => void
interface Review extends CardDetail {
  id: string
  artifact: { stale: boolean; archived: boolean }
}

function basis(value: Value): string {
  if (!value || typeof value !== 'object') return String(value ?? '없음')
  if (Array.isArray(value)) return value.map(basis).join(' · ')
  if (value.variants) {
    const variant = (value.variants as Dict[])[Number(value.selected)]
    return '카피 · 변형 ' + (Number(value.selected) + 1) + ' · ' +
      [variant.hook, variant.body].map(x => (x as Dict)?.text).filter(Boolean).join(' / ')
  }
  if (value.template_ids) return '소재 브리프 · ' + [value.visual_direction, value.source_requirements,
    ...(value.forbidden as string[]), ...(value.template_ids as string[]).map(t => names[t])].join(' · ')
  if (value.stages) return '기획 · ' + [value.purpose, value.target, names[String(value.angle_type)],
    ...(value.stages as string[]), value.metric].join(' · ')
  return Object.entries(value).filter(([key]) => Object.hasOwn(names, key)).map(([k, v]) =>
    names[k] + ' ' + basis(v)).join(' · ') || '세부 내용 보기'
}

function ReviewNotes({ card, open }: { card: Review; open: Open }) {
  return <>
    {card.checks && <details>
      <summary>검사 통과 {card.checks.passed}건 · 수정 전 실패 {card.checks.failed}건</summary>
      {card.checks.items.map((item, i) => <p key={i}>{fieldLabel(item.field)} · {explain(item.message)}</p>)}
    </details>}
    {card.changes.map(c => <div className="hv-stack" key={c.key}>
      <strong>바뀐 근거 · {fieldLabel(c.pointer)}</strong>
      <p>이전 v{c.before_version ?? '—'} · {basis(c.before)}</p>
      <p>현재 v{c.after_version ?? '—'} · {basis(c.after)}</p>
      <div className="hv-actions">
        {c.before_version && <button onClick={() => open(c.artifact_id, c.before_version!)}>이전 근거 열기</button>}
        {c.after_version && <button onClick={() => open(c.artifact_id, c.after_version!)}>현재 근거 열기</button>}
      </div>
    </div>)}
  </>
}

export function AssetBatch({ items, project, open, onConflict, inline, target, focus }: {
  target?: string
  focus?: React.RefCallback<HTMLElement>
  inline?: boolean
  items: Approval[]; project: Project; open: Open; onConflict: (message: string) => void
}) {
  const { host, tick, refresh, labels } = useContext(Service)
  const a = useAction()
  const assets = useAssets(project.id)
  const [cards, setCards] = useState<Review[]>([])
  const [issue, fail] = useState('')
  const [chosen, choose] = useState<string[]>([])
  const [editing, edit] = useState('')
  const [compare, show] = useState('')
  const [comment, write] = useState('')
  const [changed, mark] = useState<string[]>([])
  const ids = items.map(i => i.ref.id).join(',')
  useEffect(() => {
    let active = true
    Promise.all(ids.split(',').map(id => host.request<Review>('/approvals/' + id))).then(result => {
      if (active) {
        setCards(result)
        fail('')
      }
    }, e => { if (active) fail(e.message) })
    return () => { active = false }
  }, [host, tick, ids])
  const first = items[0]
  const reviews = items.map(item => {
    const id = item.ref.id
    const card = cards.find(c => c.id === id)
    const versions = assets.data?.assets.filter(v => v.artifact_id === item.artifact_id) || []
    const asset = versions.find(v => v.version === item.version)
    const old = card?.status === 'superseded' || versions.some(v => v.version > item.version)
    const stale = asset?.stale || card?.artifact.stale
    const drifted = card?.status === 'drifted' || item.status === 'drifted' || changed.includes(id)
    const pending = !old && !drifted && card?.status === 'pending' && !card.artifact.archived && !!asset && !asset.archived
    return { id, item, card, versions, asset, old, stale, drifted, pending }
  })
  const eligible = reviews.filter(r => r.pending && !r.stale).map(r => r.id)
  const selected = eligible.filter(id => chosen.includes(id))
  const lock = a.busy || reviews.some(r => r.pending && r.id === editing) || !!issue || !assets.data || reviews.some(r => !r.card || !r.asset)
  const decide = (work: () => Promise<void>) => a.act(async () => {
    try {
      await work()
      edit('')
      write('')
      choose([])
    } catch (error) {
      const { status, message } = error as Failure
      const text = message.replace(/\b(pending|drifted|approved|superseded|rejected)\b/g,
        k => labels[k] || (k === 'pending' ? '승인 대기' : '수정 요청'))
      if (status === 409) onConflict('다른 변경과 충돌했습니다. 최신 카드를 다시 확인하세요. ' + text)
      else throw Error(text)
    }
  })
  function approve(targets: string[]) {
    if (lock || !targets.length) return
    void decide(async () => {
      const reply = await host.request<{ results: { id: string; status: string }[] }>(
        '/approvals/batch/' + first.batch_id + '/approve', 'POST', { approval_ids: targets })
      mark(reply.results.filter(r => r.status === 'drifted').map(r => r.id))
    })
  }
  return <section className="hv-card" aria-label="소재 묶음 승인">
    <div className="hv-between">
      <strong className="hv-attention">● 소재 묶음 승인 · {items.length}개</strong>
      <span className="hv-meta">{project.name} · {new Date(first.since).toLocaleString('ko-KR')}</span>
    </div>
    <p>사진 속 문구·로고와 안전 영역은 직접 확인하세요. 일부만 승인하면 나머지는 대기합니다.</p>
    {issue && <div role="alert">{issue} <button onClick={refresh}>다시 시도</button></div>}
    {!assets.data ? <Wait resource={assets} /> :
      <div className="hv-fields">{reviews.map(({ id, item, card, versions, asset, old, stale, drifted, pending }) => {
        const path = '/approvals/' + id
        const request = () => { edit(id); write('') }
        const canApprove = eligible.includes(id)
        return <article key={id} ref={card && target === id ? focus : undefined} className="hv-sheet" aria-label={item.artifact_id + ' 승인 카드'} tabIndex={0}
          onKeyDown={e => {
            if (e.target !== e.currentTarget || e.altKey || e.ctrlKey || e.metaKey) return
            if (!['enter', 'r', 'a'].includes(e.key.toLowerCase())) return
            e.preventDefault()
            if (e.repeat) return
            if (e.key === 'Enter') open(item.artifact_id, item.version)
            if (!lock && pending && e.key.toLowerCase() === 'r') request()
            if (canApprove && e.key.toLowerCase() === 'a') approve([id])
          }}>
          {!asset ? <p role="alert">해당 소재 버전이 없습니다.</p> :
            compare === id ? <VersionComparison versions={versions} asset={asset} project={project.id} /> :
              <AssetPreview asset={asset} project={project.id} />}
          {old ? <p role="alert">최신 버전이 아닌 카드입니다. 새 카드를 확인하세요.</p> :
            !card ? <p role="status">승인 정보 불러오는 중…</p> : <>
              {stale && <p>⚠ 근거 낡음 · 연결된 원본과 규칙을 확인하세요.</p>}
              {drifted && <strong>근거 변경 · 바뀐 내용을 확인한 뒤 결정하세요.</strong>}
              <ApprovalReview item={item} card={card} />
              <ReviewNotes card={card} open={open} />
              {card.status === 'drifted' && !card.artifact.archived && !asset?.archived && <div className="hv-actions">
                {item.run_id && <button className="hv-primary" disabled={lock} onClick={() =>
                  void decide(() => host.request('/runs/' + item.run_id + '/retry-step', 'POST'))}>다시 만들기</button>}
                <button disabled={lock} onClick={() => void decide(() =>
                  host.request(path + '/approve-drifted', 'POST'))}>그대로 승인</button>
              </div>}
              {canApprove && <label className="hv-check">
                <input type="checkbox" disabled={lock} checked={selected.includes(id)} onChange={e =>
                  choose(e.target.checked ? [...selected, id] : selected.filter(x => x !== id))} />
                {item.artifact_id} 승인 선택
              </label>}
              {pending && editing === id && <form onSubmit={e => {
                e.preventDefault()
                if (comment.trim()) void decide(() =>
                  host.request(path + '/request-changes', 'POST', { comment: comment.trim() }))
              }}>
                <label>수정할 내용<textarea aria-label="수정할 내용" autoFocus required value={comment} onChange={e => write(e.target.value)} /></label>
                <button disabled={a.busy || !comment.trim()}>수정 요청 보내기</button>
                <button type="button" onClick={() => edit('')}>취소</button>
              </form>}
            </>}
          <div className="hv-actions">
            <button onClick={() => open(item.artifact_id, item.version)}>{inline ? '옆에서 열기' : '열기'}</button>
            {versions.length > 1 && <button onClick={() => show(compare === id ? '' : id)}>
              {compare === id ? '비교 닫기' : '버전 비교'}
            </button>}
            {pending && <button disabled={lock} onClick={request}>수정 요청</button>}
          </div>
        </article>
      })}</div>}
    <div className="hv-actions">
      <button className="hv-primary" disabled={lock || !selected.length} onClick={() => approve(selected)}>선택 승인</button>
      <button disabled={lock || eligible.length !== items.length} onClick={() => approve(eligible)}>묶음 전체 승인</button>
    </div>
    {a.feedback}
  </section>
}
