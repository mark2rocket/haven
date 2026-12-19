import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { workspace } from './workspace'
import kit from '../../plugin/haven_marketing/contracts/defaults/brand_kit.json'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'
import catalog from '../../plugin/haven_marketing/playbooks/catalog.json'
import fixture from '../../evals/judge-fixtures.json'

const path = '/contracts/brand_kit?project=p'
const time = '2026-12-01T09:00:00Z'
const version = { version: 1, status: 'checked', effective: true, stale: false, created_at: time, read_at: time }
const plan = {
  ...fixture['content.plan/angles'], ...fixture['content.plan/score'], ...fixture['content.plan/outline'],
  angle_type: 'benefit', strategy_id: 'strategy', channel: 'meta', placement: 'feed', cta: 'shop_now'
}
const evidence = {
  id: 'ev', level: 'L2', title: '<img onerror=alert(1)>', source_uri: 'https://example.org',
  text: '가입 20% 증가', captured_at: time, intact: true, cited_by: [], meta: {}
}
const line = { text: '가입 20% 증가', evidence_ids: ['ev'] }
const copy = {
  ...fixture['copy.write/write'], plan_id: 'plan', frame: 'PAS', channel: 'meta', placement: 'feed',
  format: 'ad_copy', excluded: [{ index: 1, fields: ['hook'], reason: 'evidence' }],
  variants: [{ ...fixture['copy.write/write'].variants[0], hook: line }],
  qa: { ok: true, counts: [{ hook: 9, body: 21 }], overlaps: [], violations: [] }
}
function item(artifact_id: string, title: string, type: string) {
  return { artifact_id, title, type, effective_version: 1, versions: [
    { ...version, status: type === 'strategy' ? 'approved' : 'checked' }
  ], archived: false }
}
const artifacts = [item('strategy', '캠페인', 'strategy'), item('plan', '기획안', 'content_plan'),
  item('copy', '카피안', 'copy'), item('brief', '시안 지침', 'creative_brief')]
const db = {
  '/projects/p/artifacts': { artifacts },
  '/projects/p/evidence': { evidence: [evidence] }, '/evidence/ev': evidence,
  '/content/catalog': catalog.fixed, '/contracts/channel_vocab?project=p': { name: 'channel_vocab', effective: vocab, schema: {}, versions: { global: 1, project: null } },
  '/artifacts/plan/versions/1': { ...artifacts[1], ...version, project_id: 'p', data: plan },
  '/artifacts/copy/versions/1': { ...artifacts[2], ...version, project_id: 'p', data: copy },
  '/artifacts/brief/versions/1': { ...artifacts[3], ...version, project_id: 'p', data: {
    ...fixture['creative.brief/direction'], ...fixture['creative.brief/templates'], selected: 0
  } },
  'POST /runs': { status: 'queued', run_id: 'run' }
}
async function view(title: string, extra = {}) {
  const app = await workspace({ ...db, ...extra })
  await app.click('산출물')
  await app.click(title + 'v1 · 검사 통과 · 유효 버전')
  return app
}

it('키트를 저장하기 전 합성을 막고 프로젝트에만 일곱 필드를 저장한다', async () => {
  const { click, button, el, change, request } = await workspace({
    ...db, [path]: { effective: kit, versions: { project: null } }, ['PUT ' + path]: { version: 1 }
  })
  await click('홈')
  await click('소재 합성')
  expect(button('실행 시작').disabled).toBe(true)
  expect(el.textContent).toContain('브랜드 키트를 먼저')
  await click('설정')
  await click('브랜드 키트')
  expect(el.textContent).not.toContain('전역')
  await change(el.querySelector('[name=tone_rules]')!, '말투는 부드럽게. 2번 강조하지 마세요.')
  await change(el.querySelector('[name=banned_words]')!, '무료\n보장')
  await click('브랜드 키트 저장')
  const { version, logo, ...fields } = kit
  expect(request).toHaveBeenCalledWith(path, 'PUT', { content: {
    ...fields, logo: { placement: logo.placement }, tone_rules: ['말투는 부드럽게. 2번 강조하지 마세요.'],
    banned_words: ['무료', '보장']
  } })
})

it('선택한 로고의 서버 원본만 저장하고 새 버전에서 제거한다', async () => {
  const source_id = 'a'.repeat(64)
  const { el, click, button, request, db } = await workspace({
    [path]: { effective: kit, versions: { project: null } },
    'POST /projects/p/assets/sources': { source_id },
    ['PUT ' + path]: ({ content }: { content: unknown }) => {
      db[path] = { effective: content, versions: { project: 1 } }
      return { version: 1 }
    }
  })
  await click('설정')
  await click('브랜드 키트')
  const input = el.querySelector('input[type=file]')!
  await act(async () => {
    Object.defineProperty(input, 'files', { value: [new File(['png'], '<img>.png')] })
    input.dispatchEvent(new Event('change', { bubbles: true }))
  })
  await act(async () => {
    button('브랜드 키트 저장').click()
    await vi.waitFor(() => expect(request).toHaveBeenCalledWith(path, 'PUT', {
      content: expect.objectContaining({ logo: { file: source_id, placement: 'top_left' } })
    }))
  })
  expect(request).toHaveBeenCalledWith('/projects/p/assets/sources', 'POST', { content_base64: 'cG5n' })
  await act(async () => el.querySelector<HTMLInputElement>('form input[type=checkbox]')!.click())
  await click('브랜드 키트 저장')
  expect(request).toHaveBeenCalledWith(path, 'PUT', { expected_version: 1,
    content: expect.objectContaining({ logo: { placement: 'top_left' } }) })
})

it('이전 로고 경로를 열지 않고 지원 글꼴과 기존 금지어, 버전으로 복구한다', async () => {
  const { el, click, request } = await workspace({
    [path]: Object.assign(Error('이전 형식'), { status: 422, project_layer: {
      version: 3, logo: { file: '../logo.png' }, fonts: { heading: 'unsupported' }, banned_words: ['보장']
    } }), ['PUT ' + path]: { version: 4 }
  })
  await click('설정')
  await click('브랜드 키트')
  expect(el.textContent).not.toMatch(/logo.png|unsupported/)
  await click('브랜드 키트 저장')
  expect(request).toHaveBeenCalledWith(path, 'PUT', { expected_version: 3, content: expect.objectContaining({
    logo: { placement: 'top_left' }, fonts: kit.fonts, banned_words: ['보장']
  }) })
})

it('폴더에서 고른 원본 수와 크기를 검사하고 파일 이름을 텍스트로 표시한다', async () => {
  const { el, click, request } = await workspace()
  await click('홈')
  await click('소재 가져오기')
  await act(async () => el.querySelector<HTMLInputElement>('form input[type=checkbox]')!.click())
  const input = el.querySelector<HTMLInputElement>('input[type=file]')!
  expect(input.hasAttribute('webkitdirectory')).toBe(true)
  const file = new File([''], '<img src=x>.png')
  async function choose(n: number) {
    await act(async () => {
      Object.defineProperty(input, 'files', { value: Array(n).fill(file), configurable: true })
      input.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await act(async () => input.form!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  }
  await choose(11)
  expect(el.textContent).toContain('최대 10장')
  expect(el.textContent).toContain(file.name)
  expect(el.querySelector('img')).toBeNull()
  await choose(1)
  expect(el.textContent).toContain('8MiB 이하')
  expect(request.mock.calls.some(([, method]) => method === 'POST')).toBe(false)
})

it('기획의 앵글과 점수표에서 다른 앵글로 새 버전을 요청한다', async () => {
  const { el, click, request, change } = await view('기획안')
  expect(el.querySelectorAll('tbody tr')).toHaveLength(5)
  expect(el.textContent).toContain('혜택 ✓ 선정')
  await click('다른 앵글로 기획')
  await change(el.querySelector('select[name=angle_type]')!, 'story')
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', { project: 'p', playbook: 'content.plan',
    args: { strategy_id: 'strategy', artifact_id: 'plan', angle_type: 'story' } })
})

it('카피 수는 요청 문장에서 가져오지 않고 숫자 입력을 지정한 경우만 보낸다', async () => {
  const { el, click, request, change } = await view('기획안')
  await click('카피 작성')
  await change(el.querySelector('textarea')!, '9개 만들어 줘')
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', { project: 'p', playbook: 'copy.write',
    args: { plan_id: 'plan', request: '9개 만들어 줘' } })
  await click('카피 작성')
  await change(el.querySelector('input[name=count]')!, '3')
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', { project: 'p', playbook: 'copy.write',
    args: { plan_id: 'plan', count: 3 } })
})

it('숫자 줄의 근거와 제외된 원래 번호를 보이고 출처 패널에서 증거를 글로 읽는다', async () => {
  const { el, click, request } = await view('카피안')
  expect(el.querySelector('.hv-source')?.parentElement?.textContent).toContain('가입 20% 증가')
  expect(el.textContent).toContain('원래 2번 · 후킹')
  expect(el.textContent).toContain('의역')
  expect(el.textContent).not.toMatch(/ad_copy|evidence_ids|shop_now|L2|문제없음/)
  await click('출처 1 · 원문 대조')
  expect(el.textContent).toContain(evidence.title)
  expect(el.querySelector('img')).toBeNull()
  await click('증거 닫기')
  await click('소재 브리프 만들기')
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', { project: 'p', playbook: 'creative.brief',
    args: { plan_id: 'plan', copy_id: 'copy' } })
})

it('장문 제목과 본문에도 각각 증거를 붙인다', async () => {
  const key = '/artifacts/copy/versions/1'
  const { el } = await view('카피안', { [key]: { ...db[key], data: { ...copy, format: 'longform',
    variants: [{ sections: [{ heading: line, body: line }] }], excluded: [
      { index: 0, fields: ['sections/0/heading'], reason: 'evidence' }
    ] } } })
  expect(el.querySelectorAll('.hv-source')).toHaveLength(2)
  expect(el.textContent).toContain('섹션 1 제목')
})

it('카피 어휘 위반에 허용된 행동 유도 문구를 표시한다', async () => {
  const { el, click } = await workspace({ ...db, '/playbooks': { playbooks: [] },
    '/inbox?project=p': { items: [{ tag: 'input_needed', ref: { id: 'r' }, playbook_id: 'copy.write',
      actions: ['resume'], reason: { message: '카피 검사 실패', violations: [
        { field: '/variants/0/cta', kind: 'vocab', message: '등록된 CTA를 선택한다', allowed: ['shop_now'] }
      ] } }] }
  })
  await click('홈')
  expect(el.textContent).toContain('변형 1 행동 유도')
  expect(el.textContent).toContain('지금 구매하기')
  expect(el.textContent).not.toContain('shop_now')
})

it('저장 중 변경은 멈춘 단계만 재시도하지 않고 기존 인자로 처음부터 재개한다', async () => {
  const args = { source_id: 'f'.repeat(64) }
  const message = '소재 선택 후 계약이 바뀌었다. 처음부터 다시 실행한다'
  const { el, click, request } = await workspace({
    '/playbooks': { playbooks: [] }, '/runs/r': { args }, 'POST /runs/r/resume': { status: 'queued' },
    '/inbox?project=p': { items: [{ tag: 'input_needed', ref: { id: 'r' }, playbook_id: 'asset.compose',
      actions: ['retry-step', 'resume', 'cancel'], reason: { message, violations: [
        { field: '/variants/0/body', kind: 'banned', message: '금지어가 들어 있다 (보장)' }
      ] } }] }
  })
  await click('홈')
  expect(el.textContent).toContain(message)
  expect(el.textContent).toContain('변형 1 본문')
  expect(el.textContent).toContain('금지어가 들어 있다 (보장)')
  await click('처음부터 다시 실행')
  expect(request).toHaveBeenCalledWith('/runs/r/resume', 'POST', { args })
})
