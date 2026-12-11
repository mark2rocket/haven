import { createRoot } from 'react-dom/client'
import { App } from './App'
import type { Host } from './model'
import './haven.css'

const api = '/api/plugins/haven-marketing'
interface SDK {
  authedFetch(path: string, init: RequestInit): Promise<Response>
  buildWsUrl(path: string): Promise<string>
}
function dashboard(sdk: SDK): Host {
  return {
    embedded: true,
    async request(path, method = 'GET', body, file) {
      const response = await sdk.authedFetch(api + path, {
        method,
        ...(body === undefined
          ? {}
          : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      })
      if (!response.ok) {
        const failure = await response.json().catch(() => ({}))
        throw new Error(failure.error || '요청을 처리하지 못했습니다 (' + response.status + ').')
      }
      return file ? await response.arrayBuffer() : await response.json()
    },
    subscribe(event, connected) {
      let disposed = false,
        socket: WebSocket | undefined,
        timer: number
      const retry = () => {
        if (!disposed) {
          connected(false)
          timer = window.setTimeout(connect, 15000)
        }
      }
      async function connect() {
        try {
          const url = await sdk.buildWsUrl(api + '/events')
          if (disposed) return
          socket = new WebSocket(url)
          socket.onopen = () => connected(true)
          socket.onmessage = event
          socket.onclose = retry
        } catch {
          retry()
        }
      }
      connect()
      return () => {
        disposed = true
        clearTimeout(timer)
        socket?.close()
      }
    }
  }
}
export function mount(node: HTMLElement, host: Host) {
  const root = createRoot(node)
  root.render(<App host={host} />)
  return () => root.unmount()
}
export { dashboard }
