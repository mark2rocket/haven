import { useContext, useEffect } from 'react'
import { Service, useResource, Wait } from './state'
import { Chip, Sources } from './Research'
import { names, type Run } from './model'

import { moveCard } from './Inbox'
import { firstRequest, historyPath, threadKey, type Messages, type Message, type Thread } from './Threads'
import type { ChatEvent } from './ChatEvents'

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

// 일부 모델은 도구 결과를 설명 뒤에 그대로 붙인다. 잘린 결과나 내부 필드는 말풍선에 옮기지 않는다.
export function recordedReply(text: string, statuses: readonly string[]) {
  // 캠페인명이나 문구에도 도구 이름과 같은 접두어가 쓰인다. Hermes의 오류 문장으로 구분한다.
  if (/\bTool ['"][\w.-]+['"] does not exist(?: in this session)?\./i.test(text)) return ''
  if (!/"(?:run_id|session_id|kanban_task_id|assignee|agent|profile(?:_id|_name)?|playbook(?:_id)?|error)"\s*:/.test(text)) return text
  try {
    const result = JSON.parse(text.slice(text.indexOf('{')))
    if (typeof result.run_id === 'string' && statuses.includes(result.status))
      return '기록 당시 · ' + names[result.status]
  } catch {
    // 응답이 잘렸으면 실행의 현재 상태로 빈 부분을 채우지 않는다.
  }
  return ''
}

export function MessageText({ text, user }: { text: string; user: boolean }) {
  return user ? <p className="hv-prose">{text}</p> : <Answer text={text} />
}

export function Answer({ text }: { text: string }) {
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
export function timestamp(value?: string | number) {
  if (typeof value === 'number') return value < 1e12 ? value * 1000 : value
  return Date.parse(value || '')
}

export function History({ thread, name, events, onTitle, direct }: {
  direct: boolean
  thread: Thread
  name: string
  events: ChatEvent[]
  onTitle: (key: string, title?: string) => void
}) {
  const { runStatuses = [] } = useContext(Service)
  const history = useResource<Messages>(historyPath(thread))
  const key = threadKey(thread)
  useEffect(() => {
    if (!history.data) return
    onTitle(key, history.data.pagination?.has_more ? undefined : direct ? firstRequest(history.data) : '')
  }, [history.data, key, onTitle, direct])
  const worker = !direct && history.data?.messages.some(
    (m) => m.role === 'user' && typeof m.content === 'string' && m.content.startsWith('# Kanban task ')
  )
  const run = useResource<Run>(worker && thread.run_id ? '/runs/' + thread.run_id : null)
  const waiting = !history.data ? history : worker && thread.run_id && !run.data ? run : null
  const rows = (waiting ? [] : history.data!.messages).flatMap((m) => {
    if (!['user', 'assistant'].includes(m.role)) return []
    let content = typeof m.content === 'string' ? m.content : ''
    // 칸반 작업자의 첫 메시지는 경로·다른 카드 기록이 든 자동 지시문이다.
    if (worker && m.role === 'user' && content.startsWith('# Kanban task ')) {
      const request = run.data?.args.request
      content = typeof request === 'string' ? request : run.data?.task_name || names[run.data?.playbook_id || ''] || '위임한 작업'
    }
    const messages: string[] = m.role === 'assistant'
      ? [...submissions(m), content.trim()].map(text => recordedReply(text, runStatuses)).filter(Boolean)
      : [content].filter(text => text.trim())
    return messages.map((text) => ({ role: m.role, content: text, time: timestamp(m.timestamp) }))
  })
  // 메시지의 원래 순서는 보존한다. 비교할 시각이 없는 카드는 세션 끝에 둔다.
  const timeline = rows.map((m, i) => (
    <div key={'message:' + i} className={m.role === 'assistant' ? 'hv-reply' : 'hv-request'}>
      {m.role === 'assistant' && <span aria-hidden="true" className="hv-initial">{name.slice(0, 1)}</span>}
      <div className="hv-bubble">
        {m.role === 'assistant' && <strong className="hv-meta">{name}</strong>}
        <MessageText text={m.content} user={m.role === 'user'} />
      </div>
    </div>
  ))
  const ordered = events.map(e => {
    const at = timestamp(e.time)
    return { ...e, at: Number.isFinite(at) ? at : Infinity }
  }).sort((a, b) => a.at - b.at || (a.seq || 0) - (b.seq || 0))
  ordered.forEach(({ at, card }, i) => {
    const next = rows.findIndex(m => m.time > at)
    timeline.splice(next < 0 ? timeline.length : next + i, 0, card)
  })
  return (
    <div className="hv-history" role="group" aria-label="대화 내용" onKeyDown={moveCard}>
      {waiting && <Wait resource={waiting} />}
      {history.data?.pagination?.has_more && <p>최근 메시지 500개 범위의 대화입니다.</p>}
      {timeline}
      {!waiting && !timeline.length && <p>표시할 대화 내용이 없습니다.</p>}
    </div>
  )
}
