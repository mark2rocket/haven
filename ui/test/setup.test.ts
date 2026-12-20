import { readFileSync } from 'node:fs'
import { afterEach, expect, it, vi } from 'vitest'
import { JSDOM } from 'jsdom'

const source = (name: string) => readFileSync('../desktop/src/' + name, 'utf8')
let dom: JSDOM
afterEach(() => dom.window.close())

function setup(result = 'approved', verified = 'call', keyModels = ['example']) {
  dom = new JSDOM(source('setup.html'), { runScripts: 'outside-only' })
  const win = dom.window
  const el = (id: string) => win.document.getElementById(id)!
  const render = { show: (_state: unknown) => {} }
  let settle: (value: string) => void
  const done = new Promise(resolve => { settle = resolve })
  const account = vi.fn(async (action: string) => {
    const values: Record<string, unknown> = {
      list: [{ id: 'openai-codex', name: 'ChatGPT 구독', recommended: true },
        { id: 'minimax-oauth', name: 'MiniMax', collapsed: true }],
      start: { code: 'DEMO-ONLY', opened: true }, wait: done, models: ['first', 'second'],
      choose: { account: 'm•••@example.invalid', verified }, keyModels
    }
    if (action === 'cancel') { settle('cancelled'); return { value: 'cancelled' } }
    return { value: await values[action] }
  })
  const model = vi.fn()
  win.scrollTo = vi.fn()
  win.havenSetup = { account, model, onState: (show: typeof render.show) => { render.show = show } }
  win.eval(source('setup-accounts-page.js') + '\n' + source('setup-page.js'))
  const show = (phase: string, state = {}) => render.show({ phase, log: [], roles: Object.values(JSON.parse(source('agent-names.json'))),
    presets: [{ id: 'openai', name: 'OpenAI' }, { id: 'custom', name: '직접 입력' }], ...state })
  const click = async (id: string) => {
    expect(el(id).closest('[hidden]')).toBeNull()
    el(id).click()
    await new Promise(resolve => setTimeout(resolve, 0))
  }
  const start = async () => {
    show('model')
    await vi.waitFor(() => expect(el('openai-codex')).toBeTruthy())
  }
  return { el, show, start, click, model, account, approve: () => settle(result) }
}

it('기존 설치만 연결을 제안하고 설치 로그는 체크리스트 아래 접는다', () => {
  const { show, el } = setup()
  show('choose')
  expect(el('start-attach').hidden).toBe(true)
  show('choose', { existingHermes: true })
  expect(el('start-attach').hidden).toBe(false)
  show('working', { stage: 1, log: ['haven: 설치 단계 profiles'] })
  expect(el('line').textContent).toContain('에이전트 4개')
  expect(el('log-box').hasAttribute('open')).toBe(false)
  expect(el('working').textContent).not.toContain('profiles')
  expect(el('autostart')).toBeNull()
})

it.each(['call', 'status'])('제공된 구독만 표시하고 승인 뒤 %s 결과와 모델 변경을 보인다', async verified => {
  const { el, start, click, account, approve } = setup('approved', verified)
  await start()
  expect(el('providers').textContent).toContain('추천')
  expect(el('providers-view').textContent).not.toMatch(/Nous|Claude/)
  expect(el('others').hasAttribute('open')).toBe(false)
  await click('openai-codex')
  expect(el('code').getAttribute('aria-label')).toBe('인증 코드 D E M O - O N L Y')
  approve()
  await vi.waitFor(() => expect(el('connected').hidden).toBe(false))
  expect(el('code').textContent).toBe('')
  expect(el('proof').textContent).toBe(verified === 'call' ? '시험 호출로 확인했습니다.' : '로그인이 확인됐습니다.')
  await click('change')
  ;(el('choices') as HTMLSelectElement).value = 'second'
  await click('apply')
  expect(el('model').textContent).toBe('second')
  expect(account.mock.calls.filter(([action]) => action === 'choose')).toHaveLength(2)
})

it.each([['denied', '거부'], ['expired', '시간'], ['offline', '인터넷'], ['error', '확인하지 못']])(
  '실패 %s 뒤 다시 고른다', async (reason, message) => {
    const { el, start, click, approve } = setup(reason)
    await start()
    await click('openai-codex')
    approve()
    await vi.waitFor(() => expect(el('login-reason').textContent).toContain(message))
    await click('other')
    expect(el('providers-view').hidden).toBe(false)
  }
)

it('코드 대기를 취소한 뒤 키를 붙여넣고 모델을 골라 전송한 즉시 키를 비운다', async () => {
  const { el, start, click, model, account } = setup()
  await start()
  await click('openai-codex')
  await click('login-key')
  expect(account).toHaveBeenCalledWith('cancel', undefined)
  const input = el('model-key') as HTMLInputElement
  input.value = 'demo'
  await click('model-save')
  await click('model-save')
  expect(model).toHaveBeenCalledWith({ preset: 'openai', key: 'demo', model: 'example', baseUrl: '' })
  expect(input.value).toBe('')
})

it('인증 페이지를 다시 열 때 주소를 받지 않고 복사만 클립보드로 보낸다', async () => {
  const { start, click, account } = setup()
  const writeText = vi.fn()
  Object.defineProperty(dom.window.navigator, 'clipboard', { value: { writeText } })
  await start()
  await click('openai-codex')
  expect(writeText).not.toHaveBeenCalled()
  await click('copy')
  expect(writeText).toHaveBeenCalledWith('DEMO-ONLY')
  await click('reopen')
  expect(account).toHaveBeenCalledWith('reopen', undefined)
  await click('cancel')
})

it('키 목록이 비면 이름을 직접 받고 실패 뒤 키를 지운 채 다시 입력할 수 있다', async () => {
  const { start, click, el, model, show, account } = setup('approved', 'call', [])
  await start()
  await click('use-key')
  await click('issue')
  expect(account).toHaveBeenCalledWith('issue', 'openai')
  const key = el('model-key') as HTMLInputElement
  key.value = 'demo'
  await click('model-save')
  expect(el('manual').hidden).toBe(false)
  ;(el('model-name') as HTMLInputElement).value = 'local'
  await click('model-save')
  expect(model).toHaveBeenCalledWith({ preset: 'openai', key: 'demo', model: 'local', baseUrl: '' })
  show('model', { modelError: 'rejected' })
  expect(key.value).toBe('')
  expect(el('status').textContent).not.toContain('rejected')
  await click('custom')
  expect(el('issue').hidden).toBe(true)
  expect(el('address').hidden).toBe(false)
})

it('시작에서 실제로 출처를 표시하는 미디어 플랜의 성과 예측 가정을 안내한다', () => {
  const { el, show } = setup()
  show('choose')
  expect(el('choose').textContent).toContain('미디어 플랜에서 성과 예측에 쓴 가정의 출처를 확인할 수 있습니다.')
  expect(el('choose').textContent).not.toContain('모든 수치와 주장')
})

it.each(['cancel', 'login-key'])('승인 응답보다 %s 클릭이 먼저 처리돼도 한 번만 연결한다', async action => {
  const { el, start, click, account, approve } = setup()
  await start()
  await click('openai-codex')
  account.mockResolvedValueOnce({ value: 'approved' })
  await click(action)
  approve()
  await vi.waitFor(() => expect(el('connected').hidden).toBe(false))
  expect(el('code').textContent).toBe('')
  expect(account.mock.calls.filter(([name]) => name === 'choose')).toHaveLength(1)
})

it.each([false, true])('모델을 고르다가 돌아가면 원래 연결 화면을 유지한다 (메뉴 %s)', async menu => {
  const { el, show, start, click, approve } = setup()
  if (menu) {
    show('model', { menu, current: { method: 'subscription', name: 'ChatGPT 구독', provider: 'openai-codex', model: 'first' } })
  } else {
    await start()
    await click('openai-codex')
    approve()
    await vi.waitFor(() => expect(el('connected').hidden).toBe(false))
  }
  await click('change')
  await click('return')
  expect(el('continue').textContent).toBe(menu ? '닫기' : '계속')
  expect(el('switch').textContent).toBe(menu ? '바꾸기' : '다른 계정으로 바꾸기')
  expect(el('disconnect').hidden).toBe(!menu)
})

it('연결을 미뤘다가 메뉴에서 처음 로그인하면 닫기와 연결 끊기를 보인다', async () => {
  const { el, show, click, approve } = setup()
  show('model', { menu: true, current: { method: 'none' } })
  await vi.waitFor(() => expect(el('openai-codex')).toBeTruthy())
  await click('openai-codex')
  approve()
  await vi.waitFor(() => expect(el('connected').hidden).toBe(false))
  expect(el('continue').textContent).toBe('닫기')
  expect(el('disconnect').hidden).toBe(false)
})

it.each([['auth', 'API 키'], ['network', '네트워크'], ['http', '서비스에서 요청']])(
  '키 시험 오류 %s는 정해진 안내만 표시한다', async (kind, expected) => {
    const { start, click, el, show } = setup()
    await start()
    await click('use-key')
    show('model', { modelError: kind })
    expect(el('status').textContent).toContain(expected)
    if (kind !== 'auth') expect(el('status').textContent).not.toContain('키')
    show('model', { modelError: kind + ' 사용자 입력' })
    expect(el('status').textContent).not.toContain('사용자 입력')
  }
)

it('메뉴에서 로그인 재확인이 실패하면 설정을 유지하고 다시 확인할 수 있다', async () => {
  const { el, show, click, account } = setup()
  const current = { method: 'subscription', name: 'Nous Portal', provider: 'nous', model: 'first', verified: 'unconfirmed' }
  show('model', { menu: true, current })
  expect(el('disconnect').hidden).toBe(true)
  account.mockResolvedValueOnce({ value: current })
  await click('recheck')
  expect(el('status').textContent).toContain('확인하지 못했습니다')
  expect(el('verified').textContent).not.toContain('연결됨')
  account.mockResolvedValueOnce({ value: { ...current, verified: 'status' } })
  await click('recheck')
  expect(el('verified').textContent).toContain('연결됨')
  expect(el('disconnect').hidden).toBe(false)
})
