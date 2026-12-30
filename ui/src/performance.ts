import wholeCurrencies from '../../plugin/haven_marketing/folders/whole-currencies.json'

export type Period = { date_from: string; date_to: string }
export type SourceFile = { evidence_id: string; file_name: string }
export type Channels = Record<string, { label: string }>
export const range = (p: Period) => p.date_from + ' ~ ' + p.date_to
export const media = (channels: Channels, id: string) => channels[id]?.label || '매체 이름 확인 불가'

export const columns = ['spend', 'impressions', 'clicks', 'conversions', 'cpa', 'roas'] as const
type Metric = typeof columns[number] | 'cpm' | 'ctr' | 'cvr' | 'aov' | 'revenue'
export type Values = Record<Metric, number | null>
export type Output = {
  currency: string
  period: Period
  total: Values
  rows: (Values & { channel: string })[]
  daily: (Values & { date: string })[]
  weekly: (Values & { week_start: string })[]
  campaigns: (Values & { campaign: string; channel: string })[]
  warnings: { field: string; kind: string; value: number | null }[]
}
export type Performance = {
  state: 'ready' | 'empty' | 'overlap'
  currency: string
  files: SourceFile[]
  excluded: SourceFile[]
  currency_mismatch: SourceFile[]
  damaged: SourceFile[]
  available: Period | null
  period: Period | null
  overlaps: (Period & { channel: string; evidence_ids: string[] })[]
  output: Output | null
}
export type RecordData = {
  files: { evidence_id: string }[]
  unused_files: { file_name: string; reason: 'excluded' | 'currency_mismatch' | 'damaged' }[]
  period: Period
  output: Output
}

// Intl의 기본 반올림은 절반에서 0과 먼 쪽으로 올린다. 계산기 금액은 최대 소수 두 자리다.
const whole = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 0 })
const decimal = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 })
const percent = new Intl.NumberFormat('ko-KR', { style: 'percent', maximumFractionDigits: 2 })
export function formatMetric(key: Metric | 'forecastConversions', value: number | null, currency: string) {
  if (value == null) return '—'
  if (key === 'ctr' || key === 'cvr') return percent.format(value)
  if (key === 'roas') return decimal.format(value) + '배'
  if (key === 'forecastConversions') return '약 ' + whole.format(value) + '건'
  if (key === 'conversions') return decimal.format(value) + '건'
  if (key === 'impressions' || key === 'clicks') return decimal.format(value)
  const money = wholeCurrencies.includes(currency) ? whole : decimal
  return money.format(value) + (currency === 'KRW' ? '원' : ' ' + currency)
}
