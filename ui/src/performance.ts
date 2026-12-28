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

// 계산기에 맡긴 소수 자릿수를 통화별 기본 자릿수로 다시 반올림하지 않는다.
const number = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 20 })
const percent = new Intl.NumberFormat('ko-KR', { style: 'percent', maximumFractionDigits: 20 })
export function formatMetric(key: Metric, value: number | null, currency: string) {
  if (value == null) return '—'
  if (key === 'ctr' || key === 'cvr') return percent.format(value)
  const unit = key === 'roas' ? '배' : key === 'conversions' ? '건'
    : key === 'impressions' || key === 'clicks' ? '' : currency === 'KRW' ? '원' : ' ' + currency
  return number.format(value) + unit
}
