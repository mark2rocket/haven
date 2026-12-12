import type { Enums } from './enums'
export type Dict = { [key: string]: Value }
export type Value = string | number | boolean | null | Dict | Value[]
export type Labels = Record<string, string>
export interface Project {
  id: string
  slug: string
  name: string
  market: string
  currency: string
  settings: { response_format?: Format; research_browser?: string }
}
export type Format = Record<string, boolean | string>
export interface Version {
  run_id: string | null
  version: number
  effective: boolean
  stale: boolean
  stale_reason: string[]
  status: Enums['version_status']
  read_at: string | null
  created_at: string
}
export interface Artifact {
  artifact_id: string
  type: Enums['artifact_type']
  title: string
  versions: Version[]
  archived: boolean
  effective_version: number | null
}
export interface Detail extends Version {
  artifact_id: string
  type: Artifact['type']
  title: string
  data: Dict
  project_id: string
}
export interface Approval {
  tag: 'approval'
  ref: { id: string }
  title: string
  project_id: string
  origin: Enums['origin']
  since: string
  artifact_id: string
  type: Artifact['type']
  version: number
  status: Enums['approval_status']
  batch_id: string | null
  run_id: string | null
}
export interface Input {
  tag: 'input_needed' | 'stalled'
  step: string
  since: string
  stall?: { threshold_seconds: number }
  ref: { id: string }
  title: string
  origin: Enums['origin']
  actions: string[]
  playbook_id: string
  reason: { message?: string; violations?: Violation[] } | null
}
export interface Violation {
  kind: string
  field: string
  value: Value
  message: string
  allowed?: string[]
  contract: string | null
  vocab: string | null
}
export interface Run {
  id: string
  status: Enums['run_status']
  playbook_id: string
  args: Dict
}
export interface Contract {
  name: Enums['contract_name']
  effective: Dict
  global: Dict | null
  project_layer: Dict | null
  default: Dict
  versions: { project: number | null; global: number | null }
}
export interface Host {
  chat?(turn: { profile: string; project: string; text: string; session?: string }): Promise<string>
  request<T>(path: string, method?: string, body?: unknown, file?: boolean): Promise<T>
  subscribe: (event: () => void, connected: (ok: boolean) => void) => () => void
  gatewayRunning?(signal: AbortSignal): Promise<boolean>
  embedded: boolean
  mode?: string
}
export const names: Labels = {
  brief: '브리프',
  naming_table: '네이밍 표',
  utm_table: 'UTM 표',
  campaign: '캠페인',
  ad_set: '광고 세트',
  ad: '소재',
  goal: '목표',
  statement: '목표 문장',
  kpi: '핵심 지표',
  target: '목표치',
  period: '기간',
  start: '시작일',
  end: '종료일',
  budget: '예산',
  amount: '금액',
  currency: '통화',
  market: '시장',
  constraints: '제약',
  audience: '타깃',
  brand: '브랜드',
  objective: '목표 코드',
  date: '날짜',
  channel: '채널',
  placement: '게재위치',
  format: '형식',
  creative_code: '소재 코드',
  name: '이름',
  level: '단계',
  rows: '표 행',
  landing_url: '랜딩 URL',
  final_url: '최종 URL',
  label: '표시 이름',
  channel_vocab: '채널 어휘',
  naming_rules: '네이밍 규칙',
  utm_rules: 'UTM 규칙',
  channels: '채널',
  targeting_keys: '타기팅 키',
  placements: '게재위치',
  bid_strategies: '입찰 방식',
  cta: '행동 유도',
  text_limits: '글자 수 제한',
  separator: '구분자',
  case: '대소문자',
  charset: '허용 문자',
  levels: '단계별 토큰 순서',
  tokens: '토큰',
  codes: '허용 코드',
  prefix: '접두사',
  digits: '자릿수',
  source_medium: '소스·매체',
  required_params: '필수 파라미터',
  encoding: '인코딩',
  space: '공백',
  kind: '종류',
  user: '직접 요청',
  research: '리서치',
  'research.run': '리서치',
  'brief.create': '브리프 만들기',
  'tracking.build': '추적 표 만들기',
  queued: '대기',
  running: '진행',
  waiting_human: '내 차례',
  interrupted: '중단',
  succeeded: '완료',
  failed: '실패',
  cancelled: '취소',
  lower: '소문자',
  upper: '대문자',
  any: '그대로',
  ascii: '영문·숫자',
  ascii_korean: '한글·영문·숫자',
  free: '자유 입력',
  code: '등록 코드',
  seq: '일련번호'
}
export function fieldLabel(pointer: string): string {
  const parts = pointer
    .split('/')
    .filter(Boolean)
    .map((p) => p.replace(/~1/g, '/').replace(/~0/g, '~'))
  const row = ['rows', 'items'].includes(parts[0]) && /^\d+$/.test(parts[1] || '')
  const labels = (row ? parts.slice(2) : parts).map((part) => names[part] || part)
  if (row) labels.unshift(Number(parts[1]) + 1 + '행')
  return labels.join(' · ') || '전체 내용'
}
export function staleReason(reason: string): string {
  const [ref, path] = reason.split('#')
  if (ref.startsWith('upstream:')) return '상위 산출물 · ' + fieldLabel(path || '')
  if (ref.startsWith('contract:'))
    return (names[ref.slice('contract:'.length)] || '계약') + ' · ' + fieldLabel(path || '')
  return reason
}
export function violationMessage(v: Violation): string {
  if (v.kind === 'vocab' && v.contract && v.vocab)
    return (names[v.contract] || v.contract) + '의 ' + fieldLabel(v.vocab) + '에 등록되지 않은 값입니다.'
  if (v.kind === 'tokens' && v.allowed?.length)
    return '필요한 토큰 · ' + v.allowed.map((token) => names[token] || token).join(' · ')
  return v.message
}
export function display(value: Value | undefined, field?: string): string {
  if (value == null) return '—'
  if (Array.isArray(value)) return value.map((entry) => display(entry, field)).join(' · ') || '없음'
  if (typeof value === 'object')
    return Object.entries(value)
      .map(([k, v]) => (names[k] || k) + ' ' + display(v, k))
      .join(' · ')
  if ((field === 'level' || field === 'tokens') && typeof value === 'string') return names[value] || value
  return typeof value === 'number' ? value.toLocaleString('ko-KR') : String(value)
}
export const versionPath = (id: string, n: number) =>
  '/artifacts/' + encodeURIComponent(id) + '/versions/' + n

export const connectorStates = {
  connected: '연결됨',
  error: '오류',
  needs_setup: '설정 필요',
  disconnected: '연결 안 됨'
}

export function agentMessage(message: string, agents: { id: string; name: string }[] = []) {
  return message.replace(/^(\S+) 에게는 /, (_, id) => {
    const agent = agents.find((a) => a.id === id)
    return (agent?.name || '담당 에이전트') + '에게는 '
  })
}
