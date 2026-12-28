import { useContext } from 'react'
import { agentMessage, names, type Violation } from './model'
import { Service, useResource } from './state'

type Vocabulary = Record<string, { label: string }>
export function useVocab(project: string | null) {
  return useResource<{
    effective: {
      channels: Vocabulary
      placements: Record<string, Vocabulary>
      targeting_keys: Vocabulary
      bid_strategies: Vocabulary
      cta: Vocabulary
    }
  }>(project ? '/contracts/channel_vocab?project=' + project : null, false)
}

export type Failure = Error & {
  status?: number
  violations?: (Violation & { line?: number; column?: string })[]
  problems?: string[]
}

export const metric = (key: string) => key === 'incrementality' ? '증분 계수' : names[key]

// 계약 위반 문장에도 JSON 경로와 계산기 필드명이 포함된다.
export function explain(text: string) {
  return text.replace(/L([0-3])\b/g, (_, level) => ['출처 없음', '저장만 됨', '원문 대조', '사람 확인'][level])
    .replace(/\/variants\/(\d+)/g, (_, i) => '변형 ' + (Number(i) + 1))
    .replace(/\/kpis\/(\d+)/g, (_, i) => '핵심 지표 ' + (Number(i) + 1)).replace(/\/(?:channels|rows)\/(\d+)/g, (_, i) => (Number(i) + 1) + '행')
    .replace(/\/([a-z_]+)/g, (_, key) => ' · ' + (metric(key) || '입력값'))
    .replace(/\b[a-z][a-z_.]*\b/g, key => Object.hasOwn(names, key) ? metric(key) : key)
    .replace(/^ · /, '')
    .replace(/is greater than the maximum of (\S+)/g, '은 상한 $1 초과입니다.')
    .replace(/is less than the minimum of (\S+)/g, '은 하한 $1 미만입니다.')
}
export function Issues({ error }: { error?: Failure }) {
  const { agents } = useContext(Service)
  if (!error) return null
  const { violations, problems, message } = error
  const details = violations?.map(v => {
    const where = v.line ? v.line + '줄' : ''
    const label = v.column ? names[v.column] : v.field === '/' ? '' : explain(v.field)
    return [where, label, v.kind === 'vocab' ? '등록되지 않은 채널입니다.' : explain(v.message),
      typeof v.value === 'string' ? v.value : ''].filter(Boolean).join(' · ')
  }) || problems?.map(explain)
  const joined = violations?.map(v => v.field + ': ' + v.message).join('; ') || problems?.join('; ')
  return <div role="alert">
    {message !== joined && <p>{explain(agentMessage(message, agents))}</p>}
    {problems && <p>숫자의 자릿수와 범위를 확인하세요.</p>}
    {violations && <p>저장 조건을 확인하세요.</p>}
    {details?.map((line, i) => <p key={i}>{line}</p>)}
  </div>
}

export function Warnings({ items, compact, expanded }: { items?: Violation[]; compact?: boolean; expanded?: boolean }) {
  if (!items?.length) return null
  const list = items.map((item, i) => <p key={i}>
    {item.field && item.field !== '/' && explain(item.field) + ' · '}{explain(item.message)}
  </p>)
  const guesses = items.filter(x => x.kind === 'llm_guess').length
  const title = '⚠ 경고 ' + items.length + '건' + (guesses ? ' · 추정 ' + guesses + '건' : '')
  return compact ? <details open={expanded}><summary>{title}</summary>{list}</details> :
    <div><strong>{title}</strong>{list}</div>
}
