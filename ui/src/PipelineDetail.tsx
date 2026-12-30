// 기본 파이프라인 상세와 내 파이프라인이 함께 쓰는 동작.
import { useContext, useEffect, useId, useRef, useState } from 'react'
import { Service } from './state'
import { BasicChecks, resultStatus } from './TaskResult'
import { names } from './model'
import type { Agent } from './Connectors'
import { day, startedWith, type Pipeline, type Recent } from './pipeline'
import { Instructions } from './Instructions'

// 스킬 설명의 첫 문장은 내부 플레이북 ID를 가리키는 안내다(에이전트용). 화면에는 그 뒤의 요청 설명만 보인다.
const guide = (description: string) => description.replace(/^[^:]*: Haven 플레이북 \S+ 로 가는 안내\.\s*/, '')
// 옛 스킬 탭에서 CMO 에이전트에게 바로 위임할 수 있던 세 스킬. 나머지는 홈의 시작 버튼으로 연다.
const delegable = ['haven-competitor-research', 'haven-audience-research', 'haven-naming-utm']

// 담당은 운영 방식(설정)에 달려 있다. 설정을 읽지 못하면 팀 담당으로 추측하지 않는다.
export function owners(pipe: Pipeline, agents: Agent[], mode: string | undefined) {
  if (!mode) return '담당 확인 불가'
  const ids = mode === 'solo' ? ['cmo'] : [...new Set(pipe.playbooks.map((b) => b.agent))]
  return ids.map((id) => agents.find((a) => a.id === id)?.name).filter(Boolean).join(' · ')
}

export function Drawer({ label, close, children }: { label: string; close: () => void; children: React.ReactNode }) {
  return (
    <aside className="hv-panel hv-drawer" aria-label={label}
      onKeyDown={(e) => {
        if (e.key === 'Escape') close()
      }}>
      <div className="hv-section">{children}</div>
    </aside>
  )
}
export function Heading({ text, close }: { text: string; close: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus()
  }, [])
  return (
    <div className="hv-between">
      <h2 ref={heading} tabIndex={-1}>{text}</h2>
      <button onClick={close}>닫기</button>
    </div>
  )
}

// 한 편집을 마칠 때까지 다른 시작 단추만 막아 열어 둔 초안을 유지한다.
export function useEditLock(active: boolean) {
  const id = useId()
  return {
    start: { disabled: active, 'aria-describedby': active ? id : undefined },
    reason: active && <p id={id} className="hv-meta">다른 내용을 바꾸려면 열어 둔 작업을 먼저 마치거나 취소하세요.</p>
  }
}

export function Detail({ pipe, agents, mode, open, ask, form, copy, copying, close }: {
  pipe: Pipeline
  agents: Agent[]
  mode: string | undefined
  open: (id: string, n: number) => void
  ask: (prompt: string) => void
  form: (playbook: string) => void
  copy: (start: ReturnType<typeof useEditLock>['start']) => React.ReactNode
  copying: boolean
  close: () => void
}) {
  const [draft, edit] = useState<string>()
  const { start, reason } = useEditLock(copying || draft !== undefined)
  const cmo = agents.find((a) => a.id === 'cmo')?.name || 'CMO 에이전트'
  const used = pipe.playbooks.filter((b) => b.uses_instructions)
  const skills = pipe.playbooks.flatMap((b) => b.skills.map((skill) => ({ ...skill, start: b.start })))
  return (
    <Drawer label="파이프라인 상세" close={close}>
      <Heading text={pipe.name} close={close} />
      <Delegate pipe={pipe} cmo={cmo} ask={ask} form={form} primary={!start.disabled} />
      {reason}
      <h3>하는 일</h3>
      <p>{pipe.description}</p>
      {pipe.playbooks.length > 0 && <>
        <h3>순서 (고정)</h3>
        {pipe.playbooks.map((b) => (
          <div key={b.id}>
            <strong>{b.title}</strong>
            {!b.uses_instructions && <p className="hv-meta">이 작업에는 내 지침이 쓰이지 않습니다.</p>}
            <ol className="hv-steps">
              {b.steps.map((s) => (
                <li key={s.key}>
                  {s.title}
                  {s.has_fixed_instruction && <span className="hv-chip">Haven 고정 지시</span>}
                </li>
              ))}
            </ol>
          </div>
        ))}
        <h3>작업 시작 안내</h3>
        {skills.length ? skills.map((s) => (
          <details key={s.name}>
            <summary>{s.title}{!delegable.includes(s.name) && ' · 홈에서 시작'}</summary>
            <p>{guide(s.description) || s.title}</p>
            {delegable.includes(s.name) && (
              <button onClick={() => ask(s.title + ' 작업을 부탁합니다. ')}>{cmo}에게 {s.title} 위임하기</button>
            )}
            {s.start === 'form' && <p className="hv-meta">숫자를 직접 넣어야 해서 화면에서 시작합니다.</p>}
          </details>
        )) : <p className="hv-meta">이 파이프라인에는 작업 시작 안내가 없습니다.</p>}
      </>}
      <h3>내 지침</h3>
      {!used.length ? (
        <p>{pipe.playbooks.length ? '이 작업에는 내 지침이 쓰이지 않습니다.' : '아직 작업이 없어 내 지침을 둘 수 없습니다.'}</p>
      ) : (
        <>
          <p className="hv-meta">쓰이는 작업: {used.map((b) => b.title).join(' · ')}</p>
          <Instructions start={start} pipe={pipe} draft={draft} edit={edit} />
        </>
      )}
      <p className="hv-lock">바뀌지 않는 것: 순서, 검사, 승인</p>
      <Recents pipe={pipe} open={open} />
      {!pipe.request && !pipe.playbooks.length && <p>아직 없음</p>}
      {mode !== 'solo' && mode !== '' && pipe.playbooks.length > 0 && (
        <p className="hv-meta">{mode ? '담당 · ' + owners(pipe, agents, mode) : '담당 확인 불가 · 운영 방식 설정을 읽지 못했습니다.'}</p>
      )}
      {copy(start)}
    </Drawer>
  )
}

export function Recents({ pipe, open }: { pipe: Pipeline; open: (id: string, n: number) => void }) {
  const { labels } = useContext(Service)
  return (
    <>
      <h3>최근 결과</h3>
      {pipe.recent.length ? pipe.recent.map((r) => (
        <button key={r.artifact_id + ':' + r.version} onClick={() => open(r.artifact_id, r.version)}>
          {r.task_name || r.title} · v{r.version} · {day(r.created_at)} · {resultStatus(labels, r.status, r) || names[r.status] || r.status}
          <BasicChecks item={r} />
          <span className="hv-meta"> · {[applied(r, pipe), startedWith(r)].filter(Boolean).join(' · ')}</span>
        </button>
      )) : <p className="hv-meta">아직 결과가 없습니다.</p>}
    </>
  )
}

export function Delegate({ pipe, cmo, ask, form, primary }: {
  primary: boolean
  pipe: Pipeline
  cmo: string
  ask: (prompt: string) => void
  form: (playbook: string) => void
}) {
  // 내 파이프라인은 첫 작업이 폼일 때만 폼으로 안내한다(그 뒤 작업은 위임 문장 뒤에 CMO 에이전트가 잇는다).
  const forms = pipe.custom ? pipe.playbooks.filter(b => b.available !== false).slice(0, pipe.request ? 0 : 1).filter((b) => b.start === 'form')
    : pipe.playbooks.filter((b) => b.start === 'form')
  return (
    <>
      {pipe.request && (
        <>
          <button className={primary ? 'hv-primary' : undefined} onClick={() => ask(pipe.request!)}>{cmo}에게 위임하기</button>
          <p className="hv-meta">입력 칸에 요청 문장을 채울 뿐, 바로 실행하지 않습니다.</p>
        </>
      )}
      {forms.map((b) => (
        <p key={b.id}>
          {b.title}: 숫자를 직접 넣어야 해서 화면에서 시작합니다.{' '}
          <button onClick={() => form(b.id)}>{b.title} 화면 열기</button>
        </p>
      ))}
    </>
  )
}

function applied(r: Recent, pipe: Pipeline) {
  if (!r.pipeline_id) return '적용 판 기록 없음'
  if (r.instruction_revision) return '내 지침 ' + r.instruction_revision + '판 적용'
  // 내 파이프라인에서 뒤에 뺀 작업의 결과는 지금 정의로 판단 작업인지 알 수 없어 적지 않는다.
  const book = pipe.playbooks.find((b) => b.id === r.playbook_id)
  if (!book) return ''
  return book.uses_instructions ? '내 지침 없이 실행' : '내 지침이 쓰이지 않는 작업'
}
