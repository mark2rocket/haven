import { expect, it, vi } from 'vitest'
import { dashboard } from '../src/mount'

it('대시보드 상태는 Hermes 인증으로 읽고 연결 실패와 서버 오류 문장을 구분한다', async () => {
  const authedFetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ gateway_running: false }))
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(Response.json({ error: '현재 버전이 바뀌었습니다.' }, { status: 409 }))
  const host = dashboard({ authedFetch, buildWsUrl: vi.fn() })
  const signal = new AbortController().signal
  expect(await host.gatewayRunning!(signal)).toBe(false)
  expect(authedFetch).toHaveBeenCalledWith('/api/status', { signal })
  await expect(host.request('/projects')).rejects.toThrow('Hermes 대시보드에 연결할 수 없습니다.')
  await expect(host.request('/projects')).rejects.toThrow('현재 버전이 바뀌었습니다.')
})
