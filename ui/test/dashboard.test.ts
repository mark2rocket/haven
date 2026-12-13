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

it('대시보드에서 이전 브랜드 키트의 프로젝트 설정을 복구할 수 있다', async () => {
  const project_layer = { version: 4, banned_words: ['보장'] }
  const host = dashboard({
    authedFetch: async () => Response.json({ error: '이전 형식', project_layer }, { status: 422 }),
    buildWsUrl: vi.fn()
  })
  await expect(host.request('/contracts/brand_kit?project=p')).rejects.toMatchObject({
    status: 422, message: '이전 형식', project_layer
  })
})

it('데스크톱에서도 IPC로 받은 상태·숫자 오류를 같은 형태로 전달한다', async () => {
  const { readFileSync } = await import('node:fs')
  const source = readFileSync('host/haven-app.js', 'utf8')
  const { runInNewContext } = await import('node:vm')
  let host
  const request = vi.fn().mockResolvedValueOnce({ output: { rows: [] } })
    .mockResolvedValueOnce({ havenFailure: { status: 422, error: '비중 초과', problems: ['소수 4자리'] } })
    .mockResolvedValueOnce({ havenFailure: { status: 422, error: '이전 형식', project_layer: { version: 4 } } })
  runInNewContext(source, {
    window: { Haven: { mount: (_, h) => { host = h } }, havenShell: { request } },
    document: { getElementById: () => null }
  })
  expect(await host.request('/calc/mix.allocate', 'POST', {})).toEqual({ output: { rows: [] } })
  await expect(host.request('/calc/mix.allocate', 'POST', {})).rejects.toMatchObject({
    status: 422, message: '비중 초과', problems: ['소수 4자리']
  })
  await expect(host.request('/contracts/brand_kit?project=p')).rejects.toMatchObject({
    status: 422, message: '이전 형식', project_layer: { version: 4 }
  })
})
