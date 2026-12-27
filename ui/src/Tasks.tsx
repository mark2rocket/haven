import { createContext, useContext, useRef } from 'react'
import { useResource, Wait } from './state'
import { Drawer, Heading } from './PipelineDetail'
import { TaskEditor } from './TaskEditor'
import type { Book, Playbook } from './pipeline'

export interface Fields {
  name: string
  agent: string
  instruction: string
  sections: string[]
  reads: string[]
}
export interface Revision extends Fields {
  revision: number
  archived: boolean
}
type Listed = Revision & { id: string; member?: string }
export type Task = Listed & { revisions: Revision[] }
export interface Catalog {
  tasks: (Listed | { id: string; definition_error: string })[]
  agents: { id: string; name: string }[]
  read_types: string[]
  limits: { name: number; instruction: number; sections: number; title: number }
}
export type TaskDraft = { fields: Fields; base: number; key?: string; unconfirmed?: boolean }
export const TaskDrafts = createContext<Map<string, TaskDraft>>(null!)
export const Tasks = createContext<{
  list: ReturnType<typeof useResource<Catalog>>
  books: Book[]
  edit: (id?: string) => void
}>(null!)

export type Selection = { id: string; visit: number }
export function TaskArea({ ask, selected, select, children, panels }: {
  ask: (prompt: string) => void
  selected?: Selection
  select: (target?: Selection) => void
  children: React.ReactNode
  panels: React.ReactNode
}) {
  const list = useResource<Catalog>('/custom-tasks?include_archived=true')
  const last = useRef<Catalog>(undefined)
  if (list.data) last.current = list.data
  const catalog = list.data ?? last.current
  const serial = useRef(0)
  const trigger = useRef<HTMLElement | null>(null)
  function edit(id = '') {
    trigger.current = document.activeElement as HTMLElement
    select({ id, visit: ++serial.current })
  }
  function close() {
    select(undefined)
    window.setTimeout(() => trigger.current?.focus(), 0)
  }
  const books = list.data?.tasks.flatMap((t): Book[] =>
    'member' in t && t.member && !t.archived ? [{
      id: t.member, title: t.name, agent: t.agent, produces: ['custom_result'],
      requires: t.reads.map(type => ({ type, state: 'effective' }))
    }] : []) ?? []
  return <Tasks.Provider value={{ list, edit, books }}>
    <div className="hv-split">
      {children}
      <div style={{ display: selected ? 'none' : 'contents' }}>{panels}</div>
      {selected && <Drawer key={selected.visit} label="작업 칸" close={close}>
        {!list.data && <Wait resource={list} />}
        {catalog && <LoadTask id={selected.id} catalog={catalog} ask={ask} close={close} />}
      </Drawer>}
    </div>
  </Tasks.Provider>
}

function LoadTask({ id, catalog, ask, close }: { close: () => void; id: string; catalog: Catalog; ask: (prompt: string) => void }) {
  const detail = useResource<Task>(id ? '/custom-tasks/' + id : null, false)
  if (id && !detail.data) return <><Heading text="내 작업" close={close} /><Wait resource={detail} /></>
  return <TaskEditor close={close} key={id} initial={detail.data} catalog={catalog} ask={ask} />
}

export function TaskList({ owner }: { owner: (id: string) => string }) {
  const { list, edit } = useContext(Tasks)
  const catalog = list.data
  const drafts = useContext(TaskDrafts)
  if (!catalog) return <Wait resource={list} />
  const rows = catalog.tasks.filter((t): t is Listed => !('definition_error' in t))
  const archived = rows.filter(t => t.archived)
  const row = (t: Listed) => <button className="hv-sheet" key={t.id} onClick={() => edit(t.id)}>
    <strong>{t.name}</strong>
    <span className="hv-meta">{owner(t.agent) || '담당 확인 불가'} · {t.revision}판</span>
    {drafts.has(t.id) && <span>저장하지 않은 글입니다</span>}
  </button>
  return <section className="hv-stack" aria-label="내 작업">
    <h3>내 작업</h3>
    {!rows.length && <p>주간 보고처럼 자주 맡기는 일을 직접 만들어 두세요. 여러 파이프라인에 담고 CMO 에이전트에게 요청할 수 있습니다.</p>}
    <div className="hv-pipelines">
      {rows.filter(t => !t.archived).map(row)}
      <button className="hv-sheet" onClick={() => edit()} aria-label="+ 새 작업 만들기">
        <strong>+ 새 작업 만들기</strong>
        {drafts.has('') && <span>저장하지 않은 글입니다</span>}
      </button>
    </div>
    {archived.length > 0 && <details>
      <summary>보관한 내 작업 {archived.length}개</summary>
      <div className="hv-pipelines" aria-label="보관한 내 작업">{archived.map(row)}</div>
    </details>}
    {catalog.tasks.map(t => 'definition_error' in t && <p key={t.id} role="alert">{t.definition_error}</p>)}
  </section>
}

export function MemberStatus({ book }: { book: Playbook | Book }) {
  const { edit } = useContext(Tasks)
  if (book.available !== false) return null
  return book.unavailable_reason === '보관됨'
    ? <p>보관된 내 작업 · <button type="button" onClick={() => edit(book.id.slice('custom.run:'.length))}>되살리러 가기</button></p>
    : <p>읽을 수 없는 내 작업</p>
}
