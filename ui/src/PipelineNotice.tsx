// 쓰기 결과 알림. 다시 읽은 값이 있을 때만 그 값을 보이고, 모르면 모른다고 적는다.
import { flow, type Pipeline } from './pipeline'
import type { Written } from './pipelineWrite'

export type Action = 'create' | 'edit' | 'archive' | 'restore'
const words: Record<Action, { done: string; claim: string; failed: string; unsure: string }> = {
  create: { done: '만들었습니다.', claim: '만들었다는', failed: '만들지 못했습니다.', unsure: '만들어졌는지' },
  edit: { done: '저장했습니다.', claim: '저장했다는', failed: '저장하지 못했습니다.', unsure: '저장됐는지' },
  archive: { done: '보관했습니다.', claim: '보관했다는', failed: '보관하지 못했습니다.', unsure: '보관됐는지' },
  restore: { done: '되살렸습니다.', claim: '되살렸다는', failed: '되살리지 못했습니다.', unsure: '되살려졌는지' }
}

const lead = (server: boolean) => server ? '서버가 오류를 알렸습니다.' : '응답을 받지 못했습니다.'

export function summary(pipe: Pipeline) {
  if (pipe.definition_error) return pipe.definition_error
  return [pipe.name, pipe.definition_revision + '판', pipe.archived ? '보관됨' : '',
    pipe.description ? '설명: ' + pipe.description : '', '작업: ' + flow(pipe.playbooks)]
    .filter(Boolean).join(' · ')
}

export function Notice({ result, action, kept }: { result: Written; action: Action; kept?: boolean }) {
  const w = words[action]
  const keep = kept ? ' 적던 내용은 그대로 두었습니다.' : ''
  const now = (pipe: Pipeline) => <p className="hv-prose hv-sheet">{summary(pipe)}</p>
  switch (result.kind) {
    case 'saved':
      return (
        <div role="status">
          <p>{result.newer
            ? w.done + ' 다시 읽어 보니 그 뒤 ' + result.pipe.definition_revision + '판으로 바뀌어 있습니다. 지금 내용:'
            : w.done + ' 다시 읽은 내용:'}</p>
          {now(result.pipe)}
        </div>
      )
    case 'applied':
      return (
        <div role="status">
          <p>{result.server ? '서버가 오류를 알렸지만' : '응답을 받지 못했지만'} 다시 읽어 보니 보낸 내용대로 {result.pipe.definition_revision}판으로 바뀌어 있습니다.</p>
          {now(result.pipe)}
        </div>
      )
    case 'moved':
      return (
        <div role="alert">
          <p>{lead(result.server)} 다시 읽어 보니 지금은 {result.pipe.definition_revision}판입니다. 이 요청이 반영됐는지는 알 수 없습니다.{keep} 지금 내용:</p>
          {now(result.pipe)}
        </div>
      )
    case 'unread':
      return <p role="alert">{w.claim} 응답({result.revision}판)을 받았지만 다시 읽지 못했습니다. 새로 고쳐 확인하세요.</p>
    case 'conflict':
      return (
        <div role="alert">
          <p>다른 화면에서 {result.pipe.definition_revision}판으로 바뀌었습니다. 덮어쓰지 않았습니다.{keep} 지금 내용:</p>
          {now(result.pipe)}
        </div>
      )
    case 'refused':
      return <p role="alert">{w.failed} {result.message}{result.pipe ? ' 다시 읽어 보니 바뀌지 않았습니다.' : ''}{keep}</p>
    case 'unchanged':
      return <p role="alert">{lead(result.server)} 다시 읽어 보니 바뀌지 않았습니다.{keep}</p>
    case 'unknown':
      return <p role="alert">{w.unsure} 확인하지 못했습니다. 새로 고쳐 확인하세요.{keep}</p>
  }
}
