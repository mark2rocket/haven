// 내 파이프라인의 상세: 권장 순서와 앞서 필요한 것, 내 지침(4단계 그대로), 위임, 고치기, 보관·되살리기.
import { useContext, useState } from 'react'
import { Service } from './state'
import type { Agent } from './Connectors'
import { needs, toBook, type Book, type Limits, type Pipeline } from './pipeline'
import { change, type Written } from './pipelineWrite'
import { Instructions } from './Instructions'
import { Delegate, Drawer, Heading, Recents, useEditLock } from './PipelineDetail'
import { MemberStatus } from './Tasks'
import { Editor } from './PipelineEditor'
import { Notice, type Action } from './PipelineNotice'

export type Report = { result: Written; action: Action }

export function CustomDetail({ pipe: listed, catalog, limits, project, agents, owner, open, ask, form, close, initial, made }: {
  pipe: Pipeline
  catalog?: Book[]
  limits?: Limits
  project: string
  agents: Agent[]
  owner: (agent: string) => string
  open: (id: string, n: number) => void
  ask: (prompt: string) => void
  form: (playbook: string) => void
  close: () => void
  initial?: Report
  made: (result: Written) => void
}) {
  const { host, refresh } = useContext(Service)
  const [report, setReport] = useState(initial)
  const [copying, setCopying] = useState(false)
  const [editing, setEditing] = useState(false)
  // 보관·되살리기 확인을 연 때 본 판. 확인 중에 목록이 새로 읽혀도 이 판으로 보낸다.
  const [asking, setAsking] = useState<{ base: number; action: Action }>()
  const [busy, setBusy] = useState(false)
  const [draft, edit] = useState<string>()
  const { start, reason } = useEditLock(copying || editing || !!asking || draft !== undefined)
  const cmo = agents.find((a) => a.id === 'cmo')?.name || 'CMO 에이전트'
  // 쓰기 뒤 다시 읽은 값이 목록보다 새 판이면 그 값을 보인다. 목록이 다시 읽히면 더 새 쪽을 따른다.
  const reread = report && 'pipe' in report.result ? report.result.pipe : undefined
  const pipe = reread && reread.id === listed.id && !reread.definition_error && !listed.definition_error &&
    (reread.definition_revision ?? 0) > (listed.definition_revision ?? 0) ? reread : listed
  if (pipe.definition_error)
    return (
      <Drawer label="파이프라인 상세" close={close}>
        <Heading text={pipe.name} close={close} />
        <p role="alert">{pipe.definition_error} 고칠 수 없고 위임할 수 없습니다.</p>
      </Drawer>
    )
  async function flip({ base, action }: { base: number; action: Action }) {
    setBusy(true)
    let result: Written = { kind: 'unknown' }
    try {
      result = await change(host, project, pipe.id, base,
        () => host.request<Pipeline>('/pipelines/' + pipe.id + '/' + action, 'POST', { base_revision: base }),
        (now) => now.archived === (action === 'archive'))
    } finally {
      refresh()
      setReport({ result, action })
      setAsking(undefined)
      setBusy(false)
    }
  }
  const notes = needs(pipe.playbooks.map((b) => b.id), pipe.playbooks.map(toBook))
  const canEdit = pipe.definition_editable && !pipe.archived
  return (
    <Drawer label="파이프라인 상세" close={close}>
      <Heading text={pipe.name + (pipe.archived ? ' (보관됨)' : '')} close={close} />
      {!pipe.archived && <Delegate pipe={pipe} cmo={cmo} ask={ask} form={form} primary={!start.disabled} />}
      {reason}
      {report && <Notice result={report.result} action={report.action} />}
      {copying && limits ? (
        <Editor draft={{ kind: 'copy', source: pipe }} catalog={catalog ?? []} limits={limits} project={project} owner={owner}
          cancel={() => setCopying(false)} done={made} />
      ) : editing && catalog && limits ? (
        <Editor draft={{ kind: 'edit', pipe }} catalog={catalog} limits={limits} project={project} owner={owner}
          cancel={() => setEditing(false)}
          done={(result) => {
            setReport({ result, action: 'edit' })
            setEditing(false)
          }} />
      ) : (
        <>
          <h3>하는 일</h3>
          <p>{pipe.description || '설명 없음'}</p>
          <h3>작업 순서 <span className="hv-meta">권장 순서 · {pipe.definition_revision}판</span></h3>
          <p className="hv-meta">CMO 에이전트에게 권장 순서로 전달됩니다. 꼭 필요한 앞 결과가 없으면 앱이 그 작업의 시작을 거절합니다.</p>
          <ol className="hv-order">
            {pipe.playbooks.map((b) => (
              <li key={b.id}>
                <span>{b.title}</span>
                <span className="hv-owner">{owner(b.agent)}</span>
                <MemberStatus book={b} />
                {notes[b.id]?.map((note) => <p key={note} className="hv-meta">{note}</p>)}
              </li>
            ))}
          </ol>
          {canEdit ? (
            catalog && limits ? <button {...start} onClick={() => { setReport(undefined); setEditing(true) }}>이름·작업 고치기</button>
              : <p className="hv-meta">작업 목록을 읽지 못해 지금은 고칠 수 없습니다.</p>
          ) : !pipe.archived && <p className="hv-meta">파이프라인 설정을 저장할 수 없어(읽기 전용) 고칠 수 없습니다.</p>}
          {canEdit && limits && <button {...start} onClick={() => setCopying(true)}>복사해서 내 것 만들기</button>}
          <p className="hv-lock">작업 안의 단계·검사·승인은 바뀌지 않습니다.</p>
        </>
      )}
      <h3>내 지침</h3>
      <p className="hv-meta">이 파이프라인으로 시작한 작업에만 적용됩니다.</p>
      <Instructions start={start} pipe={pipe} draft={draft} edit={edit} />
      <Recents pipe={pipe} open={open} />
      {asking === undefined ? (
        pipe.definition_editable && (
          <button {...start} onClick={() => { setReport(undefined); setAsking({ base: pipe.definition_revision ?? 0, action: pipe.archived ? 'restore' : 'archive' })
          }}>
            {pipe.archived ? '되살리기' : '보관하기'}
          </button>
        )
      ) : (
        <section className="hv-stack" aria-label={asking.action === 'restore' ? '되살리기 확인' : '보관 확인'}>
          {asking.action === 'restore' ? (
            <p>「{pipe.name}」 파이프라인을 되살릴까요? 목록에 다시 보이고, 위임하거나 고칠 수 있습니다.</p>
          ) : (
            <p>
              「{pipe.name}」 파이프라인을 보관할까요? 목록에서 사라지지만 이 파이프라인으로 한 작업 기록과 내 지침 판은 남고,
              “보관한 파이프라인”에서 되살릴 수 있습니다. 지금 진행 중인 작업은 시작할 때의 것 그대로 끝납니다. 완전히 지우지는 않습니다.
            </p>
          )}
          <div className="hv-actions">
            <button className="hv-primary" disabled={busy} onClick={() => void flip(asking)}>
              {asking.action === 'restore' ? '되살리기 확인' : '보관하기 확인'}
            </button>
            <button disabled={busy} onClick={() => setAsking(undefined)}>취소</button>
          </div>
        </section>
      )}
    </Drawer>
  )
}
