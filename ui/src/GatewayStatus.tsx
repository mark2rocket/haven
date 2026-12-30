import { useEffect, useState } from 'react'
import type { Host } from './model'

export function GatewayStatus({ read }: { read: NonNullable<Host['gatewayRunning']> }) {
  const [state, setState] = useState<'checking' | 'running' | 'stopped' | 'unknown'>('checking')
  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    async function check() {
      let next: typeof state
      try {
        next = (await read(controller.signal)) ? 'running' : 'stopped'
      } catch {
        next = 'unknown'
      }
      if (!controller.signal.aborted) {
        setState(next)
        timer = window.setTimeout(check, 5000)
      }
    }
    void check()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [read])
  const message = state === 'stopped' ? '에이전트 실행 서비스 중단'
    : state === 'unknown' ? '에이전트 실행 서비스 상태 확인 불가' : ''
  return <span role="status" data-gateway={state} hidden={!message}>{message}</span>
}
