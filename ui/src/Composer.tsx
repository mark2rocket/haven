import { conversations, directLink, type Thread } from './Threads'
import { useContext, useId, useRef, useState } from 'react'
import { Service, useAction } from './state'
import { PipelineStarters } from './Pipelines'

export function Composer({
  name,
  examples,
  brief,
  profile,
  project,
  session,
  initial,
  links, sent
}: {
  examples: boolean
  name: string
  brief: () => void
  profile: string
  project: string
  session?: string
  initial?: string
  links: Thread[]
  sent?: (id: string, profile: string) => void
}) {
  const { host, agents = [], talk } = useContext(Service),
    a = useAction()
  const [text, set] = useState(initial || '')
  const field = useRef<HTMLTextAreaElement>(null)
  const [at, point] = useState(-1)
  const [index, highlight] = useState(0)
  const [mention, address] = useState('')
  const menu = useId()
  const receiver = agents.find(a => a.profile === (mention || profile))
  const reason = (a: typeof receiver) => !a?.installed ? '미설치' : a.disabled ? '꺼짐' : ''
  const showExamples = examples && !mention && !a.busy
  const blocked = reason(receiver)
  const enabled = agents.filter(a => !reason(a))
  const chosen = enabled[index] || enabled[0]
  function pick(target: string) {
    address(target)
    set(text.slice(0, at) + text.slice(at + 1))
    point(-1)
    field.current?.focus()
  }
  function suggest(question: string) {
    set(question)
    field.current?.focus()
  }
  return (
    <>
      {showExamples && <div className="hv-starters">
        <h3>어떤 캠페인을 준비하고 계세요?</h3>
        <div className="hv-actions">
          <button className={text ? undefined : 'hv-primary'} onClick={brief}>브리프 만들기</button>
          <button disabled={!!text} onClick={() => suggest('캠페인 목표를 구체화하고 싶어요. 어떤 것부터 정하면 될까요?')}>목표 정리하기</button>
          <button disabled={!!text} onClick={() => suggest('우리 제품의 핵심 고객을 정하고 싶어요. 필요한 정보를 질문해 주세요.')}>핵심 고객 찾기</button>
        </div>
        <PipelineStarters disabled={!!text} fill={suggest} />
      </div>}
      <form className="hv-composer"
        onSubmit={(e) => {
          e.preventDefault()
          if (!text.trim() || !receiver || blocked || at >= 0) return
          void a.act(async () => {
            if (!host.chat) throw Error('채팅에 연결할 수 없습니다.')
            const target = receiver.profile
            const prior = mention ? conversations(links.filter(t => directLink(t) &&
              t.project_id === project && t.agent === target))[0]?.session_id : session
            talk?.(target)
            try {
              const id = await host.chat({ project, profile: target, session: prior, text })
              set('')
              address('')
              sent?.(id, target)
            } finally {
              talk?.(undefined)
            }
          })
        }}
      >
        {at >= 0 && <div className="hv-mentions" role="listbox" id={menu} aria-label="받을 에이전트">
          {agents.map(agent => <button key={agent.id} type="button" role="option" tabIndex={-1}
            id={menu + agent.id} aria-selected={chosen === agent} disabled={!!reason(agent)}
            aria-disabled={!!reason(agent)} onMouseDown={e => e.preventDefault()} onClick={() => pick(agent.profile)}>
            {agent.name}{reason(agent) && ' · ' + reason(agent)}
          </button>)}
        </div>}
        <div className="hv-row">
          {mention && <button type="button" disabled={a.busy} aria-label="지목 해제"
            onClick={() => { address(''); field.current?.focus() }}>@{receiver?.name} ×</button>}
          <textarea ref={field} aria-label="메시지" placeholder={(receiver?.name || name) + '에게 말하기…'}
            rows={1} required value={text} disabled={a.busy} aria-describedby={menu + 'hint'}
            aria-controls={at >= 0 ? menu : undefined} aria-haspopup="listbox"
            aria-activedescendant={at >= 0 && chosen ? menu + chosen.id : undefined}
            onBlur={() => point(-1)}
            onChange={e => {
              const { value, selectionStart } = e.target
              set(value)
              const before = value.slice(0, selectionStart)
              point(/(?:^|\s)@$/.test(before) ? selectionStart - 1 : -1)
              highlight(0)
            }}
            onKeyDown={e => {
              if (at < 0 || e.nativeEvent.isComposing) return
              if (e.key === 'Escape') point(-1)
              else if (e.key === 'Enter' && chosen) pick(chosen.profile)
              else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                const n = enabled.length
                if (n) highlight((index + (e.key === 'ArrowDown' ? 1 : -1) + n) % n)
              } else return
              e.preventDefault()
            }} />
          {!showExamples && receiver?.id === 'cmo' && <button type="button" onClick={brief}>브리프 시작</button>}
          <button className="hv-primary" disabled={a.busy || !!blocked || !text.trim() || at >= 0}>보내기</button>
        </div>
        <p id={menu + 'hint'} className="hv-meta" aria-live="polite">
          {receiver?.name || name}에게 보냅니다{blocked && ' · ' + blocked}
          {receiver?.id === 'cmo' ? ' · @로 에이전트 지목' : ' · 수정은 CMO 에이전트에게 말하거나 산출물의 수정 요청으로'}
        </p>
        {a.busy && <p role="status">답변을 기다리고 있습니다…</p>}
        {a.feedback}
      </form>
    </>
  )
}
