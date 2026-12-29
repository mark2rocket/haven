// 파이프라인 화면이 함께 쓰는 응답 모양과, 응답만으로 정하는 표시 문구(부록 F).
import { names, type TaskInfo } from './model'

export interface Requirement {
  type: string
  state: 'approved' | 'effective'
  optional?: boolean
}
interface Availability {
  available?: boolean
  unavailable_reason?: '보관됨' | '읽을 수 없음' | null
}
export interface Playbook extends Availability {
  id: string
  title: string
  agent: string
  requires?: Requirement[]
  produces?: string[]
  steps: { key: string; title: string; has_fixed_instruction: boolean }[]
  uses_instructions: boolean
  skills: { name: string; title: string; description: string }[]
  start: 'chat' | 'form'
}
/** 실행·작업 보드 카드·최근 결과가 함께 주는 귀속. 필드가 없는 옛 응답은 표시하지 않는다. */
export interface Attribution {
  pipeline_name?: string | null
  pipeline_archived?: boolean | null
  pipeline_unreadable?: boolean
}
export interface Recent extends Attribution, TaskInfo {
  artifact_id: string
  version: number
  title: string
  status: string
  created_at: string
  playbook_id: string
  pipeline_id: string | null
  instruction_revision: number | null
}
export interface Pipeline {
  view?: 'performance'
  id: string
  name: string
  description: string
  status: '있음' | '일부' | '없음'
  custom?: boolean
  archived?: boolean | null
  definition_revision?: number | null
  definition_editable?: boolean
  definition_error?: string
  uses_instructions?: boolean
  playbooks: Playbook[]
  request: string | null
  editable: boolean
  instruction_error?: string
  max_length: number
  current: { revision: number; text: string } | null
  revisions: number[]
  recent: Recent[]
}
export interface Limits {
  name: number
  description: number
  playbooks: number
}
export interface PipelineList {
  pipelines: Pipeline[]
  can_create?: boolean
  limits?: Limits
}
/** GET /playbooks 의 작업 하나(카탈로그). 작업 더하기와 앞서 필요한 것 안내에 쓴다. */
export interface Book extends Availability {
  id: string
  title: string
  agent: string
  requires: Requirement[]
  produces: string[]
}

/** 응답의 작업도 requires·produces 를 가진다: 카탈로그 없이 안내를 계산할 때 쓴다. */
export const toBook = (b: Playbook): Book => ({ ...b, requires: b.requires ?? [], produces: b.produces ?? [] })
export const day = (at: string) => new Date(at).toLocaleDateString('ko-KR', { month: 'numeric', day: 'numeric' })
export const flow = (books: { title: string }[]) => books.map((b) => b.title).join(' → ')

export function startedWith(x: Attribution) {
  if (x.pipeline_unreadable) return '파이프라인을 읽지 못함'
  if (x.pipeline_name === undefined) return ''
  if (x.pipeline_name === null) return '파이프라인 기록 없음'
  return '파이프라인: ' + x.pipeline_name + (x.pipeline_archived ? ' (보관됨)' : '')
}

// 받침이 있으면 앞의 조사를, 없으면 뒤의 조사를 붙인다. 한글로 끝나지 않으면 둘 다 적는다.
function josa(word: string, withFinal: string, without: string) {
  const code = word.charCodeAt(word.length - 1) - 0xac00
  if (code < 0 || code > 11171) return word + withFinal + '(' + without + ')'
  return word + (code % 28 ? withFinal : without)
}

/**
 * 순서는 권장일 뿐이다. 카탈로그의 requires·produces 만 보고, 앞서 필요한 것이 이 파이프라인에서 뒤에 있거나
 * 만드는 작업이 없을 때 그 사실만 적는다. 실제로 막는 것은 앱의 선행 조건(부록 C.5)이다.
 */
export function needs(order: string[], catalog: Book[]): Record<string, string[]> {
  const book = (id: string) => catalog.find((b) => b.id === id)
  const result: Record<string, string[]> = {}
  order.forEach((id, at) => {
    const me = book(id)
    if (!me) return
    for (const req of me.requires) {
      const label = names[req.type] || '앞 결과'
      const makers = order.filter((other) => other !== id && book(other)?.produces.includes(req.type))
      if (makers.some((other) => order.indexOf(other) < at)) continue
      const fact = req.optional
        ? josa(me.title, '은', '는') + ' ' + josa(label, '이', '가') + ' 있으면 함께 씁니다(없어도 시작합니다).'
        : josa(me.title, '은', '는') + ' ' + (req.state === 'approved' ? '승인된 ' : '') + josa(label, '이', '가') + ' 먼저 필요합니다.'
      const where = makers.length
        ? ' 이 파이프라인에서는 ' + josa(makers.map((m) => book(m)!.title).join(', '), '이', '가') + ' 뒤에 있습니다.'
        : ' 이 파이프라인에는 ' + josa(label, '을', '를') + ' 만드는 작업이 없습니다.'
      ;(result[id] ||= []).push(fact + where)
    }
  })
  return result
}
