import { useContext, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import { display, fieldLabel, names, violationMessage, type Input, type Project, type Run } from './model'
import { RunForm } from './RunForm'

export function InputCard({ item, project }: { item: Input; project: Project }) {
  const { host, labels } = useContext(Service),
    a = useAction(),
    [editing, edit] = useState(false)
  const path = '/runs/' + item.ref.id,
    run = useResource<Run>(editing ? path : null, false)
  const books = useResource<{ playbooks: { id: string; steps: { key: string; title: string }[] }[] }>(
    '/playbooks',
    false
  )
  const roster = useResource<{ agents: { id: string; name: string }[] }>(
    item.reason?.message ? '/agents' : null
  )
  const message = item.reason?.message?.replace(/^(\S+) 에게는 /, (prefix, id) => {
    const agent = roster.data?.agents.find((a) => a.id === id)
    return agent ? agent.name + '에게는 ' : prefix
  })
  const stage = books.data?.playbooks
    .find((b) => b.id === item.playbook_id)
    ?.steps.find((s) => s.key === item.step)?.title
  const actions: Record<string, string> = {
    resume: '재개',
    'retry-step': '재시도',
    'skip-step': '건너뛰기',
    cancel: '취소'
  }
  return (
    <article className="hv-card" tabIndex={0}>
      <div className="hv-between">
        <strong className="hv-attention">● {labels[item.tag]}</strong>
        <span className="hv-chip">{labels[item.origin] || names[item.origin]}</span>
      </div>
      <h3>{names[item.playbook_id] || '플레이북'}</h3>
      <p>
        {item.tag === 'stalled' ? (
          <>자동으로 한 번 재시도했지만 {item.stall?.threshold_seconds}초 동안 응답이 없습니다.</>
        ) : (
          message || names[item.title] || item.title
        )}
      </p>
      <span className="hv-meta">
        {stage} {item.since && new Date(item.since).toLocaleString('ko-KR')}
      </span>
      {item.reason?.violations?.map((v, i) => (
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
