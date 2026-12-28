import rules from '../../plugin/haven_marketing/contracts/defaults/evidence_rules.json'
import { act } from 'react'
import { it, expect, vi } from 'vitest'
import { agent, workspace } from './workspace'
import pipelines from './pipelines.json'
import { card } from './workspace'

const at = '2026-12-01T00:00:00Z'
const version = (n: number) => ({
  version: n,
  run_id: 'run' + n,
  status: 'checked',
  effective: n === 2,
  read_at: at,
  created_at: at,
  stale: false,
  stale_reason: []
})
const artifacts = Array.from({ length: 10 }, (_, i) => ({
  artifact_id: 'a' + i,
  type: 'research',
  title: '시장 조사 ' + i,
  versions: [version(1), version(2)],
  effective_version: 2,
  archived: false
}))
const quote = '지난해 10% 증가했다.'
const unsafe = '<img src=x onerror=alert(1)>'
const detail = {
  ...artifacts[9],
  ...version(1),
  project_id: 'p',
  data: {
    questions: ['전년 변화'],
    facts: [{ id: 'f1', text: quote, quote, evidence_ids: ['ev1'] }],
    inferences: [{ id: 'i1', text: '수요 확대 가능성', fact_ids: ['f1'] }],
    open_questions: [
      {
        id: 'x',
        text: '성장률 30%',
        demoted: { from: 'fact', reasons: ['숫자가 든 문장이 원문 문장과 같지 않습니다.'] }
      }
    ]
  }
}
const ev = {
  id: 'ev1',
  source_uri: 'https://news.example',
  title: unsafe,
  level: 'L2',
  via: 'builtin',
  captured_at: at,
  text: unsafe + ' 지난해  10% 증가했다.',
  intact: true,
  cited_by: [],
  meta: { error: unsafe, final_url: 'https://news.example' }
}
const thread = {
  project_id: 'p',
  agent: agent.profile,
  session_id: 'worker',
  run_id: 'run1',
  artifact_id: null,
  version: null,
  created_at: at
}
const fixtures = {
  '/contracts/evidence_rules': { effective: rules },
  '/projects/p/artifacts': { artifacts },
  '/projects/p/evidence': { evidence: [ev] },
  '/artifacts/a9/versions/1': detail,
  '/artifacts/a9/versions/2': {
    ...detail,
    ...version(2),
    data: { ...detail.data, facts: [], inferences: [] }
  },
  '/evidence/ev1': ev,
  '/threads?project=p': { threads: [{ ...thread, run_id: 'run2', session_id: 'other' }, thread] },
  '/threads?artifact_id=a9': { threads: [{ ...thread, version: 2, session_id: 'other' }] },
  '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': {
    messages: [{ role: 'assistant', content: '조사한 결과입니다.' }]
  }
}
async function open(extra: Record<string, unknown> = {}) {
  const app = await workspace({ ...fixtures, ...extra })
  await app.click('산출물')
  await app.click('시장 조사 9v2 · 검사 통과 · 유효 버전')
  await app.change(app.el.querySelector('aside select')!, '1')
  return app
}
it('산출물 10개 중 과거 버전에서 한 번에 위임 대화, 두 번에 그 버전의 증거를 본다', async () => {
  const { click, el, request } = await open()
  expect(el.querySelector('q')?.textContent).toBe(quote)
  expect(el.textContent).toContain('근거 · 사실 1')
  expect(el.textContent).toContain('미확인 사유 · 숫자가')
  expect(el.textContent).not.toMatch(/확인된 사실|L2|demoted|open_questions/)
  await click('이 버전을 만든 대화')
  expect(el.textContent).toContain('위임 대화 · 읽기 전용')
  expect(el.textContent).toContain('조사한 결과입니다.')
  expect(el.querySelector('textarea')).toBeNull()
  expect(JSON.stringify(request.mock.calls)).not.toContain('/sessions/other')
  await click('출처 1 · 원문 대조')
  expect(el.querySelector('mark')?.textContent).toBe(quote)
  expect(el.querySelector('a')?.outerHTML).toMatch(/target="_blank" rel="noopener noreferrer"/)
  expect(el.querySelector('img,script')).toBeNull()
  expect(el.textContent?.split(unsafe).length).toBeGreaterThanOrEqual(4)
})
it('샘플에 동봉된 글은 인용구와 대조 등급만 표시하고 가상 주소를 열지 않는다', async () => {
  const bundled = {
    ...ev, project_id: 'sample', source_type: 'web_url', via: null,
    source_uri: 'https://damso.example/sample/buyer-survey'
  }
  const { click, el } = await open({ '/evidence/ev1': bundled })
  await click('출처 1 · 원문 대조')
  const panel = el.querySelector('.hv-panel')!
  expect(panel.textContent).toContain('인용구가 동봉한 샘플 글과 일치')
  expect(panel.textContent).toContain('● 원문 대조')
  expect(panel.textContent).not.toMatch(/외부 페이지|원문 열기|damso\.example/)
  expect(panel.querySelector('a')).toBeNull()
  expect(panel.querySelector('mark')?.textContent).toBe(quote)
})

it('샘플 프로젝트에서 브라우저로 수집한 글은 외부 주소와 원문 링크를 유지한다', async () => {
  const { click, el } = await open({
    '/evidence/ev1': { ...ev, project_id: 'sample', source_type: 'web_url' }
  })
  await click('출처 1 · 원문 대조')
  const panel = el.querySelector('.hv-panel')!
  expect(panel.textContent).toContain('외부 페이지에서 수집한 글')
  expect(panel.querySelector('a')?.href).toBe(new URL(ev.source_uri).href)
})

it('수치 사실 앞에 딸려 온 원문의 제목 줄은 문장과 떼어 흐리게 보인다(글은 바꾸지 않는다)', async () => {
  const { el } = await open({
    '/artifacts/a9/versions/1': {
      ...detail,
      data: { ...detail.data, facts: [{ id: 'f1', text: '연간 보고 2025\n' + quote, quote, evidence_ids: ['ev1'] }] }
    }
  })
  const cell = el.querySelector('table[aria-label="사실과 인용구"] td')!
  expect(cell.querySelector('.hv-meta')?.textContent).toBe('연간 보고 2025')
  expect(cell.querySelector('.hv-fact')?.textContent).toBe('1. ' + quote)
})
it.each([
  'javascript:alert(1)',
  'file:///tmp/a',
  'data:text/html,x',
  '//unsafe.example',
  'https://user:pass@example.com'
])('증거 링크 %s를 열 수 없고 파일 변경 오류를 그대로 표시한다', async (url) => {
  const { el, click, button, db } = await open({
    '/evidence/ev1': { ...ev, meta: { final_url: url } },
    'POST /evidence/ev1/confirm': Error('파일이 변경되었습니다.')
  })
  await click('출처 1 · 원문 대조')
  expect(el.querySelector('a')).toBeNull()
  db['/evidence/ev1'] = { ...ev, intact: false }
  await click('확인함')
  expect(el.textContent).toContain('파일이 변경되었습니다.')
  expect(button('확인함').disabled).toBe(true)
  expect(el.textContent).not.toContain('사람 확인')
})
it('확인함은 서버에 기록하고 새 등급을 읽는다', async () => {
  const { el, click, db, request } = await open({ 'POST /evidence/ev1/confirm': { ...ev, level: 'L3' } })
  await click('출처 1 · 원문 대조')
  db['/evidence/ev1'] = { ...ev, level: 'L3' }
  await click('확인함')
  expect(request).toHaveBeenCalledWith('/evidence/ev1/confirm', 'POST')
  expect(el.textContent).toContain('✓ 사람 확인')
})
it('파이프라인에서 CMO 에이전트에게 보낼 요청을 먼저 편집하고 에이전트 축에서 프로젝트로 거른다', async () => {
  const chat = vi.fn(async () => 'direct')
  const { el, click, change, request } = await workspace(
    {
      ...fixtures,
      '/agents': { agents: [{ ...agent, id: 'cmo', name: 'CMO 에이전트', profile: 'haven-cmo' }] },
      '/threads?agent=haven-cmo&project=p': { threads: [] },
      '/pipelines?project=p&include_archived=true': pipelines.list,
      '/settings': { team_mode: 'team' }
    },
    { chat }
  )
  await click('파이프라인')
  // 옛 스킬 탭의 기본 스킬 11개는 파이프라인 상세의 작업 시작 안내로 모두 옮겨졌다.
  expect(el.querySelector('.hv-pipelines [aria-disabled="true"] strong')?.textContent).toBe('대시보드')
  let skills = 0
  for (const pipe of pipelines.list.pipelines.filter(p => p.playbooks.length)) {
    await act(async () => card(el, pipe.name).click())
    skills += el.querySelectorAll('[aria-label="파이프라인 상세"] summary').length
  }
  expect(skills).toBe(11)
  // 기본 스킬은 모두 플레이북이 있다: 준비 중인 것이 없다.
  expect(el.textContent).not.toContain('준비 중')
  await act(async () => card(el, '리서치').click())
  await click('CMO 에이전트에게 위임하기')
  expect(chat).not.toHaveBeenCalled()
  expect(el.querySelector('textarea')!.value).toBe('경쟁사와 대상 고객을 조사해 주세요.')
  // 옛 스킬 탭에서 따로 위임하던 세 스킬은 그대로 입력 칸에만 각자의 초안을 채운다.
  for (const [pipe, skill] of [['리서치', '경쟁사 조사'], ['리서치', '오디언스 조사'], ['미디어믹스', '네이밍·UTM']]) {
    await click('파이프라인')
    await act(async () => card(el, pipe).click())
    await click('CMO 에이전트에게 ' + skill + ' 위임하기')
    expect(el.querySelector('textarea')!.value).toBe(skill + ' 작업을 부탁합니다. ')
  }
  expect(chat).not.toHaveBeenCalled()
  // 콘텐츠 기획은 따로 위임하지 않고 홈의 시작 버튼으로 연다(실제 시작 경로).
  await click('파이프라인')
  await act(async () => card(el, '기획').click())
  const plan = [...el.querySelectorAll('[aria-label="파이프라인 상세"] details')].find((d) => d.querySelector('summary')!.textContent!.startsWith('콘텐츠 기획'))!
  expect(plan.querySelector('summary')!.textContent).toBe('콘텐츠 기획 · 홈에서 시작')
  expect(plan.querySelector('button')).toBeNull()
  await click('홈')
  await click('콘텐츠 기획')
  // 홈의 콘텐츠 기획 버튼이 콘텐츠 기획 폼을 연다(폼이 콘텐츠 카탈로그를 읽는다).
  expect(request).toHaveBeenCalledWith('/content/catalog')
  await click('채팅')
  await change(el.querySelector('textarea')!, '경쟁사를 조사해 주세요.')
  await click('보내기')
  expect(chat).toHaveBeenCalledWith({
    project: 'p',
    profile: 'haven-cmo',
    text: '경쟁사를 조사해 주세요.',
    session: undefined
  })
  await click('에이전트별', el.querySelector('.hv-chat')!)
  expect(request).toHaveBeenCalledWith('/threads?agent=haven-cmo&project=p')
})

it('위임 기록은 자동 작업 지시문의 경로와 내부 키 없이 실제 요청과 제출한 조사 결과를 보여 준다', async () => {
  const { el, click } = await open({
    '/runs/run1': { status: 'succeeded', args: { request: '시장 점유율을 조사해 주세요.' } },
    '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': {
      messages: [
        {
          role: 'user',
          content: '# Kanban task t_test: running\nWorkspace: /private/tmp/private\nhaven_next'
        },
        {
          role: 'assistant',
          content: '',
          tool_calls: [
            {
              function: {
                name: 'haven_submit',
                arguments: JSON.stringify({ result: { summary: '점유율이 늘었습니다.' } })
              }
            }
          ]
        },
        { role: 'assistant', content: '끝. 마지막 도구 결과: {"run_id":"run1","status":"succeeded"}' }
      ]
    }
  })
  await click('이 버전을 만든 대화')
  expect(el.textContent).toContain('시장 점유율을 조사해 주세요.')
  expect(el.textContent).toContain('점유율이 늘었습니다.')
  expect(el.textContent).not.toMatch(/Kanban task|private|haven_next|succeeded|run_id/)
})
it('메시지의 출처 표시는 실제 증거만 열고 누락된 증거에는 경고한다', async () => {
  const { el, click } = await open({
    '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': {
      messages: [{ role: 'assistant', content: '근거 [E:ev1] 및 [E:missing]' }]
    }
  })
  await click('이 버전을 만든 대화')
  const history = el.querySelector('[aria-label="대화 내용"]')!
  expect(history.textContent).toContain('깨진 출처')
  expect(history.textContent).not.toContain('missing')
  await click('출처 1 · 원문 대조', history)
  expect(el.textContent).toContain('증거 상세')
  await click('프로젝트별')
  expect(el.textContent).not.toContain('증거 상세')
})

it('에이전트의 다른 프로젝트 대화는 그 프로젝트의 증거로만 대조한다', async () => {
  const { click, el } = await workspace({
    ...fixtures,
    '/projects': {
      projects: [
        { id: 'p', name: '가을' },
        { id: 'summer', name: '여름 행사' }
      ]
    },
    '/threads?agent=haven-researcher&project=p': { threads: [] },
    '/threads?agent=haven-researcher': { threads: [{ ...thread, project_id: 'summer' }] },
    '/projects/summer/evidence': { evidence: [{ ...ev, id: 'summer1', level: 'L3' }] },
    '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': {
      messages: [{ role: 'assistant', content: '근거 [E:summer1] 그리고 [E:ev1]' }]
    },
    '/evidence/summer1': { ...ev, title: '여름 조사', level: 'L3' }
  })
  await click('채팅')
  await click('에이전트별', el.querySelector('.hv-chat')!)
  await act(async () => el.querySelector<HTMLInputElement>('.hv-chat input[type=checkbox]')!.click())
  const history = el.querySelector('[aria-label="대화 내용"]')!
  expect(history.textContent).toContain('사람 확인')
  expect(history.textContent).not.toContain('원문 대조')
  expect(el.querySelector('.hv-chat')?.textContent).toContain('여름 행사')
  await click('출처 1 · 사람 확인', history)
  expect(el.textContent).toContain('여름 조사')
})

it.each([
  [
    'Acme 공식 설문에서 소비자는 발이 편한 신발을 선호한다고 답했다.',
    'ACME 공식 설문에서 소비자는 발이 편한 신발을 선호한다고 답했다.'
  ],
  [
    '“Acme”의 ‘서울’ 매출은 −１２,３４５원～２０,０００원이다.',
    '"acme"의 \'서울\' 매출은 -12345원~20000원이다.'
  ],
  [
    'Acme의 신규 고객은 서울에서 첫 주문을 마쳤다.',
    'acme의 신규 고객은\n서울에서 첫 주문을 마쳤다.'.normalize('NFD')
  ]
])('원문 표기를 유지하면서 대조 규칙으로 인용구를 강조한다 · %s', async (original, cited) => {
  const { el, click } = await open({
    '/evidence/ev1': { ...ev, text: '표본 3,000명. ' + original + ' 다음 문장.' },
    '/artifacts/a9/versions/1': {
      ...detail,
      data: { ...detail.data, facts: [{ ...detail.data.facts[0], quote: cited }] }
    }
  })
  await click('출처 1 · 원문 대조')
  expect(el.querySelector('mark')?.textContent).toBe(original)
})

it('숫자 낱말 가운데 잘린 구절을 건너뛰고 완전한 인용구에 표시한다', async () => {
  const { el, click } = await open({
    '/evidence/ev1': { ...ev, text: '지난해 10% 증가했다.2배라는 오기. 실제는 지난해 10% 증가했다.' }
  })
  await click('출처 1 · 원문 대조')
  expect(el.querySelector('mark')?.previousSibling?.textContent).toContain('실제는')
})

it.each([
  ['disconnected', '연결 안 됨'],
  ['needs_setup', '설정 필요'],
  ['error', '오류']
])('대체 브라우저 사유의 %s 상태를 연동 센터와 같은 말로 표시한다', async (code, label) => {
  const { el, click } = await open({
    '/evidence/ev1': { ...ev, meta: { fallback: 'ego_browser: ' + code } }
  })
  await click('출처 1 · 원문 대조')
  expect(el.textContent).toContain('ego 브라우저: ' + label)
  expect(el.textContent).not.toContain('브라우저: ' + code)
})

it('대소문자 무시가 꺼진 계약은 다른 표기의 인용구를 강조하지 않는다', async () => {
  const { el, click } = await open({
    '/contracts/evidence_rules': {
      effective: { match: { normalize: rules.match.normalize.filter((s) => s !== 'ignore_case') } }
    },
    '/evidence/ev1': { ...ev, text: 'Acme 공식 설문 결과입니다.' },
    '/artifacts/a9/versions/1': {
      ...detail,
      data: { ...detail.data, facts: [{ ...detail.data.facts[0], quote: 'ACME 공식 설문 결과입니다.' }] }
    }
  })
  await click('출처 1 · 원문 대조')
  expect(el.querySelector('mark')).toBeNull()
  expect(el.textContent).toContain('저장한 글에서 인용구를 찾지 못했습니다.')
})

it('여러 글자로 풀리는 대소문자는 원문과 같은 표기만 강조한다', async () => {
  const { el, click } = await open({
    '/evidence/ev1': { ...ev, text: 'STRAẞE 공식 설문 결과가 오늘 공개됐다.' },
    '/artifacts/a9/versions/1': {
      ...detail,
      data: {
        ...detail.data,
        facts: [{ ...detail.data.facts[0], quote: 'Straße 공식 설문 결과가 오늘 공개됐다.' }]
      }
    }
  })
  await click('출처 1 · 원문 대조')
  expect(el.querySelector('mark')).toBeNull()
})

it('승인 뒤에도 과거 도구 응답은 그때의 상태를 보여 준다', async () => {
  const { el, click, db, change } = await open({
    '/runs/run1': { status: 'waiting_human', args: { request: '조사해 주세요.' } },
    '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': {
      messages: [
        { role: 'user', content: '# Kanban task t1' },
        { role: 'assistant', content: '마지막 도구 결과: {"run_id":"run1","status":"waiting_human"}' }
      ]
    }
  })
  await click('이 버전을 만든 대화')
  const reply = () => el.querySelector('.hv-reply .hv-prose')?.textContent
  const before = reply()
  expect(before).toContain('내 차례')
  db['/runs/run1'] = { status: 'succeeded', args: { request: '조사해 주세요.' } }
  await click('홈')
  await click('산출물')
  await click('시장 조사 9v2 · 검사 통과 · 유효 버전')
  await change(el.querySelector('aside select')!, '1')
  await click('이 버전을 만든 대화')
  expect(reply()).toBe(before)
})

it('순서가 바뀌거나 잘린 도구 응답에 내부 값과 근거 없는 완료를 보이지 않는다', async () => {
  const { el, click } = await open({
    '/api/sessions/worker/messages?profile=haven-researcher&inline_images=false': {
      messages: [
        { role: 'assistant', content: '마지막 도구 결과: {"status":"waiting_human","assignee":"haven-cmo","playbook":"brief.create","run_id":"run1"}' },
        { role: 'assistant', content: '{"playbook_id":"brief.create","profile":"haven-cmo","session_id":"secret' },
        { role: 'assistant', content: '{"run_id":"run1","status":"succeeded"' },
        { role: 'assistant', content: '응답 예시 {"매출":42}' }
      ]
    }
  })
  await click('이 버전을 만든 대화')
  const history = el.querySelector('[aria-label="대화 내용"]')!.textContent
  expect(history).not.toMatch(/haven-cmo|brief.create|secret|run_id|waiting_human|마쳤|완료/)
  expect(history).toContain('내 차례')
  expect(history).toContain('응답 예시 {"매출":42}')
})
