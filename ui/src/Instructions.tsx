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

export function Instructions({ pipe }: { pipe: Pipeline }) {
  const { host } = useContext(Service)
  const a = useAction()
  const [draft, edit] = useState<string>()
  const [confirming, confirm] = useState(false)
  const [result, show] = useState<{
    kind: 'saved' | 'newer' | 'unconfirmed' | 'differs' | 'unread' | 'refused' | 'lost'
    revision?: number
    latest?: number
    reread?: string
    text?: string
    changed?: boolean
  }>()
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
  // 저장(PUT)과 다시 읽기(GET)를 따로 판정한다. 한쪽 응답만 잃어도 실제로 저장됐는지는 다시 읽은 값으로 알린다.
  async function save(text: string) {
    const load = () => host.request<Pipeline>('/pipelines/' + pipe.id)
    let saved: Instruction | undefined
    let failure: (Error & { status?: number }) | undefined
    try {
      saved = await host.request<Instruction>('/pipelines/' + pipe.id + '/instructions', 'PUT', { text })
    } catch (error) {
      failure = error as Error & { status?: number }
    }
    const now = await load().catch(() => load()).catch(() => undefined)
    // 비운 판은 current 가 없으므로 판은 revisions[0] 으로 본다.
    const latest = now ? now.revisions[0] ?? 0 : undefined
    const reread = now?.current?.text ?? ''
    if (saved) {
      if (latest === undefined) show({ kind: 'unread', revision: saved.revision })
      // 판이 다르면 본문을 견주지 않는다: 더 새 판이면 그 판과 내용을, 더 작으면 저장한 판을 확인하지 못했다고만 알린다.
      else if (latest > saved.revision) show({ kind: 'newer', revision: saved.revision, latest, reread })
      else if (latest < saved.revision) show({ kind: 'unconfirmed', revision: saved.revision })
      else show(reread === saved.text
        ? { kind: 'saved', revision: saved.revision, reread }
        : { kind: 'differs', revision: saved.revision })
    } else {
      // 서버가 답한 거부(status 있음)와 응답 유실을 나눈다. 다시 읽은 판이 커졌어도 이 요청이 저장했다고 단정하지 않는다.
      const before = pipe.revisions[0] ?? 0
      show({ kind: failure?.status ? 'refused' : 'lost', text: failure?.message, revision: latest, reread,
        changed: latest !== undefined && latest !== before })
    }
    edit(undefined)
    confirm(false)
  }
  return (
    <div className="hv-stack">
      {result && (
        <div role={result.kind === 'saved' || result.kind === 'unread' || result.kind === 'newer' ? 'status' : 'alert'}>
          {result.kind === 'saved' ? (
            <>
              <p>{result.revision}판으로 저장했습니다. 다시 읽은 내용:</p>
              <p className="hv-prose hv-sheet">{result.reread || '(비움)'}</p>
            </>
          ) : result.kind === 'unread' ? (
            <p>{result.revision}판으로 저장했습니다. 다시 읽지 못했습니다. 화면을 새로 고쳐 확인하세요.</p>
          ) : result.kind === 'newer' ? (
            <>
              <p>
                {result.revision}판으로 저장했습니다. 다시 읽어 보니 최신 판은 {result.latest}판입니다. 지금 내용:
              </p>
              <p className="hv-prose hv-sheet">{result.reread || '(비움)'}</p>
            </>
          ) : result.kind === 'unconfirmed' ? (
            <p>{result.revision}판으로 저장했습니다. 저장한 판을 다시 확인하지 못했습니다. 화면을 새로 고쳐 확인하세요.</p>
          ) : result.kind === 'differs' ? (
            <p>{result.revision}판이 저장돼 있지만 다시 읽은 내용이 보낸 것과 다릅니다. 화면을 새로 고쳐 확인하세요.</p>
          ) : (
            <>
              <p>
                {result.kind === 'refused' ? '저장하지 못했습니다. ' + result.text : '저장 응답을 받지 못했습니다.'}{' '}
                {result.revision === undefined
                  ? '바뀌었는지 다시 읽지 못했습니다. 화면을 새로 고쳐 확인하세요.'
                  : !result.changed
                    ? '다시 읽어 보니 내 지침은 바뀌지 않았습니다.'
                    : '다시 읽어 보니 지금은 ' + result.revision + '판입니다. 이 요청으로 저장됐는지는 알 수 없습니다. 지금 내용:'}
              </p>
              {result.changed && <p className="hv-prose hv-sheet">{result.reread || '(비움)'}</p>}
            </>
          )}
        </div>
      )}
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
              <button onClick={() => { show(undefined); edit(before) }}>고치기</button>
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
          <div className="hv-actions">
            <button className="hv-primary" disabled={draft.trim() === before.trim()}>바뀌는 내용 확인</button>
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
          <div className="hv-actions">
            <button className="hv-primary" disabled={a.busy} onClick={() => void a.act(() => save(draft))}>저장</button>
            <button disabled={a.busy} onClick={() => confirm(false)}>다시 고치기</button>
          </div>
        </section>
      )}
      {a.feedback}
    </div>
  )
}
