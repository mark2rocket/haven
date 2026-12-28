import { useContext, useState } from 'react'
import { Service, useAction, useResource, Wait } from './state'
import type { Performance, SourceFile } from './performance'

export const kept = '대시보드와 성과 요약에서 쓰지 않습니다. 지워지지 않으며 이미 저장된 결과는 그대로입니다.'

export function PerformanceWait({ resource }: { resource: ReturnType<typeof useResource<Performance>> }) {
  if (resource.failure?.status !== 422) return <Wait resource={resource} />
  const message = resource.failure.message
  const guide = message.includes('결과가 너무 커서') ? '값이 너무 커서 계산하지 못했습니다. 가져온 파일의 숫자를 확인해 주세요.'
    : /날짜는 YYYY-MM-DD|시작일이 종료일보다/.test(message) ? '기간의 시작일과 종료일을 다시 골라 주세요.'
    : '성과를 계산하지 못했습니다.'
  return <div className="hv-stack">
    <p role="alert">{guide}</p>
    <details><summary>자세히</summary><p>{message}</p></details>
    <div><button onClick={resource.retry}>다시 시도</button></div>
  </div>
}

export function useFileChoice(project: string, reload?: () => void) {
  const { host } = useContext(Service)
  const { busy, act, feedback } = useAction()
  const [selected, confirm] = useState<SourceFile>()
  function change(file: SourceFile, restore: boolean) {
    void act(async () => {
      try {
        await host.request('/projects/' + project + '/imports/' + encodeURIComponent(file.evidence_id)
          + (restore ? '/restore' : '/exclude'), 'POST')
      } catch (e) {
        const failure = e as Error & { status?: number }
        if (failure.status === 404) throw Error('파일을 찾지 못했습니다. 목록을 다시 확인해 주세요.')
        throw e
      } finally {
        confirm(undefined)
        reload?.()
      }
    })
  }
  function button(file: SourceFile, restore = false, full = false) {
    const text = restore ? '다시 넣기' : '빼기'
    const label = file.file_name + ' ' + text
    return <button disabled={busy} aria-label={label}
      onClick={() => restore ? change(file, true) : confirm(file)}>{full ? label : text}</button>
  }
  return { button, notice: <>
    {selected && <div className="hv-sheet" role="group" aria-label="파일 빼기 확인">
      <strong>{selected.file_name} 파일을 뺄까요?</strong>
      <p>{kept}</p>
      <p>미디어 플랜을 만들 때 자동으로 고르는 파일에서도 빠집니다.</p>
      <div className="hv-actions">
        <button autoFocus disabled={busy} onClick={() => change(selected, false)}>빼기 확인</button>
        <button disabled={busy} onClick={() => confirm(undefined)}>취소</button>
      </div>
    </div>}
    {busy && <span role="status">파일 선택을 바꾸는 중…</span>}
    {feedback}
  </> }
}
