import { act } from 'react'
import { expect, it } from 'vitest'
import { workspace, agent } from './workspace'
// 앞 노드의 e2e(scripts/e2e-team-models.sh)가 실제 Hermes에서 받은 응답이다. 손으로 고치지 않는다.
import views from './team-models.json'

const roster = [
  ['cmo', 'CMO 에이전트', 'Haven CMO. 브리프와 전략을 쓰고 플레이북을 고른다.'],
  ['researcher', '리서치 에이전트', 'Haven 리서처. 시장·경쟁사·오디언스를 조사하고 사실과 추론을 나눠 적는다.'],
  ['performance', '퍼포먼스 에이전트', 'Haven 퍼포먼스. 미디어믹스, 증분 설계·분석과 네이밍·UTM 표를 맡는다.'],
  ['content', '콘텐츠 에이전트', 'Haven 콘텐츠. 콘텐츠 기획, 카피, 소재 브리프와 이미지 소재를 만든다.'],
  ['analyst', '분석가', 'Haven 퍼포먼스. 미디어믹스, 증분 설계·분석과 네이밍·UTM 표를 맡는다.']
].map(([id, name, description]) => ({ ...agent, id, name, description, profile: 'haven-' + id, model: 'gpt-5.6-sol' }))

async function open(responses: Record<string, unknown>, agents = roster, editing = true, desktop = false) {
  const page = await workspace({ '/agents': { agents }, ...responses }, desktop ? { embedded: false } : {})
  await page.click('설정')
  await page.click('AI 모델')
  if (editing) await page.click('수정')
  const rows = () => [...page.el.querySelectorAll<HTMLSelectElement>('.hv-model-row select')]
  const card = (title: string) => page.el.querySelector<HTMLElement>(`[aria-label="${title}"]`)!
  const puts = () => page.request.mock.calls.filter(([, method]) => method === 'PUT')
  return { ...page, rows, card, puts }
}

it('세 묶음과 에이전트별 모델을 실제 목록으로 보이고, 고른 적 없는 묶음을 선택됨으로 보이지 않는다', async () => {
  const { el, rows, card, button } = await open({ '/team-models': views.initial })
  expect(el.textContent).toContain('연결한 계정에서 쓸 수 있는 모델만 보입니다')
  expect(el.textContent).not.toMatch(/팀원|리서처|에이전트 에이전트/)
  expect(el.textContent).toContain('연결: OpenAI API 키')
  expect(el.textContent).toContain('새 대화와 새 작업부터 적용됩니다')
  expect(card('균형').textContent).toContain('추천')
  expect(card('균형').textContent).toContain('퍼포먼스 에이전트 · gpt-5.6-luna')
  expect(card('절약').textContent).toContain('전략·조사 품질이 낮아질 수 있습니다')
  // selected는 지금 배정과 같은 묶음을 계산한 값이다. 운영자가 고른 것처럼 쓰지 않는다.
  expect(card('품질 우선').textContent).toContain('지금 배정과 같음')
  expect(el.textContent).not.toContain('선택됨')
  expect(button('품질 우선 적용').disabled).toBe(true)
  expect(rows().map((s) => [s.ariaLabel, s.value])).toEqual([
    ['CMO 에이전트 모델', 'gpt-5.6-sol'],
    ['리서치 에이전트 모델', 'gpt-5.6-sol'],
    ['퍼포먼스 에이전트 모델', 'gpt-5.6-sol'],
    ['콘텐츠 에이전트 모델', 'gpt-5.6-sol']
  ])
  expect([...rows()[0].options].map((o) => o.value)).toEqual(views.initial.models)
  expect(el.textContent).toContain('품질 우선 묶음과 같음')
  expect(el.textContent).toContain('조사하고 사실과 추론을')
  expect(el.textContent).not.toMatch(/Claude|위임|openai\b|\d+\s*(%|원|배|초)/)
})

it('묶음은 확인 뒤에만 저장하고, 저장 뒤에는 보낸 값이 아니라 다시 읽은 값을 보인다', async () => {
  let reads = 0
  const { el, click, puts, request, rows } = await open({
    // 첫 읽기는 지금 배정, 저장 뒤의 읽기는 실제 저장 결과(여기서는 보낸 것과 다른 값)다.
    '/team-models': () => (reads++ ? views.manual : views.initial),
    'PUT /team-models': views.balanced
  })
  await click('균형 적용')
  expect(puts()).toEqual([])
  const confirm = el.querySelector('[aria-labelledby="hv-models-confirm"]')!
  expect(document.activeElement?.id).toBe('hv-models-confirm')
  expect(confirm.textContent).toContain('퍼포먼스 에이전트: gpt-5.6-sol → gpt-5.6-luna')
  expect(confirm.textContent).toContain('콘텐츠 에이전트: gpt-5.6-sol → gpt-5.6-luna')
  expect(confirm.textContent).not.toContain('CMO 에이전트:')
  expect(confirm.textContent).toContain('하나라도 실패하면 아무것도 바꾸지 않습니다')
  await click('확인하고 저장')
  expect(puts()).toEqual([['/team-models', 'PUT', { assignments: views.balanced.assignments }]])
  expect(request.mock.calls.at(-1)).toEqual(['/team-models'])
  const result = el.querySelector('[role=status].hv-sheet')!
  expect(document.activeElement).toBe(result)
  expect(result.textContent).toContain('저장했습니다')
  expect(result.textContent).toContain('퍼포먼스 에이전트 · gpt-5.6-sol')
  expect(result.textContent).toContain('콘텐츠 에이전트 · gpt-5.6-luna')
  expect(rows().map((s) => s.value)).toEqual(Object.values(views.manual.assignments))
  expect(el.textContent).toContain('직접 고름')
})

it('시험 호출 중에는 확인 중을 보이고 다시 누를 수 없다', async () => {
  let finish!: (value: unknown) => void
  const { el, click, button } = await open({
    '/team-models': views.initial,
    'PUT /team-models': () => new Promise((resolve) => (finish = resolve))
  })
  await click('절약 적용')
  expect(el.textContent).toContain('전략·조사 품질이 낮아질 수 있습니다')
  await click('확인하고 저장')
  expect(el.querySelector('[role=status]')?.textContent).toContain('시험 호출로 확인하고 있습니다')
  expect(button('확인하고 저장').disabled).toBe(true)
  expect(button('취소').disabled).toBe(true)
  expect(el.textContent).not.toContain('저장했습니다')
  await act(async () => finish(views.initial))
})

it('시험 호출이 거부되면 다시 읽어 아무것도 바뀌지 않았음과 이유를 보인다', async () => {
  const { el, click, change, rows } = await open({
    '/team-models': views.initial,
    'PUT /team-models': () => Promise.reject(new Error(views.failure.body.error))
  })
  await change(rows()[3], 'gpt-5.6-terra')
  expect(el.textContent).toContain('직접 고름')
  await click('바뀌는 내용 확인')
  expect(el.textContent).toContain('콘텐츠 에이전트: gpt-5.6-sol → gpt-5.6-terra')
  await click('확인하고 저장')
  const alert = el.querySelector('[role=alert]')!
  expect(document.activeElement).toBe(alert)
  expect(alert.textContent).toContain('저장하지 않았습니다. 아무것도 바뀌지 않았습니다.')
  // 플러그인 원문(평서체·HTTP 코드) 대신 이 화면의 말로 이유를 보인다.
  expect(alert.textContent).toContain('시험 호출에서 모델 연결을 확인하지 못했습니다.')
  expect(alert.textContent).not.toContain('HTTP')
  expect(alert.textContent).toContain('콘텐츠 에이전트 · gpt-5.6-sol')
  expect(el.textContent).not.toContain('저장했습니다')
  // 고르던 값은 남겨 다시 고를 수 있게 한다.
  expect(rows()[3].value).toBe('gpt-5.6-terra')
})

it('실패 뒤 다시 읽은 값이 처음과 다르면 바뀌지 않았다고 말하지 않는다', async () => {
  let reads = 0
  const { el, click } = await open({
    '/team-models': () => (reads++ ? views.manual : views.initial),
    'PUT /team-models': () => Promise.reject(new Error(views.failure.body.error))
  })
  await click('균형 적용')
  await click('확인하고 저장')
  const alert = el.querySelector('[role=alert]')!
  expect(alert.textContent).not.toContain('아무것도 바뀌지 않았습니다')
  expect(alert.textContent).toContain('지금 값을 다시 읽었습니다')
  expect(alert.textContent).toContain('퍼포먼스 에이전트 · gpt-5.6-sol')
})

it('직접 입력 주소는 묶음 대신 이유와 에이전트별 고르기만 보인다', async () => {
  const { el, rows, card } = await open({ '/team-models': views.custom })
  expect(el.querySelector('[aria-label="모델 묶음"]')).toBeNull()
  expect(card('균형')).toBeNull()
  // 사유는 추천 자리에 한 번만 쓰고, 수정에서는 팀원별 고르기만 펼친다.
  expect(el.querySelector('[aria-labelledby="hv-models-recommend"]')?.textContent).toContain(views.custom.bundles.balanced.reason)
  expect(el.textContent.split(views.custom.bundles.balanced.reason)).toHaveLength(2)
  expect(el.textContent).toContain('연결: 직접 입력한 주소의 API 키')
  expect(rows()).toHaveLength(5)
  expect(rows().every((s) => !s.disabled)).toBe(true)
  // 묶음이 없으면 묶음과 비교한 표시도 없다.
  expect(el.textContent).not.toMatch(/직접 고름|묶음과 같음/)
})

it('바꿀 수 없는 설치는 읽기 전용과 이유를 보이고 고를 수 없다', async () => {
  const { el, rows, puts } = await open({ '/team-models': views.readonly }, roster, false, true)
  expect(el.querySelector('[role=note]')?.textContent).toBe('읽기 전용 ' + views.readonly.reason)
  // 데스크탑의 "AI 계정" 메뉴는 Haven이 관리하는 설치에만 있다. 사유도 한 번만 쓴다.
  expect(el.textContent).not.toMatch(/메뉴의|메뉴 막대/)
  expect(el.textContent.split(views.readonly.reason)).toHaveLength(2)
  expect(el.querySelector('[aria-labelledby="hv-models-recommend"]')).toBeNull()
  expect([...el.querySelectorAll('button')].some((b) => b.textContent === '수정')).toBe(false)
  expect(el.querySelector('[aria-labelledby="hv-models-now"]')?.textContent).toContain('분석가 · gpt-5.6-sol')
  // 기존 Hermes에 얹은 설치는 연결을 읽지 않는다. 연결 안 됨이라고 단정하지 않는다.
  expect(el.textContent).not.toMatch(/연결:|연결 안 됨|직접 고름/)
  expect(rows()).toHaveLength(0)
  expect(el.textContent).not.toContain('추천대로 바꾸기')
  expect(puts()).toEqual([])
})

it('진행 중인 작업이 있으면 확인 단계에서 그 작업은 이전 모델로 이어진다고 알린다', async () => {
  const busy = roster.map((a) => (a.id === 'performance' ? { ...a, active_runs: 1 } : a))
  const { el, click } = await open({ '/team-models': views.initial }, busy)
  await click('균형 적용')
  expect(el.textContent).toContain('퍼포먼스 에이전트에게 진행 중인 작업이 있습니다. 그 작업은 이전 모델로 이어집니다.')
})

it('여러 기본 에이전트의 진행 안내에서는 끝에만 에이전트를 붙인다', async () => {
  const busy = roster.slice(0, 4).map(a => ({ ...a, active_runs: 1 }))
  const { el, click } = await open({ '/team-models': views.initial }, busy)
  await click('균형 적용')
  expect(el.textContent).toContain('퍼포먼스·콘텐츠 에이전트에게 진행 중인 작업이 있습니다.')
})

it('진행 중인 에이전트가 바뀌지 않으면 그 안내를 하지 않는다', async () => {
  const busy = roster.map((a) => (a.id === 'performance' ? { ...a, active_runs: 1 } : a))
  const { el, click, rows, change } = await open({ '/team-models': views.initial }, busy)
  await change(rows()[1], 'gpt-5.6-luna')
  await click('바뀌는 내용 확인')
  expect(el.textContent).toContain('리서치 에이전트: gpt-5.6-sol → gpt-5.6-luna')
  expect(el.textContent).not.toContain('진행 중인 작업이 있습니다')
})

it('데스크탑에서 바꿀 수 있는 설치는 계정과 기본 모델을 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 바꾼다고 알린다', async () => {
  const { el } = await open({ '/team-models': views.initial }, roster, false, true)
  expect(el.querySelector('[aria-label="설정 항목"]')?.textContent).not.toContain('AI 계정')
  expect(el.textContent).toContain('계정과 기본 모델은 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 바꿉니다.')
})

it('1인 모드는 CMO 에이전트만 보이고 추천 설명도 CMO 에이전트만으로 말한다', async () => {
  const cmo = views.initial.assignments.cmo
  const solo = {
    ...views.initial,
    assignments: { cmo },
    selected: null,
    bundles: Object.fromEntries(
      Object.entries(views.initial.bundles).map(([key, row]) => [key, { ...row, assignments: row.assignments && { cmo: row.assignments.cmo } }])
    )
  }
  const { el, rows } = await open({ '/team-models': solo })
  expect(rows()).toHaveLength(1)
  const recommend = el.querySelector('[aria-labelledby="hv-models-recommend"]')!
  expect(recommend.textContent).toContain('판단을 맡는 CMO 에이전트가 상위 모델을 씁니다.')
  expect(el.textContent).not.toMatch(/리서치 에이전트|퍼포먼스·콘텐츠/)
})

it('취소하면 고르던 값을 버리고 저장하지 않는다', async () => {
  const { el, click, puts, rows } = await open({ '/team-models': views.initial })
  await click('균형 적용')
  await click('취소')
  expect(puts()).toEqual([])
  expect(rows().map((s) => s.value)).toEqual(Object.values(views.initial.assignments))
  expect(el.textContent).toContain('지금 배정과 같음')
})

it('관리의 에이전트 카드는 모델을 그대로 보이고 바꾸기가 이 화면을 연다', async () => {
  // /agents의 model은 프로필 설정에서 읽은 값이라 같은 시점의 배정과 맞춘다.
  const assigned = roster.map((a) => ({ ...a, model: views.balanced.assignments[a.id as 'cmo'] ?? a.model }))
  const { el, click } = await open({ '/team-models': views.balanced }, assigned)
  await click('관리·연동')
  expect(el.textContent).toContain('모델 gpt-5.6-luna')
  await click('퍼포먼스 에이전트 모델 바꾸기')
  expect(el.querySelector('#hv-models-title')).toBeTruthy()
  expect(el.querySelector('[aria-label="설정 항목"] [aria-current=page]')?.textContent).toBe('AI 모델')
})

it('처음에는 지금 배정과 Haven 추천(균형)만 보이고, 수정을 눌러야 묶음과 에이전트별 고르기가 펼쳐진다', async () => {
  const { el, click, rows, puts, button } = await open({ '/team-models': views.initial }, roster, false)
  expect(el.querySelector('[aria-label="모델 묶음"]')).toBeNull()
  expect(rows()).toHaveLength(0)
  expect(el.querySelector('[aria-labelledby="hv-models-now"]')?.textContent).toContain('퍼포먼스 에이전트 · gpt-5.6-sol')
  const recommend = el.querySelector('[aria-labelledby="hv-models-recommend"]')!
  expect(recommend.textContent).toContain('퍼포먼스 에이전트 · gpt-5.6-luna')
  expect(el.textContent).not.toContain('품질 미보증')
  expect(button('수정').getAttribute('aria-expanded')).toBe('false')
  // 자동으로 바꾸지 않는다. 누르면 같은 확인 단계를 거친다.
  await click('추천대로 바꾸기')
  expect(puts()).toEqual([])
  expect(document.activeElement?.id).toBe('hv-models-confirm')
  expect(el.textContent).toContain('퍼포먼스 에이전트: gpt-5.6-sol → gpt-5.6-luna')
  await click('취소')
  await click('수정')
  expect(button('수정').getAttribute('aria-expanded')).toBe('true')
  expect(el.querySelector('[aria-label="모델 묶음"]')).toBeTruthy()
  expect(rows()).toHaveLength(4)
  await click('수정')
  expect(rows()).toHaveLength(0)
})

it('지금 배정이 추천과 같으면 바꾸기 대신 추천 배정과 같음을 보인다', async () => {
  const { el } = await open({ '/team-models': views.balanced }, roster, false)
  const recommend = el.querySelector('[aria-labelledby="hv-models-recommend"]')!
  expect(recommend.textContent).toContain('추천 배정과 같음')
  expect(el.textContent).not.toContain('추천대로 바꾸기')
})
