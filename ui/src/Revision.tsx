import { useContext, useState } from 'react'
import { Service } from './state'
import { Issues, type Failure } from './Validation'

export interface Revision {
  version: number
  artifact_id: string
  status: 'pending' | 'drifted'
}
export function useRevision() {
  const { host, refresh } = useContext(Service)
  const [busy, wait] = useState(false)
  const [failure, fail] = useState<Failure>()
  const [saved, set] = useState<Revision>()
  async function save(id: string, base: number, patch: object) {
    if (busy || saved) return
    wait(true)
    fail(undefined)
    try {
      set(await host.request<Revision>('/artifacts/' + encodeURIComponent(id) + '/revisions', 'POST',
        { base_version: base, ...patch }))
    } catch (e) {
      fail(e as Failure)
    } finally {
      wait(false)
      refresh()
    }
  }
  return { busy, failure, saved, save, clear: () => fail(undefined) }
}
export function RevisionNotice({ state, open }: {
  state: ReturnType<typeof useRevision>
  open: (id: string, n: number) => void
}) {
  const { busy, saved, failure } = state
  if (busy) return <p role="status">다시 계산해 새 버전을 저장하는 중…</p>
  if (saved) return <div className="hv-actions" role="status">
    <strong>미디어 플랜 v{saved.version} 저장 · 홈에 승인 카드가 생겼습니다.</strong>
    {saved.status === 'drifted' && <p>근거 변경 · 상위 산출물이 바뀌었습니다. 홈에서 차이를 확인한 뒤 그대로 승인하거나 플랜을 다시 만드세요.</p>}
    <button onClick={() => open(saved.artifact_id, saved.version)}>새 배분표 열기</button>
  </div>
  return <>
    {failure?.status === 409 && <p role="alert">다른 곳에서 먼저 고쳤거나 반영할 대상이 바뀌었습니다. 최신 버전과 채널을 확인하세요.</p>}
    <Issues error={failure} />
  </>
}
