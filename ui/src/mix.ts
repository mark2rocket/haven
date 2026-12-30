import { useContext, useEffect, useState } from 'react'
import { Service } from './state'
import type { Enums } from './enums'
import type { Violation } from './model'
import type { Failure } from './Validation'

export const shares = ['share', 'min_share', 'max_share'] as const
export const rates = ['cpm', 'ctr', 'cvr', 'aov', 'incrementality'] as const
export const outcomes = ['conversions', 'cpa', 'impressions', 'clicks', 'revenue', 'roas', 'incremental_conversions', 'icpa', 'incremental_revenue', 'iroas'] as const

// 배분·증분 지표를 같은 단위의 대시보드 지표에 대응시킨다.
export const planMetrics = {
  budget: 'spend', unallocated: 'spend', share_total: 'ctr',
  conversions: 'forecastConversions', cpa: 'cpa', impressions: 'impressions', clicks: 'clicks',
  revenue: 'revenue', roas: 'roas', incremental_conversions: 'forecastConversions',
  icpa: 'cpa', incremental_revenue: 'revenue', iroas: 'roas'
} as const
export type Rate = typeof rates[number]
type Given = {
  source: Enums['assumption_source']
  value: number
  evidence_id?: string | null
  date_from?: string | null
  date_to?: string | null
}
export interface Row {
  channel: string
  share: number
  min_share: number | null
  max_share: number | null
  assumptions: Record<Rate, Given | null>
}
type Allocation = {
  rows: { channel: string; budget: number; share: number }[]
  share_total: number
  allocated: number
  unallocated: number
  warnings: Violation[]
}
export type Result = Record<string, number | null>
interface Forecast {
  rows: ({ channel: string } & Record<string, string | number | null>)[]
  total: Result
  warnings: Violation[]
}
export interface Plan {
  currency: string
  total_budget: number
  channels: Row[]
  period: { start: string; end: string } | null
  allocation: Allocation
  forecast: Forecast
  calculators: Record<string, { id: string; version: string }>
  rationale: { summary: string; channels: { channel: string; reason: string }[] }
}

export function numeric(text: string) {
  const n = Number(text)
  if (!/^-?(?:\d+\.?\d*|\.\d+)$/.test(text) || !Number.isFinite(n))
    throw Error('숫자와 소수점으로 입력하세요.')
  // JSON 수로 보내는 과정에서 끝자리가 사라진 입력은 서버가 원래 자릿수를 확인할 수 없다.
  const normalized = text.replace(/^(-?)0+(?=\d)/, '$1').replace(/^(-?)\./, '$10.').replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
  if (normalized !== String(n) && normalized !== '-0') throw Error('범위 또는 소수 자릿수를 확인하세요.')
  return n
}

export type Edits = Record<string, string>
export function prepare(plan: Plan, edits: Edits) {
  const patch: Record<string, unknown> = {}
  const changes: Record<string, unknown>[] = []
  const total = edits.total_budget === undefined ? plan.total_budget : numeric(edits.total_budget)
  if (total !== plan.total_budget) patch.total_budget = total
  const channels = plan.channels.map((old, i) => {
    const row = { ...old, assumptions: { ...old.assumptions } }
    const changed: Record<string, unknown> = {}
    const assumptions: Record<string, number | null> = {}
    for (const key of shares) {
      const text = edits[i + key]
      if (text === undefined) continue
      const value = text === '' && key !== 'share' ? null : numeric(text)
      if (value === old[key]) continue
      if (key === 'share') row.share = value!
      else row[key] = value
      changed[key] = value
    }
    for (const key of rates) {
      const text = edits[i + key]
      if (text === undefined) continue
      const value = text === '' && ['incrementality', 'aov'].includes(key) ? null : numeric(text)
      if (value === (old.assumptions[key]?.value ?? null)) continue
      row.assumptions[key] = value === null ? null : { value, source: 'user_input' }
      assumptions[key] = value
    }
    if (Object.keys(assumptions).length) changed.assumptions = assumptions
    if (Object.keys(changed).length) changes.push({ channel: row.channel, ...changed })
    return row
  })
  if (changes.length) patch.channels = changes
  return { total, channels, patch, dirty: !!Object.keys(patch).length }
}

type Draft = ReturnType<typeof prepare>
type Computed = Pick<Plan, 'allocation' | 'forecast'>
export function usePreview(plan: Plan, edits: Edits) {
  const { host } = useContext(Service)
  const [response, set] = useState<{ edits: Edits; result?: Computed; error?: Failure }>()
  const [attempt, retry] = useState(0)
  // 버전 내용은 불변이다. 이벤트로 같은 버전을 다시 읽어도 요청을 반복하지 않는다.
  const [initial] = useState(plan)
  let draft: Draft | undefined
  let inputError: Failure | undefined
  try { draft = prepare(initial, edits) } catch (e) { inputError = e as Failure }
  useEffect(() => {
    if (!draft?.dirty) return
    const { total, channels } = draft
    const currency = initial.currency
    let active = true
    async function calculate() {
      const { output: allocation } = await host.request<{ output: Allocation }>('/calc/mix.allocate', 'POST', {
        input: { currency, total_budget: total, channels: channels.map(({ assumptions, ...row }) => row) }
      })
      if (!active) return
      const input = {
        currency, channels: channels.map(({ channel, assumptions }) => ({
          channel, budget: allocation.rows.find(row => row.channel === channel)!.budget,
          assumptions: Object.fromEntries(rates.map(key => {
            const given = assumptions[key]
            return [key, given && { value: given.value, source: given.source }]
          }))
        }))
      }
      const { output: forecast } = await host.request<{ output: Forecast }>('/calc/mix.forecast', 'POST', { input })
      if (active) set({ edits, result: { allocation, forecast } })
    }
    const timer = setTimeout(() => {
      calculate().catch(error => { if (active) set({ edits, error }) })
    }, 160)
    return () => { active = false; clearTimeout(timer) }
  }, [host, initial, edits, attempt])
  const current = response?.edits === edits ? response : undefined
  return {
    draft, result: draft?.dirty ? current?.result : draft && initial,
    error: inputError || current?.error,
    retry: current?.error && (() => { set(undefined); retry(n => n + 1) })
  }
}
