// 내 파이프라인 만들기(복사·작업 골라 만들기)와 고치기. 확인 전에는 요청을 보내지 않는다.
import { useContext, useEffect, useRef, useState } from 'react'
import { Service } from './state'
import { flow, needs, toBook, type Book, type Limits, type Pipeline } from './pipeline'
import { change, create, requestKey, type Written } from './pipelineWrite'
import { MemberStatus, Tasks } from './Tasks'
import { Notice, summary } from './PipelineNotice'

export type Draft = { kind: 'copy'; source: Pipeline } | { kind: 'pick' } | { kind: 'edit'; pipe: Pipeline }
const clean = (text: string) => text.normalize('NFC').trim()
// 쓰기가 끝나 편집을 닫는 결과. 나머지(충돌·거절·모름)는 적던 내용을 그대로 두고 알린다.
const finished = (w: Written) => w.kind === 'saved' || w.kind === 'applied' || w.kind === 'unread'

export function Editor({ draft, catalog, limits, project, owner, done, cancel }: {
  draft: Draft
  catalog: Book[]
  limits: Limits
  project: string
  owner: (agent: string) => string
  done: (result: Written) => void
  cancel: () => void
}) {
  const { host, refresh } = useContext(Service)
  const tasks = useContext(Tasks)
  const start = draft.kind === 'edit' ? draft.pipe : draft.kind === 'copy' ? draft.source : undefined
  const [name, setName] = useState(draft.kind === 'edit' ? draft.pipe.name : '')
  const [description, setDescription] = useState(start?.description ?? '')
  const [order, setOrder] = useState(start?.playbooks.map((b) => b.id) ?? [])
  const [adding, setAdding] = useState('')
  const [stage, setStage] = useState<'form' | 'confirm' | 'sending'>('form')
  const [outcome, setOutcome] = useState<Written>()
  // 고치기의 기준 판은 편집을 연 때 본 판이다. 충돌을 알린 뒤에는 그때 보인 지금 판으로 바꾼다.
  const [seen, setSeen] = useState(draft.kind === 'edit' ? draft.pipe : undefined)
  const base = seen?.definition_revision ?? 0
  // 만들기 요청 키는 처음 확인할 때 정하고, 아무것도 만들지 않았다고 확인된 거절 뒤에만 본문을 바꿔 다시 쓴다.
  const key = useRef<string | undefined>(undefined)
  const [focus, setFocus] = useState<string>()
  const list = useRef<HTMLOListElement>(null)
  const review = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    // 맨 끝으로 옮겨 같은 쪽 버튼이 꺼지면 반대쪽 버튼으로 초점을 옮긴다.
    const at = focus?.lastIndexOf(':') ?? -1
    const id = focus?.slice(0, at)
    const way = focus?.slice(at + 1)
    if (id) (list.current?.querySelector<HTMLButtonElement>(`[data-move="${id}:${way}"]:not(:disabled)`) ??
      list.current?.querySelector<HTMLButtonElement>(`[data-move="${id}:${way === 'up' ? 'down' : 'up'}"]`))?.focus()
  }, [focus, order])
  useEffect(() => {
    if (stage === 'confirm') review.current?.focus()
  }, [stage])
  // 복사할 때는 카탈로그를 읽지 못해도 원본의 작업으로 보인다.
  const known = [...catalog, ...tasks.books, ...(start?.playbooks.map(toBook) ?? []).filter((b) => !catalog.some((c) => c.id === b.id))]
  const book = (id: string) => known.find((b) => b.id === id)
  const notes = needs(order, known)
  const locked = outcome?.kind === 'unknown' && draft.kind !== 'edit'
  const changed = !seen || clean(name) !== seen.name || clean(description) !== seen.description ||
    order.join() !== seen.playbooks.map((b) => b.id).join()
  const ready = clean(name) && order.length > 0 && order.length <= limits.playbooks && changed

  function move(at: number, by: number, label: string) {
    const next = [...order]
    ;[next[at], next[at + by]] = [next[at + by], next[at]]
    setOrder(next)
    setFocus(order[at] + label)
  }
  async function send() {
    setStage('sending')
    let result: Written = { kind: 'unknown' }
    try {
      result = await write()
    } finally {
      refresh()
      setOutcome(result)
      if (finished(result)) done(result)
      else setStage('form')
    }
  }
  async function write(): Promise<Written> {
    let result: Written
    if (draft.kind === 'edit') {
      const body = { base_revision: base, name, description, playbooks: order }
      result = await change(host, project, draft.pipe.id, base,
        () => host.request<Pipeline>('/pipelines/' + draft.pipe.id, 'PUT', body),
        (now) => now.name === clean(name) && now.description === clean(description) &&
          now.playbooks.map((b) => b.id).join() === order.join())
      // 다른 판을 보였으면 다음 확인은 그 판을 기준으로 한다(적던 내용은 그대로).
      if (result.kind === 'conflict' || result.kind === 'moved') setSeen(result.pipe)
    } else {
      key.current ||= requestKey()
      result = await create(host, project, draft.kind === 'copy'
        ? { request_key: key.current, name, copy_from: draft.source.id }
        : { request_key: key.current, name, description, playbooks: order })
    }
    return result
  }

  const verb = draft.kind === 'edit' ? 'edit' : 'create'
  if (stage !== 'form')
    return (
      <section className="hv-stack" aria-label="저장 전 확인">
        <h3 ref={review} tabIndex={-1}>{draft.kind === 'edit' ? '이렇게 바꿀까요?' : '이렇게 만들까요?'}</h3>
        {seen ? <Changes before={seen} name={clean(name)} description={clean(description)}
          order={order} book={book} /> : (
          <dl className="hv-facts">
            <dt>이름</dt><dd>{clean(name)}</dd>
            <dt>한 줄 설명</dt><dd>{clean(description) || '(없음)'}</dd>
            <dt>작업 (권장 순서)</dt><dd>{flow(order.map((id) => book(id) ?? { title: '알 수 없는 작업' }))}</dd>
          </dl>
        )}
        {draft.kind === 'copy' && (
          <p>「{draft.source.name}」의 설명과 작업 순서를 가져옵니다. 원본의 내 지침은 가져오지 않습니다. 내 지침은 새로 적습니다.</p>
        )}
        {draft.kind === 'edit' && <p>지금 진행 중인 작업은 시작할 때의 것 그대로 끝납니다. 새로 시작하는 작업부터 적용됩니다.</p>}
        <div className="hv-actions">
          <button className="hv-primary" disabled={stage === 'sending'} onClick={() => void send()}>
            {draft.kind === 'edit' ? '저장' : '만들기'}
          </button>
          <button disabled={stage === 'sending'} onClick={() => setStage('form')}>다시 고치기</button>
        </div>
        {stage === 'sending' && <p role="status">보내는 중…</p>}
      </section>
    )
  return (
    <form className="hv-stack" aria-label={draft.kind === 'edit' ? '파이프라인 고치기' : '새 파이프라인'}
      onSubmit={(e) => {
        e.preventDefault()
        if (ready && !locked) setStage('confirm')
      }}>
      {outcome && <Notice result={outcome} action={verb} kept={!locked} />}
      {locked && (
        <div className="hv-actions">
          <button type="button" onClick={() => void send()}>같은 요청으로 다시 확인</button>
          <button type="button" onClick={cancel}>닫기</button>
          <p className="hv-meta">같은 요청 키로 보내므로 두 개가 생기지 않습니다.</p>
        </div>
      )}
      <fieldset disabled={locked} className="hv-stack">
        <label>
          이름
          <input value={name} required maxLength={limits.name} onChange={(e) => setName(e.target.value)} />
        </label>
        <p className="hv-meta">{name.length}/{limits.name}자</p>
        {draft.kind === 'copy' ? (
          <>
            <p className="hv-meta">「{draft.source.name}」에서 가져올 작업 (권장 순서)</p>
            <p>{flow(draft.source.playbooks)}</p>
            <p className="hv-meta">내 지침은 가져오지 않습니다. 만든 뒤 새로 적습니다.</p>
          </>
        ) : (
          <>
            <label>
              이 파이프라인이 하는 일 (한 줄 설명)
              <input value={description} maxLength={limits.description} onChange={(e) => setDescription(e.target.value)} />
            </label>
            <p className="hv-meta">{description.length}/{limits.description}자</p>
            <h4>작업 순서 <span className="hv-meta">권장 순서</span></h4>
            <p className="hv-meta">
              순서는 CMO 에이전트에게 권장 순서로 전달됩니다. 강제하지 않으며, 꼭 필요한 앞 결과가 없으면 앱이 그 작업의 시작을 거절합니다.
            </p>
            {order.length ? (
              <ol ref={list} className="hv-order">
                {order.map((id, at) => (
                  <li key={id}>
                    <span>{book(id)?.title ?? '알 수 없는 작업'}</span>
                    <span className="hv-owner">{book(id) ? owner(book(id)!.agent) : ''}</span>
                    <span className="hv-actions">
                      <button type="button" data-move={id + ':up'} aria-label={book(id)?.title + ' 위로'} disabled={at === 0}
                        onClick={() => move(at, -1, ':up')}>↑</button>
                      <button type="button" data-move={id + ':down'} aria-label={book(id)?.title + ' 아래로'}
                        disabled={at === order.length - 1} onClick={() => move(at, 1, ':down')}>↓</button>
                      <button type="button" aria-label={book(id)?.title + ' 빼기'}
                        onClick={() => setOrder(order.filter((other) => other !== id))}>빼기</button>
                    </span>
                    {book(id) && <MemberStatus book={book(id)!} />}
                    {notes[id]?.map((note) => <p key={note} className="hv-meta">{note}</p>)}
                  </li>
                ))}
              </ol>
            ) : <p className="hv-meta">작업을 하나 이상 고르세요.</p>}
            <div className="hv-actions">
              <label>
                더할 작업
                <select value={adding} onChange={(e) => setAdding(e.target.value)} disabled={order.length >= limits.playbooks}>
                  <option value="">고르세요</option>
                  {[catalog, tasks.books].map((group, i) => (
                    <optgroup key={i} label={(i ? '내 작업 ' : 'Haven에 있는 작업 ') + group.length + '개'}>
                      {group.filter(b => !order.includes(b.id)).map(b => (
                        <option key={b.id} value={b.id}>{b.title} · {owner(b.agent)}</option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </label>
              <button type="button" disabled={!adding || ![...catalog, ...tasks.books].some(b => b.id === adding)} onClick={() => {
                setOrder([...order, adding])
                setAdding('')
              }}>작업 더하기</button>
              <button type="button" onClick={() => tasks.edit()}>+ 새 작업 만들기</button>
            </div>
            <p className="hv-meta">
              Haven에 있는 작업 {catalog.length}개 · {tasks.list.data ? '내 작업 ' + tasks.books.length + '개' : '내 작업 확인 중'} 중 {limits.playbooks}개까지 고릅니다. 각 작업 안의 단계·검사·승인은 바뀌지 않습니다.
            </p>
          </>
        )}
        <div className="hv-actions">
          <button className="hv-primary" disabled={!ready}>{draft.kind === 'edit' ? '바뀌는 내용 확인' : '만들기 전 확인'}</button>
          <button type="button" onClick={cancel}>취소</button>
        </div>
      </fieldset>
    </form>
  )
}

function Changes({ before, name, description, order, book }: {
  before: Pipeline
  name: string
  description: string
  order: string[]
  book: (id: string) => Book | undefined
}) {
  const old = before.playbooks.map((b) => b.id)
  const added = order.filter((id) => !old.includes(id)).map((id) => book(id)?.title)
  const removed = before.playbooks.filter((b) => !order.includes(b.id)).map((b) => b.title)
  return (
    <dl className="hv-facts">
      {name !== before.name && <><dt>이름</dt><dd><del>{before.name}</del> → <ins>{name}</ins></dd></>}
      {description !== before.description && (
        <><dt>한 줄 설명</dt><dd><del>{before.description || '(없음)'}</del> → <ins>{description || '(없음)'}</ins></dd></>
      )}
      {added.length > 0 && <><dt>더하는 작업</dt><dd>{added.join(', ')}</dd></>}
      {removed.length > 0 && <><dt>빼는 작업</dt><dd>{removed.join(', ')}</dd></>}
      {order.join() !== old.join() && (
        <>
          <dt>지금 순서</dt><dd><del>{flow(before.playbooks)}</del></dd>
          <dt>바꿀 순서</dt><dd><ins>{flow(order.map((id) => book(id) ?? { title: '알 수 없는 작업' }))}</ins></dd>
        </>
      )}
      <dt>지금 판</dt><dd>{summary(before)}</dd>
    </dl>
  )
}
