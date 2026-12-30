import { useContext, useEffect, useRef, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import type { Pipeline } from './pipeline'

interface Instruction {
  revision: number
  text: string
}
// 고칠 수 없는 까닭은 응답의 사실에서만 고른다.
function locked(pipe: Pipeline) {
  if (pipe.archived) return '보관된 파이프라인입니다. 되살리면 고칠 수 있습니다.'
  if (pipe.uses_instructions === false && pipe.playbooks.length) return '이 파이프라인에는 내 지침이 적용되는 작업이 없습니다.'
  return '고칠 수 없음'
}

type Failure = Error & { status?: number }
type Result =
  /** 응답을 받았고 다시 읽은 판이 같거나 더 새롭다. */
  | { kind: 'saved' | 'newer' | 'differs'; revision: number; latest: number; reread: string }
  /** 응답은 받았지만 다시 읽어 그 판을 확인하지 못했다. */
  | { kind: 'unread'; revision: number }
  /** 결과를 모르는 응답(유실·5xx) 뒤 다시 읽은 판으로 가른다. */
  | { kind: 'applied' | 'unchanged' | 'moved'; server: boolean; latest: number; reread: string }
  | { kind: 'unknown'; server: boolean }
  /** 서버가 거절했다(4xx). 다시 읽은 판이 화면이 본 판과 다르면 다른 화면이 먼저 바꾼 것이다. */
  | { kind: 'conflict'; latest: number; reread: string }
  | { kind: 'refused'; message: string; known: boolean }
const finished = new Set(['saved', 'newer', 'differs', 'unread', 'applied'])
const rev = (pipe: Pipeline) => pipe.revisions[0] ?? 0
const KEEP = ' 적던 내용은 그대로 두었습니다.'

export function Instructions({ pipe: listed, draft, edit, start }: {
  start: Pick<React.ButtonHTMLAttributes<HTMLButtonElement>, 'disabled' | 'aria-describedby'>
  pipe: Pipeline
  draft?: string
  edit: (text: string | undefined) => void
}) {
  const { host } = useContext(Service)
  const a = useAction()
  const [confirming, confirm] = useState(false)
  const [result, show] = useState<Result>()
  // 저장 뒤 다시 읽은 값. 목록이 다시 읽히기 전(또는 목록 읽기가 실패한 동안)에는 이 값을 보인다.
  const [fresh, keep] = useState<{ from: Pipeline; pipe: Pipeline }>()
  // 목록이 새로 읽혀도 다시 읽은 값의 판이 더 새로우면 그 값을 따른다. 목록이 읽기 오류를 알리면 목록을 따른다.
  const pipe = fresh && fresh.pipe.id === listed.id && !listed.instruction_error && !listed.definition_error &&
    (fresh.from === listed || rev(fresh.pipe) > rev(listed)) ? fresh.pipe : listed
  // 고치기를 연 때 본 판. 저장할 때 base_revision 으로 보내 다른 화면이 바꾼 글을 덮어쓰지 않는다.
  const [seen, see] = useState(0)
  const [past, pick] = useState<number>()
  const old = useResource<Instruction>(past ? '/pipelines/' + pipe.id + '/instructions/' + past : null, false)
  const before = pipe.current?.text || ''
  const field = useRef<HTMLTextAreaElement>(null)
  const review = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (confirming) review.current?.focus()
  }, [confirming])
  if (pipe.instruction_error)
    return (
      <div role="alert">
        <p>{pipe.instruction_error} 고칠 수 없음</p>
        <p className="hv-meta">이 파이프라인에서 판단 단계가 있는 작업은 시작되지 않습니다.</p>
      </div>
    )
  // 저장(PUT)과 다시 읽기(GET)를 따로 판정한다. 알림은 다시 읽은 값으로 하고, 끝나지 않았으면 적던 글을 남긴다.
  async function save(text: string) {
    const load = () => host.request<Pipeline>('/pipelines/' + pipe.id)
    let saved: Instruction | undefined
    let failure: Failure | undefined
    try {
      saved = await host.request<Instruction>('/pipelines/' + pipe.id + '/instructions', 'PUT', { text, base_revision: seen })
    } catch (error) {
      failure = error as Failure
    }
    // 다시 읽은 값에 읽기 오류가 있으면 빈 지침·0판으로 보지 않고 확인하지 못한 것으로 둔다.
    const now = await load().catch(() => load()).then((p) => (p.instruction_error || p.definition_error ? undefined : p), () => undefined)
    if (now) keep({ from: listed, pipe: now })
    const latest = now ? rev(now) : undefined
    const reread = now?.current?.text ?? ''
    const server = !!failure?.status
    let next: Result
    if (saved) {
      // 판이 다르면 본문을 견주지 않는다: 더 새 판이면 그 판과 내용을, 더 작거나 못 읽었으면 확인하지 못했다고만 알린다.
      if (latest === undefined || latest < saved.revision) next = { kind: 'unread', revision: saved.revision }
      else if (latest > saved.revision) next = { kind: 'newer', revision: saved.revision, latest, reread }
      else next = { kind: reread === saved.text ? 'saved' : 'differs', revision: saved.revision, latest, reread }
    } else if (server && failure!.status! < 500) {
      next = latest !== undefined && latest !== seen
        ? { kind: 'conflict', latest, reread }
        : { kind: 'refused', message: failure!.message, known: latest !== undefined }
    } else if (latest === undefined) next = { kind: 'unknown', server }
    else if (latest === seen) next = { kind: 'unchanged', server, latest, reread }
    else if (latest === seen + 1 && reread === (text.trim() ? text : '')) next = { kind: 'applied', server, latest, reread }
    else next = { kind: 'moved', server, latest, reread }
    show(next)
    if (finished.has(next.kind)) edit(undefined)
    else if (latest !== undefined) see(latest)
    confirm(false)
  }
  const sheet = (text: string) => <p className="hv-prose hv-sheet">{text || '(비움)'}</p>
  const lead = (server: boolean) => (server ? '서버가 오류를 알렸습니다.' : '저장 응답을 받지 못했습니다.')
  function Notice({ r }: { r: Result }) {
    switch (r.kind) {
      case 'saved':
        return <div role="status"><p>{r.revision}판으로 저장했습니다. 다시 읽은 내용:</p>{sheet(r.reread)}</div>
      case 'newer':
        return <div role="status"><p>{r.revision}판으로 저장했습니다. 다시 읽어 보니 최신 판은 {r.latest}판입니다. 지금 내용:</p>{sheet(r.reread)}</div>
      case 'applied':
        return (
          <div role="status">
            <p>{r.server ? '서버가 오류를 알렸지만' : '저장 응답을 받지 못했지만'} 다시 읽어 보니 보낸 내용대로 {r.latest}판으로 저장돼 있습니다. 다시 읽은 내용:</p>
            {sheet(r.reread)}
          </div>
        )
      case 'differs':
        return <p role="alert">{r.revision}판이 저장돼 있지만 다시 읽은 내용이 보낸 것과 다릅니다. 화면을 새로 고쳐 확인하세요.</p>
      case 'unread':
        return <p role="alert">서버가 {r.revision}판으로 저장했다고 답했지만 다시 읽어 확인하지 못했습니다. 화면을 새로 고쳐 확인하세요.</p>
      case 'unchanged':
        return <p role="alert">{lead(r.server)} 다시 읽어 보니 내 지침은 바뀌지 않았습니다.{KEEP}</p>
      case 'moved':
        return (
          <div role="alert">
            <p>{lead(r.server)} 다시 읽어 보니 지금은 {r.latest}판입니다. 이 요청으로 저장됐는지는 알 수 없습니다.{KEEP} 지금 내용:</p>
            {sheet(r.reread)}
          </div>
        )
      case 'unknown':
        return <p role="alert">{lead(r.server)} 바뀌었는지 다시 읽지 못했습니다. 화면을 새로 고쳐 확인하세요.{KEEP}</p>
      case 'conflict':
        return <div role="alert"><p>다른 화면에서 {r.latest}판으로 바뀌었습니다. 덮어쓰지 않았습니다.{KEEP} 지금 내용:</p>{sheet(r.reread)}</div>
      case 'refused':
        return (
          <p role="alert">
            저장하지 못했습니다. {r.message}{' '}
            {r.known ? '다시 읽어 보니 내 지침은 바뀌지 않았습니다.' : '바뀌었는지 다시 읽지 못했습니다. 화면을 새로 고쳐 확인하세요.'}{KEEP}
          </p>
        )
    }
  }
  const blocked = !pipe.editable
  return (
    <div className="hv-stack">
      {result && <Notice r={result} />}
      {draft === undefined ? (
        <>
          <p className="hv-prose hv-sheet">{before || '아직 내 지침이 없습니다.'}</p>
          <p className="hv-meta">
            {pipe.current
              ? pipe.current.revision + '판'
              : pipe.revisions.length
                ? pipe.revisions[0] + '판(비움) · 내 지침 없이 실행'
                : '판 없음'}
            {pipe.revisions.length > 1 && ' · 이전 지침 ' + (pipe.revisions.length - 1) + '개'}
          </p>
          <div className="hv-actions">
            {pipe.editable ? (
              <button {...start} onClick={() => { show(undefined); see(rev(pipe)); edit(before) }}>고치기</button>
            ) : (
              <p>{locked(pipe)}</p>
            )}
          </div>
          {pipe.revisions.length > 1 && (
            <label>
              이전 판 보기
              <select value={past ?? ''} onChange={(e) => pick(Number(e.target.value) || undefined)}>
                <option value="">고르세요</option>
                {pipe.revisions.slice(1).map((n) => <option key={n} value={n}>{n}판</option>)}
              </select>
            </label>
          )}
          {past && (old.data ? <p className="hv-prose hv-sheet">{old.data.text || '(비운 판)'}</p> : <Wait resource={old} />)}
        </>
      ) : !confirming ? (
        <form onSubmit={(e) => { e.preventDefault(); confirm(true) }}>
          <label>
            내 지침
            <textarea ref={field} autoFocus value={draft} maxLength={pipe.max_length} onChange={(e) => edit(e.target.value)} />
          </label>
          <p className="hv-meta">{draft.length}/{pipe.max_length}자 · 비우면 내 지침 없이 실행합니다.</p>
          {blocked && <p>{locked(pipe)}</p>}
          <div className="hv-actions">
            <button className="hv-primary" disabled={blocked || draft.trim() === before.trim()}>바뀌는 내용 확인</button>
            <button type="button" onClick={() => edit(undefined)}>취소</button>
          </div>
        </form>
      ) : (
        <section aria-label="저장 전 확인">
          <h4 ref={review} tabIndex={-1}>이렇게 바꿀까요?</h4>
          <p className="hv-meta">지금</p>
          <p className="hv-prose hv-sheet"><del>{before || '(없음)'}</del></p>
          <p className="hv-meta">바꿀 내용</p>
          <p className="hv-prose hv-sheet"><ins>{draft.trim() ? draft : '(비움)'}</ins></p>
          <p>다음에 시작하는 일부터 적용됩니다. 진행 중인 일은 시작할 때의 지침을 그대로 씁니다.</p>
          {blocked && <p>{locked(pipe)}</p>}
          <div className="hv-actions">
            <button className="hv-primary" disabled={a.busy || blocked} onClick={() => void a.act(() => save(draft))}>저장</button>
            <button disabled={a.busy} onClick={() => confirm(false)}>다시 고치기</button>
          </div>
        </section>
      )}
      {a.feedback}
    </div>
  )
}
