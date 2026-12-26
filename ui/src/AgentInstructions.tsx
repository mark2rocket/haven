import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'

type Text = { personality: string; rules: string }
export type AgentDraft = { text: Text; base: number }
// 앱 창이 열려 있는 동안만 유지한다. 연결이 끊기면 상위 화면까지 내려갈 수 있다.
export const AgentDrafts = createContext<Map<string, AgentDraft>>(null!)

type Saved = { revision: number; saved_at: string }
type Revision = Saved & Text
interface View {
  agent: string
  max_length: number
  editable: boolean
  current: Revision | null
  revisions: (Saved & { empty: boolean; first_line: string })[]
  delivery: {
    status: 'none' | 'delivered' | 'failed' | 'changed_outside'
    revision: number | null
    message: string | null
    can_redeliver: boolean
  }
  import_candidate: { text: string } | null
  instruction_error?: string
}

const empty = { personality: '', rules: '' }
const fields = ['personality', 'rules'] as const
const labels = { personality: '성격과 말투', rules: '일하는 규칙' }
const matches = (a: Text, b: Text) => fields.every(k => (a[k].trim() ? a[k] : '') === b[k])

function alreadySaved(draft: AgentDraft | undefined, current: Revision | null) {
  return !!draft && !!current && matches(draft.text, current)
}

function When({ at }: { at: string }) {
  return <time dateTime={at}>{new Date(at).toLocaleString('ko-KR')}</time>
}

function Preview({ value }: { value: Revision }) {
  return (
    <div className="hv-stack">
      {fields.map(k => (
        <div key={k}>
          <strong>{labels[k]}</strong>
          <p className="hv-prose">{value[k] || '비어 있음'}</p>
        </div>
      ))}
    </div>
  )
}

function History({ path, view, disabled, restore }: {
  path: string
  view: View
  disabled: boolean
  restore: (revision: number) => void
}) {
  const [selected, select] = useState<number>()
  const old = useResource<Revision>(selected ? path + '/' + selected : null, false)
  const current = view.current
  return (
    <section className="hv-sheet" aria-label="판 기록">
      <h3>판 기록</h3>
      {view.revisions.map(row => (
        <div key={row.revision} className="hv-stack">
          <div className="hv-between">
            <strong>{row.revision}판 {current?.revision === row.revision && '(지금)'}</strong>
            <When at={row.saved_at} />
            <span>{row.empty ? '비어 있음' : row.first_line}</span>
            <button aria-label={row.revision + '판 보기'} aria-expanded={selected === row.revision}
              onClick={() => select(selected === row.revision ? undefined : row.revision)}>보기</button>
          </div>
          {selected === row.revision && (old.data ? (
            <div className="hv-sheet">
              <Preview value={old.data} />
              {current && selected !== current.revision && (
                matches(old.data, current) ? <p>지금 판과 같은 내용입니다.</p> : (
                  <div className="hv-actions">
                    <p>되돌리면 이 내용으로 새 판이 생깁니다. 옛 판은 그대로 남습니다.</p>
                    <button disabled={disabled} onClick={() => restore(row.revision)}>이 판으로 되돌리기</button>
                  </div>
                )
              )}
            </div>
          ) : <Wait resource={old} />)}
        </div>
      ))}
    </section>
  )
}

function Delivery({ view, busy, retry }: { view: View; busy: boolean; retry: () => void }) {
  const { delivery: d, current } = view
  // 첫 저장 이후 import_candidate는 항상 비어 있다. 상위 범위가 합쳐진 effective는 쓰지 않는다.
  const settings = useResource<{ response_format: { custom_instructions?: string } }>(
    d.status === 'failed' && d.revision === null && current ? '/agents/' + view.agent + '/settings' : null, false
  )
  if (d.status === 'none' || d.status === 'delivered') return null
  const outside = d.status === 'changed_outside'
  return (
    <div className="hv-sheet" role="alert">
      <strong>{outside ? '에이전트의 지침이 Haven 밖에서 바뀌었습니다.' : '에이전트에 지침을 전달하지 못했습니다.'}</strong>
      <p>{d.message} {!outside && current && '저장한 판은 남아 있습니다.'}</p>
      {d.revision !== null && d.revision !== current?.revision ? (
        <p>에이전트에는 {d.revision}판이 실려 있습니다. 예전 지침이 계속 적용될 수 있습니다.</p>
      ) : outside ? (
        <p>파일에 남아 있는 예전 지침이 계속 적용될 수 있습니다.</p>
      ) : d.revision === null && (
        <p>이 판은 에이전트에 전달되지 않았습니다.</p>
      )}
      {settings.data?.response_format.custom_instructions?.trim() && (
        <p>답변 형식에 적어 둔 에이전트별 글도 적용되지 않습니다.</p>
      )}
      {d.can_redeliver && (
        <div className="hv-actions">
          <button disabled={busy} onClick={retry}>다시 전달</button>
          {outside && 'Haven이 관리하는 부분만 다시 씁니다.'}
        </div>
      )}
    </div>
  )
}

export function AgentInstructions({ agent }: { agent: string }) {
  const path = '/agents/' + agent + '/instructions'
  const initial = useResource<View>(path, false)
  return initial.data ? <Editor key={path} initial={initial.data} path={path} /> : <Wait resource={initial} />
}

function Editor({ initial, path }: { initial: View; path: string }) {
  const { host } = useContext(Service)
  const action = useAction()
  const [view, setView] = useState(initial)
  const { current, import_candidate: candidate, instruction_error: error } = view
  const base_revision = current?.revision ?? 0
  const drafts = useContext(AgentDrafts)
  const [pending, setPending] = useState(() => {
    const stored = drafts.get(path)
    return alreadySaved(stored, current) ? undefined : stored
  })
  // 응답을 잃은 뒤 다시 열어 보니 저장된 글이면 보관함에서도 뺀다.
  useEffect(() => {
    const stored = drafts.get(path)
    if (alreadySaved(stored, initial.current)) drafts.delete(path)
  }, [drafts, path, initial])
  const draft = pending?.text ?? current ?? empty
  const [history, toggle] = useState(false)
  const [confirmation, confirm] = useState<'clear' | 'omit'>()
  const [conflict, compare] = useState<'unread' | 'unseen' | 'shown' | undefined>(() =>
    pending && !error && pending.base !== base_revision ? 'unseen' : undefined
  )
  const first = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (conflict === 'shown') first.current?.focus()
  }, [conflict])
  const blocked = action.busy || !!error || !view.editable
  const locked = blocked || conflict === 'unseen' || conflict === 'unread'
  const dirty = !matches(draft, current ?? empty)
  const remaining = (k: keyof Text) => view.max_length - Array.from(draft[k]).length
  const tooLong = fields.some(k => remaining(k) < 0)

  function discard() {
    // 저장 중 화면을 다시 열어 이어 쓴 글은 이전 요청의 응답으로 지우지 않는다.
    if (drafts.get(path) === pending) drafts.delete(path)
    setPending(undefined)
    compare(undefined)
  }

  function edit(text: Text) {
    if (fields.every(k => text[k] === (current ?? empty)[k])) {
      drafts.delete(path)
      setPending(undefined)
      return
    }
    const base = conflict === 'unseen' && pending ? pending.base : base_revision
    const next = { text, base }
    drafts.set(path, next)
    setPending(next)
  }

  // 기록 손상도 409다. 다시 읽어 판이 바뀐 경우에만 다른 창의 저장으로 안내한다.
  async function readLatest(failure?: unknown) {
    confirm(undefined)
    const latest = await host.request<View>(path).catch(() => undefined)
    if (!latest) {
      compare('unread')
      return
    }
    setView(latest)
    if (alreadySaved(pending, latest.current)) {
      discard()
      return
    }
    if (latest.instruction_error || (latest.current?.revision ?? 0) === base_revision) {
      compare(undefined)
      if (!latest.instruction_error && failure) throw failure
    } else compare(failure ? 'unseen' : 'shown')
  }

  function change(kind: 'save' | 'clear' | 'restore' | 'deliver', revision?: number) {
    void action.act(async () => {
      const send = kind === 'deliver'
      let next: View
      try {
        if (send) next = await host.request<View>(path + '/deliver', 'POST')
        else if (kind === 'restore') next = await host.request<View>(path + '/restore', 'POST', { revision, base_revision })
        else {
          const { personality, rules } = kind === 'clear' ? empty : draft
          next = await host.request<View>(path, 'PUT', { personality, rules, base_revision })
        }
      } catch (failure) {
        const { status } = failure as Error & { status?: number }
        if (status !== 409) {
          if (!status || status >= 500) throw Error('처리 결과를 확인하지 못했습니다. 적던 글은 그대로 두었습니다.')
          throw failure
        }
        return readLatest(failure)
      }
      setView(next)
      confirm(undefined)
      if (send) {
        if (alreadySaved(pending, next.current)) discard()
        else if (next.current?.revision !== current?.revision) compare('unseen')
        return
      }
      discard()
      toggle(false)
    })
  }

  return (
    <section className="hv-sheet" aria-label="내 지침">
      <div className="hv-between">
        <h3>내 지침</h3>
        {!error && <span className="hv-meta" role="status">
          {current ? <>{current.revision}판{matches(current, empty) && ' · 비어 있음'} · <When at={current.saved_at} /> 저장</> : '저장한 적 없음'}
        </span>}
      </div>
      {error ? <p role="alert">{error} 고칠 수 없습니다.</p> : (
        <Delivery view={view} busy={action.busy} retry={() => change('deliver')} />
      )}
      {!error && !view.editable && <p>읽기 전용입니다.</p>}
      {dirty && (
        <div className="hv-actions">
          <strong>저장하지 않은 글입니다</strong>
          <button disabled={action.busy || !!confirmation || !!error || conflict === 'unread'} onClick={() => {
            discard()
            first.current?.focus()
          }}>적던 글 버리기</button>
        </div>
      )}
      {conflict && (
        <div className="hv-sheet">
          <p role="alert">
            {conflict === 'unread' ? '최신 판을 읽지 못했습니다.' : '다른 창에서 먼저 저장했습니다.'} 적던 글은 그대로 두었습니다.
          </p>
          {conflict !== 'shown' ? (
            <div>
              <button disabled={action.busy} onClick={() => {
                if (conflict === 'unread') void action.act(() => readLatest())
                else compare('shown')
              }}>최신 판 보기</button>
            </div>
          ) : current && (
            <>
              <strong>최신 {current.revision}판 · 아래 두 칸을 저장하면 새 판이 생깁니다.</strong>
              <Preview value={current} />
            </>
          )}
        </div>
      )}
      {candidate && confirmation !== 'omit' && (
        <div className="hv-stack">
          <strong>답변 형식에 적어 둔 글이 있습니다</strong>
          <p className="hv-prose">{candidate.text}</p>
          <p className="hv-meta">내 지침을 저장하기 전까지 이 글이 지금처럼 적용됩니다. 가져오면 성격과 말투에 붙습니다. 원하는 칸으로 옮긴 뒤 저장하세요.</p>
          <div>
            <button disabled={locked || !!confirmation || draft.personality.includes(candidate.text)} onClick={() => {
              edit({ ...draft, personality: [draft.personality, candidate.text].filter(Boolean).join('\n') })
            }}>내 지침으로 가져오기</button>
          </div>
        </div>
      )}
      {fields.map(k => (
        <label key={k}>
          <span className="hv-between">
            {labels[k]}
            <span className="hv-meta" id={'hv-count-' + k}>
              {remaining(k) < 0 ? -remaining(k) + '자 초과' : remaining(k) + '자 남음'}
            </span>
          </span>
          <textarea ref={k === 'personality' ? first : undefined} aria-label={labels[k]} aria-describedby={'hv-count-' + k} aria-invalid={remaining(k) < 0}
            value={draft[k]} readOnly={blocked || !!confirmation} onChange={e => edit({ ...draft, [k]: e.target.value })} />
        </label>
      ))}
      <div className="hv-meta">
        <p>새 대화와 새로 시작하는 작업부터 적용됩니다. 진행 중인 대화에는 바로 반영되지 않고, 진행 중인 작업에는 다음 작업 단계나 검수부터 반영될 수 있습니다.</p>
        <p>순서·검사·승인·도구 권한은 지침으로 바뀌지 않습니다.</p>
      </div>
      {confirmation === 'omit' && candidate ? (
        <div className="hv-stack" role="group" aria-label="옛 글 없이 저장 확인">
          <p className="hv-prose">{candidate.text}</p>
          <strong>이 글은 저장한 뒤 더 이상 적용되지 않습니다.</strong>
          <div className="hv-actions">
            <button disabled={locked} onClick={() => change('save')}>가져오지 않고 저장</button>
            <button autoFocus disabled={action.busy} onClick={() => { confirm(undefined); first.current?.focus() }}>돌아가기</button>
          </div>
        </div>
      ) : confirmation === 'clear' ? (
        <div className="hv-actions">
          <p>적던 글을 지우고 두 칸이 빈 판을 저장할까요? {candidate ? '답변 형식에 적어 둔 에이전트별 글도 더 이상 적용되지 않습니다.' : '이전 판은 남습니다.'}</p>
          <button disabled={locked} onClick={() => change('clear')}>비우기 확인</button>
          <button disabled={action.busy} onClick={() => confirm(undefined)}>취소</button>
        </div>
      ) : (
        <div className="hv-actions">
          <button className="hv-primary" disabled={locked || !dirty || tooLong}
            onClick={() => {
              if (matches(draft, empty)) confirm('clear')
              else if (candidate && !fields.some(k => draft[k].includes(candidate.text))) confirm('omit')
              else change('save')
            }}>저장</button>
          <button disabled={!view.revisions.length} aria-expanded={history} onClick={() => toggle(!history)}>판 기록</button>
          <button disabled={locked || (current ? matches(current, empty) : !candidate)}
            onClick={() => confirm('clear')}>비우기</button>
        </div>
      )}
      {action.feedback}
      {history && !error && (
        <>
          {dirty && <p>되돌리려면 적던 글을 먼저 저장하거나 버리세요.</p>}
          <History view={view} path={path} disabled={locked || dirty || !!confirmation} restore={n => change('restore', n)} />
        </>
      )}
    </section>
  )
}
