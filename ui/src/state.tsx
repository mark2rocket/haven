import { createContext, useContext, useEffect, useRef, useState } from 'react'
import type { Agent } from './Connectors'
import { agentMessage, type Artifact, type Host, type Labels, type Run } from './model'

export const Service = createContext<{
  host: Host
  labels: Labels
  tick: number
  refresh: () => void
  talk?: (profile?: string) => void
  nonGate?: Artifact['type'][]
  agents?: Agent[]
  runs?: Run[]
  runStatuses?: Run['status'][]
}>(null!)
export function useResource<T>(path: string | null, live = true) {
  const { host, tick } = useContext(Service)
  const [attempt, retry] = useState(0)
  const [state, set] = useState<{ path: string; data?: T; error?: string; failure?: Error & { status?: number; project_layer?: unknown } }>()
  const rev = live ? tick : 0
  useEffect(() => {
    if (!path) return
    let active = true
    host.request<T>(path).then(
      (data) => {
        if (active) set({ path, data })
      },
      (e) => {
        if (active) set({ path, error: e.message, failure: e })
      }
    )
    return () => {
      active = false
    }
  }, [host, path, rev, attempt])
  return { ...(state?.path === path ? state : {}), retry: () => retry((n) => n + 1) }
}
export function Wait({ resource }: { resource: { error?: string; retry: () => void } }) {
  return resource.error ? (
    <div role="alert">
      {resource.error} <button onClick={resource.retry}>다시 시도</button>
    </div>
  ) : (
    <p role="status">불러오는 중…</p>
  )
}
export function useAction() {
  const { refresh, agents } = useContext(Service)
  const lock = useRef(false)
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState(''),
    [error, setError] = useState('')
  const act = async (work: () => Promise<unknown>, success = '') => {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setMessage('')
    setError('')
    try {
      await work()
      setMessage(success)
    } catch (e) {
      setError(agentMessage((e as Error).message, agents))
    } finally {
      refresh()
      lock.current = false
      setBusy(false)
    }
  }
  return {
    act,
    error,
    busy,
    feedback: (
      <>
        {error && <p role="alert">{error}</p>}
        {message && <p role="status">{message}</p>}
      </>
    )
  }
}
