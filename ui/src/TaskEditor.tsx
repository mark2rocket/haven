import { useContext, useEffect, useId, useState } from 'react'
import { names } from './model'
import { Heading } from './PipelineDetail'
import { requestKey } from './pipelineWrite'
import { Service } from './state'
import { TaskDrafts, type Catalog, type Fields, type Revision, type Task } from './Tasks'

const empty: Fields = { name: '', agent: '', instruction: '', sections: [''], reads: [] }
function fields({ name, agent, instruction, sections, reads }: Fields): Fields {
  return { name, agent, instruction, sections, reads }
}
function same(a: Fields, b: Fields) {
  return JSON.stringify(fields(a)) === JSON.stringify(fields(b))
}
function validate(value: Fields, { limits, agents }: Catalog) {
  const errors: Partial<Record<keyof Fields, string>> = {}
  const sections = value.sections.map(s => s.normalize('NFC').trim())
  if (!value.name.trim() || [...value.name.trim().normalize('NFC')].length > limits.name)
    errors.name = '이름을 ' + limits.name + '자 이내로 적어 주세요.'
  if (!agents.some(a => a.id === value.agent)) errors.agent = '맡을 에이전트를 골라 주세요.'
  if (!value.instruction.trim() || [...value.instruction].length > limits.instruction)
    errors.instruction = '지시를 ' + limits.instruction + '자 이내로 적어 주세요.'
  if (sections.length > limits.sections) errors.sections = '항목은 ' + limits.sections + '개까지 적을 수 있습니다.'
  else if (sections.some(s => !s)) errors.sections = '빈 줄 없이 한 줄에 한 항목씩 적어 주세요.'
  else if (new Set(sections).size !== sections.length) errors.sections = '겹치는 항목 이름을 바꿔 주세요.'
  else if (sections.some(s => [...s].length > limits.title)) errors.sections = '항목 이름은 ' + limits.title + '자 이내로 적어 주세요.'
  return errors
}

function Preview({ row, catalog }: { row: Revision; catalog: Catalog }) {
  return <div className="hv-sheet">
    <strong>{row.name} · {row.revision}판{row.archived && ' · 보관됨'}</strong>
    <span>{catalog.agents.find(a => a.id === row.agent)?.name || '담당 확인 불가'}</span>
    <p className="hv-prose">{row.instruction}</p>
    <p>결과물 틀 · {row.sections.join(' → ')}</p>
    <p>읽을 자료 · {row.reads.map(t => names[t]).join(', ') || '없음'}</p>
  </div>
}

export function TaskEditor({ initial, catalog, ask, close }: {
  close: () => void
  initial?: Task
  catalog: Catalog
  ask: (prompt: string) => void
}) {
  const { host, refresh } = useContext(Service)
  const drafts = useContext(TaskDrafts)
  const [task, setTask] = useState(initial)
  const id = task?.id ?? ''
  const base = task?.revision ?? 0
  const [draft, setDraft] = useState(() => drafts.get(id))
  const value = draft?.fields ?? task ?? empty
  const [touched, touch] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [history, toggle] = useState(false)
  const [past, pick] = useState<number>()
  const [conflict, compare] = useState<'new' | 'shown' | 'unread' | undefined>(
    draft && draft.base !== base ? 'new' : undefined)
  const [error, report] = useState('')
  const [saved, notify] = useState('')
  const blocked = busy || confirm || conflict === 'new' || conflict === 'unread'
  const errors = validate(value, catalog)
  const remaining = catalog.limits.instruction - [...value.instruction].length
  const field = /항목/.test(error) ? 'sections' : /이름/.test(error) ? 'name' : /에이전트/.test(error) ? 'agent'
    : /지시/.test(error) ? 'instruction' : /자료/.test(error) ? 'reads' : undefined
  function issue(key: keyof Fields) {
    if (field === key) return error
    const typed = key === 'sections' ? value.sections.join('\n') : value[key].length
    if (draft && (task || touched.includes(key) || typed)) return errors[key]
  }
  const prefix = useId()
  const alert = (key: keyof Fields) => issue(key) && <span id={prefix + key} role="alert">{issue(key)}</span>
  function feedback(key: keyof Fields, hint?: string) {
    const invalid = !!issue(key)
    const ids = [hint, invalid && prefix + key].filter(Boolean).join(' ')
    return { 'aria-invalid': invalid, 'aria-describedby': ids || undefined }
  }
  const path = '/custom-tasks' + (id ? '/' + id : '')

  // 다시 연 작업과 충돌 뒤 읽은 판 모두 실제로 같은 글일 때만 초안을 정리한다.
  const matched = task && draft && draft.base < task.revision && same(draft.fields, task)
  useEffect(() => {
    if (!matched || !task) return
    if (drafts.get(id) === draft) drafts.delete(id)
    setDraft(undefined)
    compare(undefined)
    notify(task.revision + '판의 내용이 적던 글과 같습니다.')
    refresh()
  }, [drafts, id, task, draft, matched, refresh])

  function discard() {
    if (drafts.get(id) === draft) drafts.delete(id)
    setDraft(undefined)
    touch([])
    compare(undefined)
    report('')
  }

  function edit(patch: Partial<Fields>) {
    const next = { fields: { ...fields(value), ...patch }, base: draft?.base ?? base, unconfirmed: draft?.unconfirmed }
    report('')
    notify('')
    if (same(next.fields, task ?? empty)) {
      discard()
      return
    }
    touch(keys => [...new Set([...keys, ...Object.keys(patch)])])
    drafts.set(id, next)
    setDraft(next)
  }

  async function latest(failure?: string) {
    setBusy(true)
    const now = await host.request<Task>(path).catch(() => undefined)
    setBusy(false)
    if (!now) {
      compare('unread')
      report(failure || '최신 판을 읽지 못했습니다.')
      return
    }
    report('')
    if (now.revision === base) {
      compare(undefined)
      report(failure ?? '')
      return
    }
    setTask(now)
    compare(failure ? 'new' : 'shown')
  }

  async function save(flip = false) {
    if (busy) return
    setBusy(true)
    setConfirm(false)
    notify('')
    report('')
    // 만들기 응답이 유실돼도 같은 본문을 다시 보내면 하나만 생긴다.
    if (!task && draft && !draft.key) draft.key = requestKey()
    try {
      const result = flip
        ? await host.request<Task>(path + (task?.archived ? '/restore' : '/archive'), 'POST', { base_revision: base })
        : await host.request<Task>(path, task ? 'PUT' : 'POST', {
          ...fields(value), ...(task ? { base_revision: base } : { request_key: draft!.key })
        })
      if (!flip) discard()
      setTask(result)
      toggle(false)
      pick(undefined)
      notify(result.revision + '판으로 ' + (flip ? result.archived ? '보관했습니다.' : '되살렸습니다.' : '저장했습니다.'))
    } catch (e) {
      const { status, message } = e as Error & { status?: number }
      if (status === 409 && task) await latest(message)
      else if (status && status < 500) report(message)
      else {
        if (task && draft && !flip && drafts.get(id) === draft) {
          const pending = { ...draft, unconfirmed: true }
          drafts.set(id, pending)
          setDraft(pending)
        }
        report('저장 결과를 확인하지 못했습니다. 판 기록이나 목록을 확인해 주세요.')
      }
    } finally {
      setBusy(false)
      refresh()
    }
  }
  const verb = task?.archived ? '되살리기' : '보관하기'
  return <>
    <Heading text={task ? '내 작업' : '새 작업 만들기'} close={close} />
    {task && <div className="hv-between">
      <strong>{task.name} · {base}판{task.archived && ' · 보관됨'}</strong>
      {!task.archived && !draft && <button onClick={() => ask('「' + task.name + '」 작업을 시작해 주세요.')}>CMO 에이전트에게 요청</button>}
    </div>}
    {task && !task.archived && !draft && <p className="hv-meta">채팅에 요청 문장을 채웁니다. 내용을 확인하고 보내세요.</p>}
    {saved && <p role="status">{saved}</p>}
    {task && !task.archived && draft && <p className="hv-meta">진행 중인 실행은 시작할 때의 내용으로 끝까지 갑니다.</p>}
    {draft && <div className="hv-between">
      <span role="status">저장하지 않은 글입니다</span>
      <button disabled={busy} onClick={discard}>적던 글 버리기</button>
    </div>}
    {error && !field && <p role="alert">{error}</p>}
    {conflict && task && !matched && <section className="hv-stack">
      {conflict !== 'unread' && <p role="alert">
        {draft?.unconfirmed ? '저장 결과를 확인하지 못한 사이 판이 바뀌었습니다.' : '다른 창에서 먼저 저장했습니다.'} 최신 판과 비교한 뒤 저장하세요.
      </p>}
      {conflict === 'shown' ? <Preview row={task} catalog={catalog} />
        : <button disabled={busy} onClick={() => conflict === 'new' ? compare('shown') : void latest()}>최신 판 보기</button>}
    </section>}
    <fieldset disabled={busy || confirm || task?.archived} className="hv-stack">
      <div className="hv-fields">
        <label>이름
          <input aria-label="이름" value={value.name} onChange={e => edit({ name: e.target.value })} {...feedback('name')} />
          {alert('name')}
        </label>
        <label>맡을 에이전트
          <select aria-label="맡을 에이전트" value={value.agent} onChange={e => edit({ agent: e.target.value })} {...feedback('agent')}>
            <option value="">고르세요</option>
            {value.agent && errors.agent && <option value={value.agent} disabled>지금은 맡길 수 없음</option>}
            {catalog.agents.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
          {alert('agent')}
        </label>
      </div>
      <label>
        <span className="hv-between">무엇을 하는 작업인가 <span id="task-count" className="hv-meta">{remaining}자 남음</span></span>
        <textarea aria-label="무엇을 하는 작업인가" {...feedback('instruction', 'task-count')}
          value={value.instruction} onChange={e => edit({ instruction: e.target.value })} />
        {alert('instruction')}
      </label>
      <label>
        <span>결과물 틀 <span className="hv-meta" id="task-lines">한 줄에 하나 · 1~{catalog.limits.sections}개</span></span>
        <textarea aria-label="결과물 틀" {...feedback('sections', 'task-lines')}
          value={value.sections.join('\n')} onChange={e => edit({ sections: e.target.value.split('\n') })} />
        {alert('sections')}
      </label>
      <strong>읽을 자료 <span className="hv-meta">선택 · 프로젝트에서 확정한 결과</span></strong>
      <div className="hv-actions" role="group" aria-label="읽을 자료" {...feedback('reads')}>
        {catalog.read_types.map(t => <label key={t} className="hv-check">
          <input type="checkbox" checked={value.reads.includes(t)} onChange={e => edit({
            reads: e.target.checked ? [...value.reads, t] : value.reads.filter(r => r !== t)
          })} />{names[t]}
        </label>)}
        {alert('reads')}
      </div>
      <p className="hv-lock">순서는 고정입니다: 에이전트가 쓴다 → 기본 검사 → CMO 검수 → 내 승인.</p>
    </fieldset>
    <div className="hv-actions">
      {!task?.archived && <button className="hv-primary" disabled={blocked || !draft || !!Object.keys(errors).length}
        onClick={() => void save()}>저장</button>}
      {task && <>
        <button aria-expanded={history} disabled={busy} onClick={() => toggle(!history)}>판 기록</button>
        <button disabled={blocked || (!!draft && !task.archived)} onClick={() => setConfirm(true)}>{verb}</button>
      </>}
    </div>
    {confirm && <section className="hv-stack">
      <p>「{task?.name}」 작업을 {task?.archived ? '되살릴까요?' : '보관할까요?'} 기록과 결과는 남습니다. 진행 중인 실행은 시작할 때의 내용으로 끝까지 갑니다.</p>
      <div className="hv-actions">
        <button disabled={busy} onClick={() => void save(true)}>{verb} 확인</button>
        <button onClick={() => setConfirm(false)}>취소</button>
      </div>
    </section>}
    {history && task && <section className="hv-stack" aria-label="판 기록">
      <p>이전 판을 고른 뒤 저장하면 새 판이 됩니다. 진행 중인 실행은 시작할 때의 내용으로 끝까지 갑니다.</p>
      {task.revisions.map(row => <div className="hv-stack" key={row.revision}>
        <button aria-expanded={past === row.revision} onClick={() => pick(past === row.revision ? undefined : row.revision)}>
          {row.revision}판 보기</button>
        {past === row.revision && <>
          <Preview row={row} catalog={catalog} />
          {row.revision !== base && !task.archived && <button disabled={blocked || !!draft || same(row, task)}
            onClick={() => { edit(fields(row)); toggle(false) }}>이 판으로 되돌리기</button>}
        </>}
      </div>)}
    </section>}
  </>
}
