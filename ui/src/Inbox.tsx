import { useContext, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import { display, fieldLabel, names, versionPath, violationMessage } from './model'
import type { Approval, Detail, Input, Project, Run, Value } from './model'
import { RunForm } from './RunForm'

interface CardDetail {
  status: Approval['status']
  changes: {
    key: string
    pointer: string
    before: Value
    after: Value
    before_version: number | null
    after_version: number | null
  }[]
  evidence_counts?: Record<string, number>
  checks?: { passed: number; failed: number; items: { rule: string; field: string; message: string }[] }
}
type Open = (id: string, n: number) => void
function summary(detail: Detail) {
  if (detail.type === 'brief')
    return [display(detail.data.goal), display(detail.data.period), display(detail.data.budget)]
  const rows = detail.data.rows
  return Array.isArray(rows)
    ? [
        names[detail.type] + ' ' + rows.length + '행',
        ...rows
          .slice(0, 2)
          .map((r) =>
            typeof r === 'object' && r && !Array.isArray(r) ? display(r.name ?? r.final_url) : display(r)
          )
      ]
    : []
}
function Card({ item, project, open }: { item: Approval; project: Project; open: Open }) {
  const { host, labels } = useContext(Service),
    a = useAction(),
    [editing, edit] = useState(false),
    [comment, setComment] = useState('')
  const path = '/approvals/' + item.ref.id,
    card = useResource<CardDetail>(path)
  const current = useResource<Detail>(versionPath(item.artifact_id, item.version))
  const [compare, setCompare] = useState(false)
  const prior = useResource<Detail>(compare ? versionPath(item.artifact_id, item.version - 1) : null, false)
  const drifted = card.data?.status === 'drifted' || item.status === 'drifted'
  const request = (action: string, body?: unknown) => a.act(() => host.request(path + '/' + action, 'POST', body))
  const submit = () => {
    if (card.data && !drifted && !editing) void request('approve')
  }
  function shortcut(e: KeyboardEvent<HTMLElement>) {
    if (e.target !== e.currentTarget || e.metaKey || e.ctrlKey || e.altKey) return
    switch (e.key.toLowerCase()) {
      case 'a':
        e.preventDefault()
        submit()
        break
      case 'r':
        if (!drifted) {
          e.preventDefault()
          edit(true)
        }
        break
      case 'enter':
        e.preventDefault()
        open(item.artifact_id, item.version)
        break
    }
  }
  return (
    <article className="hv-card" aria-label={item.title + ' 승인 카드'} tabIndex={0} onKeyDown={shortcut}>
      <div className="hv-between">
        <strong className="hv-attention">
          ● {labels.approval}
          {drifted ? ' · ' + labels.drifted : ''}
        </strong>
        <span className="hv-chip">{labels[item.origin] || names[item.origin]}</span>
      </div>
      <div>
        <h3>
          {item.title} · v{item.version}
        </h3>
        <span className="hv-meta">
          {project.name} · {names[item.type] || '산출물'} · {new Date(item.since).toLocaleString('ko-KR')}
        </span>
      </div>
      {!card.data ? (
        <Wait resource={card} />
      ) : (
        <>
          {current.data ? (
            <ul>
              {summary(current.data).map((v, i) => (
                <li key={i}>{v}</li>
              ))}
            </ul>
          ) : (
            <Wait resource={current} />
          )}
          {drifted && (
            <div className="hv-sheet">
              <h3>바뀐 근거</h3>
              {card.data.changes.map((c) => (
                <div key={c.key}>
                  <strong>{fieldLabel(c.pointer)}</strong>
                  <p>
                    이전 v{c.before_version ?? '—'} · {display(c.before, c.pointer.split('/').at(-1))}
                  </p>
                  <p>
                    현재 v{c.after_version ?? '—'} · {display(c.after, c.pointer.split('/').at(-1))}
                  </p>
                </div>
              ))}
            </div>
          )}
          {card.data.evidence_counts && (
            <p>
              근거 ·{' '}
              {Object.entries(card.data.evidence_counts)
                .map(([k, n]) => (labels[k] || '근거') + ' ' + n + '건')
                .join(' · ')}
            </p>
          )}
          {card.data.checks && (
            <details>
              <summary>
                검사 통과 {card.data.checks.passed}건 · 실패 {card.data.checks.failed}건
              </summary>
              {card.data.checks.items.map((i, n) => (
                <p key={n}>
                  {i.rule} · {fieldLabel(i.field)} · {i.message}
                </p>
              ))}
            </details>
          )}
          <div className="hv-actions">
            {drifted ? (
              <>
                {item.run_id && (
                  <button
                    className="hv-primary"
                    disabled={a.busy}
                    onClick={() => void a.act(() => host.request('/runs/' + item.run_id + '/retry-step', 'POST'))}
                  >
                    다시 만들기
                  </button>
                )}
                <button disabled={a.busy} onClick={() => void request('approve-drifted')}>
                  그대로 승인
                </button>
              </>
            ) : (
              <>
                <button className="hv-primary" disabled={a.busy || editing} onClick={submit}>
                  승인
                </button>
                <button disabled={a.busy} onClick={() => edit(true)}>
                  수정 요청
                </button>
              </>
            )}
            <button onClick={() => open(item.artifact_id, item.version)}>열기</button>
            {item.version > 1 && (
              <button aria-expanded={compare} onClick={() => setCompare(!compare)}>
                v{item.version - 1}와 비교
              </button>
            )}
          </div>
          {editing && !drifted && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (comment.trim()) void request('request-changes', { comment: comment.trim() })
              }}
            >
              <label>
                수정할 내용
                <textarea autoFocus required value={comment} onChange={(e) => setComment(e.target.value)} />
              </label>
              <div className="hv-actions">
                <button disabled={!comment.trim() || a.busy}>수정 요청 보내기</button>
                <button type="button" onClick={() => edit(false)}>
                  취소
                </button>
              </div>
            </form>
          )}
          {compare &&
            (prior.data && current.data ? (
              <div className="hv-sheet">
                {Object.keys({ ...prior.data.data, ...current.data.data })
                  .filter(
                    (k) =>
                      !['schema_version', 'playbook_version', 'contract_versions'].includes(k) &&
                      JSON.stringify(prior.data!.data[k]) !== JSON.stringify(current.data!.data[k])
                  )
                  .map((k) => (
                    <div key={k}>
                      <strong>{names[k] || k}</strong>
                      <p>이전 · {display(prior.data!.data[k], k)}</p>
                      <p>현재 · {display(current.data!.data[k], k)}</p>
                    </div>
                  ))}
                <span>v{item.version - 1} 비교 완료</span>
              </div>
            ) : (
              <Wait resource={prior} />
            ))}
        </>
      )}
      {a.feedback}
    </article>
  )
}
function InputCard({ item, project }: { item: Input; project: Project }) {
  const { host, labels } = useContext(Service),
    a = useAction(),
    [editing, edit] = useState(false)
  const path = '/runs/' + item.ref.id,
    run = useResource<Run>(editing ? path : null, false)
  const actions: Record<string, string> = {
    resume: '재개',
    'retry-step': '재시도',
    'skip-step': '건너뛰기',
    cancel: '취소'
  }
  return (
    <article className="hv-card" tabIndex={0}>
      <div className="hv-between">
        <strong className="hv-attention">● {labels.input_needed}</strong>
        <span className="hv-chip">{labels[item.origin] || names[item.origin]}</span>
      </div>
      <h3>{names[item.playbook_id] || '플레이북'}</h3>
      <p>{item.reason.message || names[item.title] || item.title}</p>
      {item.reason.violations?.map((v, i) => (
        <div key={i}>
          <p>
            {fieldLabel(v.field)} · {display(v.value, v.field.split('/').at(-1))} · {violationMessage(v)}
          </p>
          {v.kind === 'vocab' && v.contract && v.vocab && typeof v.value === 'string' && (
            <button
              disabled={a.busy}
              onClick={() =>
                void a.act(
                  () =>
                    host.request('/contracts/' + v.contract + '/vocab?project=' + project.id, 'POST', {
                      table: v.vocab,
                      code: v.value
                    }),
                  '어휘에 추가했습니다. 실행을 재개하세요.'
                )
              }
            >
              어휘에 추가
            </button>
          )}
        </div>
      ))}
      <div className="hv-actions">
        {item.actions.includes('resume') && <button onClick={() => edit(true)}>답하기</button>}
        {item.actions
          .filter((k) => actions[k])
          .map((k) => (
            <button
              disabled={a.busy}
              key={k}
              onClick={() => void a.act(() => host.request(path + '/' + k, 'POST'))}
            >
              {actions[k]}
            </button>
          ))}
      </div>
      {editing &&
        (run.data ? (
          <RunForm playbook={item.playbook_id} project={project.id} run={run.data} done={() => edit(false)} />
        ) : (
          <Wait resource={run} />
        ))}
      {a.feedback}
    </article>
  )
}
function Batch({ items }: { items: Approval[] }) {
  const { host } = useContext(Service),
    a = useAction(),
    [chosen, set] = useState<string[]>([])
  const eligible = items.filter((i) => i.status === 'pending'),
    ids = eligible.map((i) => i.ref.id)
  const selected = ids.filter((id) => chosen.includes(id))
  const approve = (ids: string[]) =>
    a.act(() => host.request('/approvals/batch/' + items[0].batch_id + '/approve', 'POST', { approval_ids: ids }))
  if (!ids.length) return null
  return (
    <fieldset>
      <legend>묶음 승인</legend>
      {eligible.map((i) => (
        <label className="hv-check" key={i.ref.id}>
          <input
            type="checkbox"
            checked={selected.includes(i.ref.id)}
            onChange={(e) =>
              set(e.target.checked ? [...selected, i.ref.id] : selected.filter((id) => id !== i.ref.id))
            }
          />
          {i.title} · v{i.version}
        </label>
      ))}
      <div className="hv-actions">
        <button disabled={a.busy || !selected.length} onClick={() => void approve(selected)}>
          선택 승인
        </button>
        <button disabled={a.busy} onClick={() => void approve(ids)}>
          묶음 전체 승인
        </button>
      </div>
      {a.feedback}
    </fieldset>
  )
}
export function Inbox({ items, project, open }: { items: (Approval | Input)[]; project: Project; open: Open }) {
  const ref = useRef<HTMLDivElement>(null)
  const approvals = items.filter((i): i is Approval => i.tag === 'approval')
  const batches = new Map<string, Approval[]>()
  for (const item of approvals) {
    if (!item.batch_id) continue
    const batch = batches.get(item.batch_id) ?? []
    batch.push(item)
    batches.set(item.batch_id, batch)
  }
  if (!items.length) return <p className="hv-empty">지금 결정할 일이 없습니다.</p>
  return (
    <div
      ref={ref}
      className="hv-section"
      onKeyDown={(e) => {
        if (
          !['j', 'k'].includes(e.key.toLowerCase()) ||
          (e.target as HTMLElement).matches('input,textarea,select') ||
          e.ctrlKey ||
          e.metaKey ||
          e.altKey
        )
          return
        const cards = Array.from(ref.current!.querySelectorAll('article'))
        const i = cards.indexOf((e.target as HTMLElement).closest('article')!)
        e.preventDefault()
        cards[(i + (e.key.toLowerCase() === 'j' ? 1 : -1) + cards.length) % cards.length]?.focus()
      }}
    >
      {items.map((item) => {
        if (item.tag === 'input_needed') return <InputCard key={item.ref.id} item={item} project={project} />
        const group = item.batch_id && batches.get(item.batch_id)
        if (!group) return <Card key={item.ref.id} item={item} project={project} open={open} />
        if (group[0] !== item) return null
        return (
          <section className="hv-sheet" key={item.batch_id} aria-label="승인 묶음">
            {group.map((card) => (
              <Card key={card.ref.id} item={card} project={project} open={open} />
            ))}
            <Batch items={group} />
          </section>
        )
      })}
    </div>
  )
}
