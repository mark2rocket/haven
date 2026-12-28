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
export interface TaskInfo {
  task_name?: string
  basic_checks_only?: boolean
}
export interface Version extends TaskInfo {
  run_id: string | null
  version: number
  effective: boolean
  stale: boolean
  stale_reason: string[]
  status: Enums['version_status']
  approved_by: Enums['actor'] | null
  read_at: string | null
  created_at: string
}
export interface Artifact extends TaskInfo {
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
export interface Approval extends TaskInfo {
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
export interface Input extends TaskInfo {
  tag: 'input_needed' | 'stalled'
  step: string
  since: string
  stall?: { threshold_seconds: number }
  ref: { id: string }
  title: string
  origin: Enums['origin']
  actions: string[]
  playbook_id: string
  reason: { cancel_only?: boolean; message?: string; violations?: Violation[] } | null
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
export interface Run extends TaskInfo {
  request_origin?: { source: 'chat' | 'form'; text: string; truncated: boolean } | null
  step_title?: string | null
  reason?: { cancel_only?: boolean } | null
  started_at?: string
  agent: string
  id: string
  status: Enums['run_status']
  playbook_id: string
  args: Dict
}
// 검수 중에는 다음 승인 단계, 종료·중단 뒤에는 마지막 단계가 응답에 남는다.
export function showsCurrentStep(run: Pick<Run, 'status' | 'reason'>) {
  return run.status === 'running' || (run.status === 'waiting_human' && !run.reason?.cancel_only)
}
export interface Contract {
  name: Enums['contract_name']
  effective: Dict
  global: Dict | null
  project_layer: Dict | null
  default: Dict
  versions: { project: number | null; global: number | null }
}
export interface Folder {
  project: string
  name: string
  path: string | null
  filled_at: string | null
  file_count: number
  last_error: { at: string; message: string } | null
  pending: boolean
  preserved: string[]
}
export interface Folders {
  root: string
  previous_root: string | null
  previous_kept: boolean
  recovered: boolean
  projects: Folder[]
}
export interface Host {
  onFolderPicked?(picked: () => void): () => void
  changeFolder?(): Promise<{ folders: Folders } | { error: string } | null>
  openFolder?(project: string | null): Promise<string>
  setupSummary?(): Promise<{ account: string | null; unconfirmed?: boolean; sample: boolean; autostart: boolean | null }>
  begin?(on: boolean): Promise<void>
  teamPending?(): Promise<boolean>
  chat?(turn: { profile: string; project: string; text: string; session?: string }): Promise<string>
  request<T>(path: string, method?: string, body?: unknown, file?: boolean): Promise<T>
  subscribe: (event: () => void, connected: (ok: boolean) => void, account?: (unconfirmed: boolean) => void) => () => void
  gatewayRunning?(signal: AbortSignal): Promise<boolean>
  embedded: boolean
  mode?: string
}
export const names: Labels = {
  custom_result: '내 작업 결과',
  content_plan: '콘텐츠 기획', copy: '카피', creative_brief: '소재 브리프', asset: '소재', brand_kit: '브랜드 키트',
  'content.plan': '콘텐츠 기획', 'copy.write': '카피 작성', 'creative.brief': '소재 브리프 만들기',
  'asset.compose': '소재 합성', 'asset.import': '소재 가져오기',
  problem: '문제', benefit: '혜택', proof: '증명', comparison: '비교', story: '이야기', offer: '제안',
  how_to: '활용법', trend: '트렌드', ad_copy: '광고 문구', longform: '장문',
  PAS: '문제 → 심화 → 해결', AIDA: '주의 → 관심 → 욕구 → 행동', BAB: '전 → 후 → 연결',
  FAB: '특징 → 장점 → 혜택', '4U': '유용성·긴급성·차별성·구체성',
  t_1x1_a: '1:1 · 위 사진', t_1x1_b: '1:1 · 아래 사진', t_4x5_a: '4:5 · 위 사진', t_4x5_b: '4:5 · 아래 사진',
  hook: '후킹', body: '본문', heading: '제목', sections: '섹션', variants: '변형', evidence_ids: '근거',
  accent: '강조선', width: '가로', height: '세로', bytes: '파일 크기', content_base64: '이미지', logo: '로고',
  safe_zone: '안전 영역', tone_rules: '톤 규칙', banned_words: '금지어', reference_examples: '참고 예시',
  qa: '품질 검사', template_ids: '템플릿', template_id: '템플릿', plan_id: '기획', copy_id: '카피',
  creative_brief_id: '소재 브리프', strategy_id: '전략', brief_id: '브리프', hypothesis_id: '가설',
  message_id: '메시지', angle_type: '앵글', candidates: '앵글 후보', selected: '선택', stages: '구성안',
  frame: '구조', visual_direction: '시각 방향', source_requirements: '원본 조건', forbidden: '금지 요소',
  attachments: '첨부 파일', 'image.png': '이미지', source_id: '원본', source_ids: '원본 목록', count: '변형 수',
  strategy: '전략',
  media_plan: '미디어 플랜',
  performance_summary: '성과 요약', 'perf.summarize': '성과 요약',
  incrementality: '증분 분석',
  'strategy.build': '전략 만들기',
  'mix.plan': '미디어 플랜 만들기',
  'lift.design': '홀드아웃 설계',
  'lift.analyze': '증분 분석 시작',
  'mix.allocate': '예산 배분',
  'mix.forecast': '성과 예측',
  'lift.two_group': '2집단 홀드아웃 분석',
  'lift.geo_did': '지역 전후 비교',
  spend: '지출', impressions: '노출', clicks: '클릭', conversions: '전환', revenue: '매출',
  users: '대상 수', geo: '지역', group: '집단', test: '실험', control: '대조', pre: '사전', post: '사후',
  value: '값', source: '출처', total_budget: '총예산', assumptions: '가정치', share: '비중', min_share: '하한', max_share: '상한',
  cpm: 'CPM', ctr: 'CTR', cvr: 'CVR', aov: '객단가', cpa: 'CPA', roas: 'ROAS', icpa: 'iCPA', iroas: 'iROAS',
  incremental_conversions: '증분 전환', incremental_revenue: '증분 매출', incrementality_factor: '증분 계수',
  baseline_rate: '기준 전환율', daily_users: '일평균 대상 수', sample_per_group: '집단당 표본',
  mde_relative: '최소 검출 효과(상대)', mde_absolute: '최소 검출 효과(절대)', expected_rate: '기대 전환율',
  total_sample: '전체 표본', days: '기간(일)', alpha: '유의수준', power: '검정력',
  design_days: '설계 기간(일)', observed_days: '관측 기간(일)',
  significant: '통계적 유의성', geos: '지역 수', ci_high: '신뢰구간 상한',
  rate_diff_low: '전환율 차이 하한', rate_diff_high: '전환율 차이 상한',
  lift_low: 'Lift 하한', lift_high: 'Lift 상한',
  incremental_conversions_low: '증분 전환 하한', incremental_conversions_high: '증분 전환 상한',
  p_value: 'p 값', z: 'z 통계량', t: 't 통계량', df: '자유도', ci_low: '신뢰구간 하한',
  lift: 'Lift', rate_test: '실험 전환율', rate_control: '대조 전환율', rate_diff: '전환율 차이',
  estimate: '추정치(지역·일당 전환)', test_change: '실험 지역 변화', control_change: '대조 지역 변화',
  positioning: '포지셔닝', segments: '세그먼트', hypotheses: '가설', not_doing: '포기 항목', warnings: '경고',
  allocation: '배분 예산', forecast: '예상 결과', rationale: '제안 근거',
  kpis: '핵심 지표', baseline: '기준선', messages: '메시지 매트릭스', facts: '사실',
  two_group: '2집단', geo_did: '지역 전후 비교', params: '입력값', total: '합계',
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
  utm_source: 'UTM 소스', utm_medium: 'UTM 매체', utm_campaign: 'UTM 캠페인',
  utm_content: 'UTM 콘텐츠', utm_term: 'UTM 키워드',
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
  reviewing: 'CMO 검수 중',
  waiting_human: '내 차례',
  interrupted: '중단',
  succeeded: '완료',
  failed: '실패',
  cancelled: '취소',
  cancel_only: '취소 필요',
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
  if (parts[0] === 'variants' || parts[0] === 'sections') {
    return parts.map(part => /^\d+$/.test(part) ? String(Number(part) + 1) : names[part] || '문구').join(' ')
  }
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
  const name = (id: string) => agents.find(a => a.id === id)?.name || (id === 'cmo' ? 'CMO 에이전트' : '담당 에이전트')
  return message
    .replace(/(^|\s)([a-z][a-z0-9-]*) 에게는 /g, (_, space, id) => space + name(id) + '에게는 ')
    .replace(/담당 에이전트\(([^)]+)\)/g, (_, id) => name(id))
}
