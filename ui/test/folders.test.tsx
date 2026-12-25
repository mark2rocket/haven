import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { workspace } from './workspace'
import states from './folder-states.json'
import type { Host } from '../src/model'

const { project: slug, name } = states.initial.projects[0]
async function screen(folders: unknown, bridge: Partial<Host> = {}, home = false) {
  const app = await workspace({
    '/folders': folders,
    '/projects': { projects: [{ id: slug, slug, name, settings: {} }] }
  }, bridge)
  if (home) await app.click('홈')
  else {
    await app.click('설정')
    await app.click('프로젝트 폴더')
  }
  return app
}

it('처음 채운 때와 개수를 표시하고 뿌리와 프로젝트를 구별해 연다', async () => {
  const openFolder = vi.fn().mockResolvedValueOnce('').mockResolvedValueOnce('폴더를 찾을 수 없습니다.')
  const { click, el } = await screen(states.initial, { openFolder })
  expect(el.textContent).toContain(states.initial.root)
  expect(el.textContent).toContain('파일 2개')
  expect(el.textContent).toContain('원본은 앱 안에 있습니다.')
  expect(el.textContent).not.toContain('작업과 승인은')
  expect(el.textContent).not.toContain(slug)
  expect(el.querySelector('time')?.dateTime).toBe(states.initial.projects[0].filled_at)
  await click('폴더 열기')
  await click('홈')
  await click('폴더 열기')
  expect(openFolder.mock.calls).toEqual([[null], [slug]])
  expect(el.textContent).toContain('폴더를 찾을 수 없습니다.')
})

it('갱신 대기는 기존 개수와 함께 표시하고 이벤트가 없어도 채운 결과를 다시 읽는다', async () => {
  vi.useFakeTimers()
  try {
    const { el, db } = await screen(states.pending, { subscribe: (_, connected) => {
      connected(true)
      return () => {}
    } })
    expect(el.textContent).toContain('갱신 대기')
    expect(el.textContent).toContain('파일 2개')
    db['/folders'] = states.filled
    await act(async () => vi.advanceTimersByTimeAsync(3500))
    expect(el.textContent).not.toContain('갱신 대기')
    expect(el.textContent).toContain('파일 3개')
  } finally {
    vi.useRealTimers()
  }
})

it('다시 채우는 중에는 중복 요청을 막고 응답에 있는 그대로 둔 파일을 보여 준다', async () => {
  const { db, el, button, click, request } = await screen(states.filled)
  let finish!: (data: unknown) => void
  db['POST /folders/refill'] = () => new Promise(resolve => { finish = resolve })
  await click('지금 다시 채우기')
  expect(el.textContent).toContain('다시 채우는 중')
  expect(button('지금 다시 채우기').disabled).toBe(true)
  expect(request).toHaveBeenCalledWith('/folders/refill', 'POST', {})
  await act(async () => finish(states.edited))
  expect(el.textContent).toContain('그대로 둔 파일')
  expect(el.textContent).toContain('읽어보기.md')
  expect(el.textContent).toContain('직접 고친 파일은 덮지 않습니다. 옮기거나 지우면 다시 만듭니다')
  expect(el.textContent).not.toContain('작업과 승인은')
})

it('쓰지 못한 위치와 이전 위치, 실패 이유와 시각을 보이고 해당 프로젝트만 다시 시도한다', async () => {
  const changeFolder = vi.fn().mockResolvedValue({ folders: states.failed })
  const { db, el, button, click, request } = await screen(states.initial, { changeFolder, openFolder: vi.fn() })
  expect(el.textContent).toContain('옛 폴더는 그대로 남습니다')
  await click('위치 바꾸기')
  expect(changeFolder.mock.calls).toEqual([[]])
  const failure = states.failed.projects[0].last_error
  expect(el.textContent).toContain(states.failed.root)
  expect(el.textContent).toContain(states.failed.previous_root)
  expect(el.textContent).toContain(failure.message)
  expect(el.querySelector('time')?.dateTime).toBe(failure.at)
  expect(el.textContent).toContain('작업과 승인은 그대로 진행됩니다')
  expect(el.textContent).toContain('아직 채운 적이 없습니다')
  expect(button('폴더 열기').disabled).toBe(true)
  expect(el.querySelector('.hv-attention')).toBeNull()
  db['POST /folders/refill'] = states.recovered
  await click('다시 시도')
  expect(request).toHaveBeenCalledWith('/folders/refill', 'POST', { project: slug })
  expect(el.textContent).not.toContain(failure.message)
  expect(el.textContent).toContain('파일 목록을 복구했습니다')
  expect(button('폴더 열기').disabled).toBe(false)
})

it('채운 적 없는 프로젝트 홈은 열 수 없는 이유를 보인다', async () => {
  const { button, el } = await screen(states.failed, { openFolder: vi.fn() }, true)
  expect(button('폴더 열기').disabled).toBe(true)
  expect(el.textContent).toContain('아직 채운 적이 없습니다')
})

it('대시보드는 위치를 직접 받고 400 사유와 바꾼 뒤 옛 위치를 보인다', async () => {
  const { el, db, click, change, request } = await screen(states.initial)
  expect(el.textContent).not.toContain('폴더 열기')
  const field = el.querySelector<HTMLInputElement>('input[aria-label="새 위치"]')!
  for (const [root, response] of [['./상대', states.relative], ['~/.haven', states.app_data]] as const) {
    db['PUT /folders'] = Object.assign(new Error(response.error), { status: 400 })
    await change(field, root)
    await click('위치 바꾸기')
    expect(request).toHaveBeenCalledWith('/folders', 'PUT', { root })
    expect(el.textContent).toContain(response.error)
    expect(el.textContent).toContain(states.initial.root)
  }
  db['PUT /folders'] = states.moved
  await change(field, states.moved.root)
  await click('위치 바꾸기')
  expect(el.textContent).toContain(states.moved.previous_root)
  expect(el.textContent).toContain(states.moved.root)
  expect(el.textContent).not.toContain(states.app_data.error)
  db['/folders'] = states.moved
  await click('홈')
  expect(el.textContent).not.toContain('폴더 열기')
  expect(el.textContent).toContain(states.moved.projects[0].path)
})

it('바꾸기 전에 시작한 읽기가 늦게 와도 새 위치와 옛 위치 안내를 되돌리지 않는다', async () => {
  vi.useFakeTimers()
  try {
    const changeFolder = vi.fn().mockResolvedValue({ folders: states.moved })
    const { db, click, el } = await screen(states.pending, { changeFolder })
    let finish!: (data: unknown) => void
    db['/folders'] = () => new Promise(resolve => { finish = resolve })
    await act(async () => vi.advanceTimersByTimeAsync(2500))
    await click('위치 바꾸기')
    await act(async () => finish(states.initial))
    expect(el.textContent).toContain(states.moved.root)
    expect(el.textContent).toContain(states.moved.previous_root)
  } finally {
    vi.useRealTimers()
  }
})

it('폴더 선택을 취소하거나 거절되면 기존 위치를 유지한다', async () => {
  const changeFolder = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce(states.app_data)
  const { click, el, request } = await screen(states.initial, { changeFolder })
  await click('위치 바꾸기')
  expect(el.textContent).toContain(states.initial.root)
  expect(el.textContent).not.toContain(states.app_data.error)
  await click('위치 바꾸기')
  expect(el.textContent).toContain(states.initial.root)
  expect(el.textContent).toContain(states.app_data.error)
  expect(request.mock.calls.some(([, method]) => method === 'PUT')).toBe(false)
})

it.each(['취소', '거절', '열기'])('%s 후에는 동작 중 놓친 변경을 다시 읽는다', async mode => {
  vi.useFakeTimers()
  try {
    let finish!: (value: unknown) => void
    let notify!: () => void
    const action = vi.fn(() => new Promise(resolve => { finish = resolve }))
    const { db, el, click } = await screen(states.initial, {
      subscribe(event, connected) { notify = event; connected(true); return () => {} },
      changeFolder: action, openFolder: action
    }, mode === '열기')
    await act(async () => vi.advanceTimersByTimeAsync(500))
    await click(mode === '열기' ? '폴더 열기' : '위치 바꾸기')
    db['/folders'] = states.pending
    await act(async () => {
      notify()
      await vi.advanceTimersByTimeAsync(500)
    })
    await act(async () => finish(mode === '거절' ? states.app_data : mode === '취소' ? null : ''))
    expect(el.textContent).toContain('갱신 대기')
    if (mode === '거절') expect(el.textContent).toContain(states.app_data.error)
  } finally {
    vi.useRealTimers()
  }
})

it('운영체제에서 고르는 동안과 선택한 위치를 저장하는 동안을 구분한다', async () => {
  let picked!: () => void
  let finish!: (value: unknown) => void
  const { click, el } = await screen(states.initial, {
    changeFolder: () => new Promise(resolve => { finish = resolve }),
    onFolderPicked(callback) { picked = callback; return () => {} }
  })
  await click('위치 바꾸기')
  expect(el.textContent).toContain('폴더 고르는 중')
  expect(el.textContent).not.toContain('위치 바꾸는 중')
  await act(async () => picked())
  expect(el.textContent).toContain('위치 바꾸는 중')
  await act(async () => finish({ folders: states.moved }))
  expect(el.textContent).not.toContain('위치 바꾸는 중')
})

it('같은 위치를 다시 채우면 옛 폴더 안내를 유지한다', async () => {
  const { el, db, click } = await screen(states.moved)
  db['POST /folders/refill'] = states.recovered
  await click('지금 다시 채우기')
  expect(el.textContent).toContain('파일 목록을 복구했습니다')
  expect(el.textContent).toContain(states.moved.previous_root)
})

it('홈에서 실패 사유를 보이고 다시 채워지면 지운다', async () => {
  vi.useFakeTimers()
  try {
    const { el, db } = await screen(states.failed, {}, true)
    const panel = el.querySelector('section[aria-label="프로젝트 폴더"]')!
    expect(panel.querySelector('[role=alert]')?.textContent).toContain(states.failed.projects[0].last_error.message)
    expect(panel.querySelector('.hv-attention')).toBeNull()
    db['/folders'] = states.filled
    await act(async () => vi.advanceTimersByTimeAsync(2500))
    expect(panel.querySelector('[role=alert]')).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})
