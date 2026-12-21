// 내 파이프라인의 네 쓰기(만들기·고치기·보관·되살리기)를 같은 규칙으로 판정한다.
// 쓰기 응답과 다시 읽기를 따로 본다. 알림은 다시 읽은 값으로만 하고, 둘 다 모르면 단정하지 않는다.
import type { Host } from './model'
import type { Pipeline } from './pipeline'

type Failure = Error & { status?: number }
// 4xx는 서버가 처리하지 않았다는 확정 거절이다. 상태 없음(응답 유실)과 5xx는 반영됐는지 모른다.
const refusal = (failure?: Failure) => !!failure?.status && failure.status < 500
export type Written =
  /** 응답을 받았고 다시 읽어 확인했다. newer면 그 뒤 다른 화면이 더 고쳤다. */
  | { kind: 'saved'; pipe: Pipeline; newer: boolean }
  /** 응답은 받았지만 다시 읽지 못했다(또는 다시 읽은 판이 응답보다 오래됐다). */
  | { kind: 'unread'; revision: number }
  /** 서버가 거절했고 다른 화면이 먼저 바꿨다. 지금 내용을 보이고 적던 내용은 남긴다. */
  | { kind: 'conflict'; pipe: Pipeline }
  /** 서버가 거절했다. pipe는 다시 읽은 지금 값(읽지 못하면 없음). */
  | { kind: 'refused'; message: string; pipe?: Pipeline }
  /** 결과를 모르는 응답(유실·서버 오류) 뒤 다시 읽어 보니 바뀌지 않았다. */
  | { kind: 'unchanged'; pipe: Pipeline; server: boolean }
  /** 결과를 모르는 응답 뒤 다시 읽어 보니 보낸 내용대로 한 판이 올라 있다. */
  | { kind: 'applied'; pipe: Pipeline; server: boolean }
  /** 결과를 모르는 응답 뒤 다시 읽어 보니 다른 판이다. 이 요청이 반영됐는지는 알 수 없다. */
  | { kind: 'moved'; pipe: Pipeline; server: boolean }
  /** 응답도 다시 읽기도 없다. */
  | { kind: 'unknown' }

async function reread(host: Host, project: string, id: string) {
  const load = () => host.request<Pipeline>('/pipelines/' + id + '?project=' + encodeURIComponent(project))
  return load().catch(() => load()).catch(() => undefined)
}
async function attempt(send: () => Promise<Pipeline>): Promise<[Pipeline?, Failure?]> {
  try {
    return [await send()]
  } catch (error) {
    return [undefined, error as Failure]
  }
}

/** 고치기·보관·되살리기: 화면이 본 판(base)을 보내고, 다시 읽은 판으로 무엇이 일어났는지 가른다. */
export async function change(host: Host, project: string, id: string, base: number,
  send: () => Promise<Pipeline>, matches: (pipe: Pipeline) => boolean): Promise<Written> {
  const [reply, failure] = await attempt(send)
  const now = await reread(host, project, id)
  if (reply) return confirmed(reply, now)
  if (refusal(failure)) {
    if (now && now.definition_revision !== base) return { kind: 'conflict', pipe: now }
    return { kind: 'refused', message: failure!.message, pipe: now }
  }
  const server = !!failure?.status
  if (!now) return { kind: 'unknown' }
  if (now.definition_revision === base) return { kind: 'unchanged', pipe: now, server }
  if (now.definition_revision === base + 1 && matches(now)) return { kind: 'applied', pipe: now, server }
  return { kind: 'moved', pipe: now, server }
}

/**
 * 만들기: 같은 요청 키와 본문은 서버에서 늘 같은 항목이다. 응답을 잃거나 서버 오류면 같은 키·본문으로 한 번 더 보내
 * 결과를 받는다(두 개가 생기지 않는다). 그래도 모르면 단정하지 않는다.
 */
export async function create(host: Host, project: string, body: object): Promise<Written> {
  const send = () => host.request<Pipeline>('/pipelines', 'POST', body)
  let [reply, failure] = await attempt(send)
  if (!reply && !refusal(failure)) [reply, failure] = await attempt(send)
  if (reply) return confirmed(reply, await reread(host, project, reply.id))
  if (refusal(failure)) return { kind: 'refused', message: failure!.message }
  return { kind: 'unknown' }
}

function confirmed(reply: Pipeline, now: Pipeline | undefined): Written {
  const revision = reply.definition_revision ?? 0
  if (!now || (now.definition_revision ?? 0) < revision) return { kind: 'unread', revision }
  return { kind: 'saved', pipe: now, newer: now.definition_revision !== revision }
}

/** 만들기 요청 키: 확인을 누를 때 한 번 정해 재시도에도 그대로 쓴다. */
// getRandomValues 는 보안 컨텍스트가 아닌 주소(사설망 http로 연 대시보드)에서도 쓸 수 있다.
export const requestKey = () =>
  'ui-' + Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) => n.toString(16).padStart(2, '0')).join('')
