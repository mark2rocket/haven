import { useContext } from 'react'
import { useResource, Wait } from './state'
import { Chip, Sources } from './Research'
import { names, type Run } from './model'

interface Message {
  role: string
  content: string | null
  tool_calls?: { function?: { name: string; arguments: string } }[]
}
interface Thread {
  agent: string
  session_id: string
  run_id: string | null
}

function submissions(m: Message) {
  return (m.tool_calls || []).flatMap((call) => {
    const fn = call.function
    if (fn?.name !== 'haven_submit') return []
    try {
      const result = JSON.parse(fn.arguments)?.result
      if (Array.isArray(result?.questions))
        return result.questions.filter((q: unknown) => typeof q === 'string')
      if (typeof result?.summary === 'string') return [result.summary]
    } catch {
      // Hermes가 일부만 보낸 도구 인자는 원문으로 노출하지 않는다.
    }
    return []
  })
}

function Text({ text }: { text: string }) {
  const { list } = useContext(Sources)
  return (
    <p className="hv-prose">
      {text.split(/(\[E:[\w-]+\])/).map((part, i) => {
        const id = part.slice(3, -1)
        if (i % 2 === 0) return part
        return list.some((e) => e.id === id) ? (
          <Chip key={i} source={{ id }} />
        ) : (
          <span key={i} className="hv-chip">
            ⚠ 깨진 출처
          </span>
        )
      })}
    </p>
  )
}
export function History({ thread, name }: { thread: Thread; name: string }) {
  const path =
    '/api/sessions/' +
    encodeURIComponent(thread.session_id) +
    '/messages?profile=' +
    encodeURIComponent(thread.agent) +
    '&inline_images=false'
  const history = useResource<{ messages: Message[]; pagination?: { has_more: boolean } }>(path)
  const worker = history.data?.messages.some(
    (m) => m.role === 'user' && typeof m.content === 'string' && m.content.startsWith('# Kanban task ')
  )
  const run = useResource<Run>(worker && thread.run_id ? '/runs/' + thread.run_id : null)
  if (!history.data) return <Wait resource={history} />
  if (worker && thread.run_id && !run.data) return <Wait resource={run} />
  const rows = history.data.messages.flatMap((m) => {
    if (!['user', 'assistant'].includes(m.role)) return []
    let content = typeof m.content === 'string' ? m.content.trim() : ''
    // 칸반 작업자의 첫 메시지는 경로·다른 카드 기록이 든 자동 지시문이다.
    if (worker && m.role === 'user' && content.startsWith('# Kanban task ')) {
      const request = run.data?.args.request
      content = typeof request === 'string' ? request : names[run.data?.playbook_id || ''] || '위임한 작업'
    }
    if (m.role === 'assistant' && /[{]\s*"run_id"\s*:/.test(content)) {
      content = run.data ? '실행 상태 · ' + names[run.data.status] : '도구 호출을 마쳤습니다.'
    }
    const messages: string[] = m.role === 'assistant' ? submissions(m) : []
    if (content) messages.push(content)
    return messages.map((text) => ({ role: m.role, content: text }))
  })
  return (
    <div className="hv-stack" aria-label="대화 내용">
      {history.data.pagination?.has_more && <p>최근 메시지 500개 범위의 대화입니다.</p>}
      {rows.map((m, i) => (
        <div key={i} className="hv-sheet">
          <strong>{m.role === 'assistant' ? name : '요청'}</strong>
          <Text text={m.content} />
        </div>
      ))}
      {!rows.length && <p>표시할 대화 내용이 없습니다.</p>}
    </div>
  )
}
