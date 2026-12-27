import { useContext, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import {
  agentMessage,
  display,
  fieldLabel,
  names,
  violationMessage,
  type Input,
  type Project,
  type Run
} from './model'
import { contentBooks } from './ContentForm'
import { explain, useVocab } from './Validation'
import { BasicChecks } from './TaskResult'
import { RunForm } from './RunForm'

// 내 작업의 위반 경로와 원문은 에이전트가 다시 쓸 때 쓰는 안내다.
const taskProblems: Record<string, string> = {
  evidence_missing: '이번 실행에서 연 페이지인지 확인할 수 없는 출처가 있습니다.',
  required: '웹 페이지를 열었지만 출처가 없습니다.',
  section: '출처에 적힌 항목이 결과물 틀에 없습니다.',
  sections: '항목 이름이나 순서가 결과물 틀과 다릅니다.',
  text: '본문에 읽을 수 없는 글자가 있습니다.',
  schema: '필수 항목, 글자 수 또는 자료 형식이 맞지 않습니다.'
}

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
  const cancelOnly = item.reason?.cancel_only
  const message = cancelOnly ? item.reason?.message : item.reason?.message && agentMessage(item.reason.message, roster.data?.agents)
  const production = contentBooks.includes(item.playbook_id)
  const vocab = useVocab(production && item.reason?.violations?.some(v => v.field.endsWith('/cta') && v.allowed?.length)
    ? project.id : null)
  const restart = item.actions.includes('resume') && (production || item.playbook_id === 'tracking.build') &&
    /바뀌|다시 실행|다시 읽|달라졌|변경되/.test(message || '')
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
        <strong className="hv-attention">● {cancelOnly ? names.cancel_only : labels[item.tag]}</strong>
        <span className="hv-chip">{labels[item.origin] || names[item.origin]}</span>
      </div>
      <h3>{item.task_name || names[item.playbook_id] || '플레이북'}</h3>
      <BasicChecks item={item} />
      <p>
        {cancelOnly ? message : item.tag === 'stalled' ? (
          <>자동으로 한 번 재시도했지만 {item.stall?.threshold_seconds}초 동안 응답이 없습니다.</>
        ) : (
          production && message ? explain(message) : message || names[item.title] || item.title
        )}
      </p>
      <span className="hv-meta">
        {stage} {item.since && new Date(item.since).toLocaleString('ko-KR')}
      </span>
      {vocab.error && <Wait resource={vocab} />}
      {!cancelOnly && item.basic_checks_only && [...new Set(item.reason?.violations?.map(v =>
        taskProblems[v.kind] ?? '결과물이 기본 검사 기준에 맞지 않습니다.'
      ))].map(problem => <p key={problem}>{problem}</p>)}
      {!cancelOnly && !item.basic_checks_only && item.reason?.violations?.map((v, i) => (
        <div key={i}>
          <p>
            {fieldLabel(v.field)} · {production ? <>
              {explain(v.message)}
              {!!v.allowed?.length && (v.field.endsWith('/cta') && !vocab.data ? null :
                ' · 허용 범위 ' + v.allowed.map(k => v.field.endsWith('/cta')
                  ? vocab.data?.effective.cta[k]?.label || '등록 해제' : names[k] || k).join(', '))}
            </> : <>{display(v.value, v.field.split('/').at(-1))} · {violationMessage(v)}</>}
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
        {!item.basic_checks_only && !cancelOnly && item.actions.includes('resume') && <button onClick={() => edit(true)}>답하기</button>}
        {!cancelOnly && restart && <button className="hv-primary" disabled={a.busy} onClick={() => void a.act(async () => {
          // 인자를 다시 보내야 멈춘 단계 대신 상위 선택부터 재검사한다.
          const { args } = await host.request<Run>(path)
          await host.request(path + '/resume', 'POST', { args })
        })}>처음부터 다시 실행</button>}
        {item.actions
          .filter((k) => actions[k] && (!(cancelOnly || restart) || k === 'cancel'))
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
      {!cancelOnly && editing &&
        (run.data ? (
          <RunForm playbook={item.playbook_id} project={project.id} run={run.data} done={() => edit(false)} />
        ) : (
          <Wait resource={run} />
        ))}
      {a.feedback}
    </article>
  )
}
