import { useEffect, useState } from 'react'
import type { Host } from './model'

export function GatewayStatus({ read }: { read: NonNullable<Host['gatewayRunning']> }) {
  const [message, setMessage] = useState('게이트웨이 확인 중…')
  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    async function check() {
      let next: string
      try {
        next = (await read(controller.signal)) ? '게이트웨이 실행 중' : '게이트웨이 중단'
      } catch {
        next = '게이트웨이 상태 확인 불가'
      }
      if (!controller.signal.aborted) {
        setMessage(next)
        timer = window.setTimeout(check, 5000)
      }
    }
    void check()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [read])
  return <span role="status">{message}</span>
}
