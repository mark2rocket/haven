import { sendTurn } from '../../desktop/src/chat.mjs'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import type { Host } from './model'
import './haven.css'
import './workspace.css'
import './team.css'
import './planning.css'
import './performance.css'
import './assets.css'

const api = '/api/plugins/haven-marketing'
interface SDK {
  authedFetch(path: string, init: RequestInit): Promise<Response>
  buildWsUrl(path: string): Promise<string>
}
function dashboard(sdk: SDK): Host {
  async function fetchDashboard(path: string, init: RequestInit) {
    let response: Response
    try {
      response = await sdk.authedFetch(path, init)
    } catch {
      throw new Error('Hermes 대시보드에 연결할 수 없습니다. 연결 상태를 확인하세요.')
    }
    if (!response.ok) {
      const failure = await response.json().catch(() => ({}))
      throw Object.assign(new Error(failure.error || '요청을 처리하지 못했습니다 (' + response.status + ').'), {
        status: response.status, violations: failure.violations, problems: failure.problems,
        project_layer: failure.project_layer
      })
    }
    return response
  }
  return {
    async gatewayRunning(signal) {
      const response = await fetchDashboard('/api/status', { signal })
      const { gateway_running } = await response.json()
      if (typeof gateway_running !== 'boolean') throw new Error('에이전트 실행 서비스 상태를 확인할 수 없습니다.')
      return gateway_running
    },
    embedded: true,
    async chat(turn) {
      const socket = new WebSocket(await sdk.buildWsUrl('/api/ws'))
      return sendTurn(socket, turn, this.request) as Promise<string>
    },
    async request(path, method = 'GET', body, file) {
      const response = await fetchDashboard(path.startsWith('/api/') ? path : api + path, {
        method,
        ...(body === undefined
          ? {}
          : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      })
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
