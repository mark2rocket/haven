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

it('화면에 HTTP 상태와 줄별 오류를 전달한다', async () => {
  const failure = { error: '가져올 수 없습니다.', violations: [{ line: 2, column: 'spend' }] }
  const host = dashboard({ authedFetch: async () => Response.json(failure, { status: 422 }), buildWsUrl: vi.fn() })
  await expect(host.request('/projects/p/imports', 'POST', {})).rejects.toMatchObject({
    status: 422, message: failure.error, violations: failure.violations
  })
})
