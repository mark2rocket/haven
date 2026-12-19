import { act } from 'react'
import { expect, it, vi, afterEach } from 'vitest'
import { workspace } from './workspace'
import naming from '../../plugin/haven_marketing/contracts/defaults/naming_rules.json'

const time = '2026-12-01T12:00:00Z'
function asset(code: string, version = 1, status = 'approved') {
  return {
    artifact_id: code, type: 'asset', title: '소재', version, status, effective: status === 'approved',
    created_at: time, archived: false, read_at: null, stale: false, stale_reason: [], run_id: 'run',
    origin_kind: 'generated', image_url: '/projects/p/assets/' + code + '/versions/' + version + '/image',
    data: { template_id: 't_1x1_a', creative_code: code, brief_id: 'b', copy_id: 'copy', plan_id: 'plan',
      qa: { ok: true, manual_review: true, width: 1080, height: 1080, bytes: 2048 } }
  }
}
const older = asset('cr0001', 1, 'superseded')
const current = asset('cr0001', 2)
const imported = { ...asset('cr0002', 1, 'in_review'), origin_kind: 'imported',
  data: { ...current.data, template_id: null, creative_code: 'cr0002', brief_id: null } }
const assets = [older, current, imported, { ...asset('cr0003'), archived: true },
  { ...asset('cr0004'), stale: true }, { ...asset('cr0005'), data: { ...current.data, creative_code: 'cr0005', brief_id: 'other' } }]
const fixtures = {
  '/projects/p/assets': { assets },
  '/projects/p/artifacts': { artifacts: [
    { artifact_id: 'b', title: '판매', type: 'brief', effective_version: 1, versions: [asset('b')] },
    { ...current, effective_version: 2, versions: [older, current] }
  ] },
  '/contracts/naming_rules?project=p': { effective: naming },
  ...Object.fromEntries(assets.map(a => [a.image_url, new ArrayBuffer(10)])),
  'POST /runs': { status: 'queued' }
}
afterEach(() => vi.unstubAllGlobals())
async function hub(extra = {}) {
  const app = await workspace({ ...fixtures, ...extra })
  await app.click('산출물')
  await app.click('소재 허브')
  return app
}

it('격자·표에서 같은 선택을 유지하고 시안과 같은 코드의 버전을 나란히 본다', async () => {
  const create = vi.fn(() => 'blob:preview')
  const revoke = vi.fn()
  vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = revoke })
  const { el, click, request } = await hub()
  expect(el.querySelectorAll('.hv-gallery img')).toHaveLength(4)
  expect(el.textContent).not.toContain('cr0003')
  expect(el.textContent).toContain('가져옴')
  expect(el.textContent).toContain('합성')
  expect(request).toHaveBeenCalledWith(current.image_url, 'GET', undefined, true)
  await act(async () => el.querySelector<HTMLInputElement>('[aria-label="cr0001 비교 선택"]')!.click())
  await click('표')
  expect(revoke).toHaveBeenCalledTimes(4)
  expect(el.querySelectorAll('tbody tr')).toHaveLength(4)
  await act(async () => el.querySelector<HTMLInputElement>('[aria-label="cr0002 비교 선택"]')!.click())
  await click('나란히 보기')
  expect(el.querySelector('.hv-pair')?.textContent).toMatch(/cr0001.*cr0002/)
  await click('비교 닫기')
  await click('버전 비교')
  expect(el.querySelector('.hv-pair')?.textContent).toMatch(/cr0001 · v1.*cr0001 · v2/)
  expect(el.querySelector('.hv-pair')?.textContent).not.toContain('cr0002')
  expect(request).toHaveBeenCalledWith(older.image_url, 'GET', undefined, true)
  await click('홈')
  expect(revoke).toHaveBeenCalledTimes(create.mock.calls.length)
})

it('다른 프로젝트나 외부 주소에 이미지 요청을 하지 않는다', async () => {
  for (const image_url of ['https://example.org/x', '/projects/other/assets/cr0001/versions/2/image']) {
    const { el, request } = await hub({ '/projects/p/assets': { assets: [{ ...current, image_url }] } })
    expect(el.textContent).toContain('이미지 경로를 확인할 수 없습니다')
    expect(request.mock.calls.some(([path]) => path === image_url)).toBe(false)
    expect(el.querySelector('img')).toBeNull()
  }
})

it('소재 상세 조회와 읽음은 프로젝트로 구분한다', async () => {
  const base = '/artifacts/cr0001/versions/2'
  const { click, request } = await hub({
    [base + '?project=p']: { ...current, project_id: 'p' }, ['POST ' + base + '/read?project=p']: {}
  })
  await click('상세')
  expect(request).toHaveBeenCalledWith(base + '?project=p')
  expect(request).toHaveBeenCalledWith(base + '/read?project=p', 'POST')
})

it('승인된 유효 소재만 연결하고 보관·낡음·타 브리프·미승인 및 직접 입력을 제외한다', async () => {
  const { click, el, request } = await hub()
  await click('추적 표 연결')
  const code = el.querySelector<HTMLSelectElement>('select[name="0-creative_code"]')!
  expect(Array.from(code.options).map(o => o.value)).toEqual(['', 'cr0001'])
  expect(code.value).toBe('cr0001')
  expect(el.querySelector('[name="0-utm_content"]')).toBeNull()
  expect(el.textContent).toContain('UTM 콘텐츠는 소재 코드가 포함된 이름으로 자동 입력됩니다.')
  expect(el.querySelector('input[name*=creative_code]')).toBeNull()
  for (const [k, v] of Object.entries({ 'token-format': 'img', 'token-date': '261215', landing_url: 'https://example.org',
    utm_source: 'meta', utm_medium: 'paid_social', utm_campaign: 'launch' })) {
    el.querySelector<HTMLInputElement>('input[name="0-' + k + '"]')!.value = v
  }
  await click('실행 시작')
  expect(request).toHaveBeenCalledWith('/runs', 'POST', { project: 'p', playbook: 'tracking.build',
    args: { brief_id: 'b', items: [{ level: 'ad', creative_code: 'cr0001', tokens: { format: 'img', date: '261215' },
      landing_url: 'https://example.org', utm_source: 'meta', utm_medium: 'paid_social', utm_campaign: 'launch' }] } })
})

it('프로젝트의 소재 코드 단계에 연결하고 연결할 단계가 없으면 안내한다', async () => {
  const settings = (levels: Record<string, string[]>) => ({
    '/contracts/naming_rules?project=p': { effective: { ...naming, levels } }
  })
  const app = await hub(settings({ campaign: ['creative_code'], ad: ['format'] }))
  await app.click('추적 표 연결')
  expect(app.el.querySelector<HTMLSelectElement>('[name="0-creative_code"]')?.value).toBe('cr0001')
  const missing = await hub(settings({ ad: ['format'] }))
  await missing.click('추적 표 연결')
  expect(missing.el.textContent).toContain('소재 코드를 쓰는 단계가 없습니다')
  expect(missing.el.querySelector('form')).toBeNull()
})

const batch = '/approvals/batch/set/approve'
const card = {
  id: 'one', status: 'pending', artifact: imported, version: 1, artifact_id: 'cr0002', batch_id: 'set',
  changes: [], checks: { passed: 2, failed: 1, items: [{ field: '/variants/0/body', message: '금지어가 들어 있다 (무료)' }] },
  warnings: [{ field: '/qa', message: '로고 위치를 확인하세요.' }]
}
const approval = {
  tag: 'approval', ref: { id: 'one' }, version: 1, artifact_id: 'cr0002', batch_id: 'set', run_id: 'run',
  type: 'asset', project_id: 'p', since: time, title: '소재', origin: 'user', status: 'pending'
}
async function review(extra = {}) {
  const app = await workspace({ ...fixtures, '/inbox?project=p': { items: [approval] }, '/approvals/one': card, ...extra })
  await app.click('홈')
  return app
}

it('선택 승인에는 같은 묶음에서 고른 ID만 보낸다', async () => {
  const second = asset('cr0006', 1, 'in_review')
  const { el, click, request, button } = await review({
    '/projects/p/assets': { assets: [imported, second] },
    '/inbox?project=p': { items: [approval, { ...approval, ref: { id: 'two' }, artifact_id: second.artifact_id }] },
    '/approvals/two': { ...card, id: 'two', artifact_id: second.artifact_id, artifact: second },
    [second.image_url]: new ArrayBuffer(10),
    ['POST ' + batch]: ({ approval_ids }: { approval_ids: string[] }) => ({
      results: approval_ids.map(id => ({ id, status: 'approved' }))
    })
  })
  expect(button('선택 승인').disabled).toBe(true)
  await act(async () => el.querySelectorAll<HTMLInputElement>('input[type=checkbox]')[1].click())
  await click('선택 승인')
  expect(request).toHaveBeenCalledWith('/approvals/batch/set/approve', 'POST', { approval_ids: ['two'] })
  await click('묶음 전체 승인')
  expect(request).toHaveBeenCalledWith('/approvals/batch/set/approve', 'POST', { approval_ids: ['one', 'two'] })
})

it('수정 요청은 버전의 카드에 코멘트를 보내고 취소와 빈 글은 전송하지 않는다', async () => {
  const { el, click, button, change, request } = await review({ 'POST /approvals/one/request-changes': { status: 'rejected' } })
  expect(el.textContent).toContain('로고 위치를 확인하세요')
  expect(el.textContent).toContain('금지어가 들어 있다')
  const article = el.querySelector('article')!
  const shortcut = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, key: 'r' })
  await act(async () => article.dispatchEvent(shortcut))
  expect(shortcut.defaultPrevented).toBe(true)
  expect(button('수정 요청 보내기').disabled).toBe(true)
  expect(button('묶음 전체 승인').disabled).toBe(true)
  await click('취소')
  await click('수정 요청')
  await change(el.querySelector('textarea')!, '  로고를 옮겨 주세요  ')
  await click('수정 요청 보내기')
  expect(request.mock.calls.filter(([, method]) => method === 'POST')).toEqual([
    ['/approvals/one/request-changes', 'POST', { comment: '로고를 옮겨 주세요' }]
  ])
})

it('늦게 받은 이전 카드와 근거 낡음은 묶음 승인을 잠그고 별도 안내한다', async () => {
  const older = await review({ '/projects/p/assets': { assets: [imported, asset('cr0002', 2)] } })
  expect(older.el.textContent).toContain('최신 버전이 아닌 카드')
  expect(older.button('묶음 전체 승인').disabled).toBe(true)
  const stale = await review({ '/approvals/one': { ...card, artifact: { ...imported, stale: true } } })
  expect(stale.el.textContent).toContain('근거 낡음')
  expect(stale.el.textContent).not.toContain('근거 변경')
  expect(stale.button('묶음 전체 승인').disabled).toBe(true)
})

it('승인 시 근거 변경을 받은 항목의 바뀐 값을 읽고 명시적으로 그대로 승인한다', async () => {
  const { el, click, button, request, db } = await review({
    ['POST ' + batch]: () => {
      db['/approvals/one'] = { ...card, status: 'drifted', changes: [{ key: 'b#', pointer: '', artifact_id: 'b',
        before_version: 1, after_version: 2, before: '이전 문장', after: '현재 문장' }] }
      return { results: [{ id: 'one', status: 'drifted', changed: ['b#'] }] }
    },
    'POST /approvals/one/approve-drifted': { status: 'approved' }, 'POST /runs/run/retry-step': {}
  })
  await click('묶음 전체 승인')
  expect(button('묶음 전체 승인').disabled).toBe(true)
  expect(el.textContent).toMatch(/근거 변경.*이전 문장.*현재 문장/)
  expect(el.textContent).not.toContain('drifted')
  await click('그대로 승인')
  expect(request).toHaveBeenCalledWith('/approvals/one/approve-drifted', 'POST')
  await click('다시 만들기')
  expect(request).toHaveBeenCalledWith('/runs/run/retry-step', 'POST')
})

it('충돌은 원인과 새 카드 확인 안내를 구별해 표시한다', async () => {
  const { click, el, db } = await review({ ['POST ' + batch]: () => {
    db['/inbox?project=p'] = { items: [] }
    throw Object.assign(Error('이미 처리한 요청입니다.'), { status: 409 })
  } })
  await click('묶음 전체 승인')
  expect(el.textContent).toContain('다른 변경과 충돌')
  expect(el.textContent).toContain('이미 처리한 요청입니다.')
})

it('허브의 승인 대기에서 일괄 승인하며 보관 소재는 표시해도 연결하지 않는다', async () => {
  const { el, click, request } = await hub({
    '/inbox?project=p': { items: [approval] }, '/approvals/one': card,
    ['POST ' + batch]: { results: [{ id: 'one', status: 'approved' }] }
  })
  await act(async () => el.querySelector<HTMLInputElement>('input[type=checkbox]')!.click())
  const archived = [...el.querySelectorAll('.hv-gallery section')].find(s => s.textContent?.includes('cr0003'))!
  expect(archived.textContent).toContain('보관')
  expect(archived.textContent).not.toContain('추적 표 연결')
  await click('승인 대기 1개')
  await click('묶음 전체 승인')
  expect(request).toHaveBeenCalledWith(batch, 'POST', { approval_ids: ['one'] })
})

it('소재 상세에서 같은 코드의 두 표 행만 열고 연결 키를 한 열로 표시한다', async () => {
  const tables = ['naming_table', 'utm_table'].map(type => ({
    ...fixtures['/projects/p/artifacts'].artifacts[0], type, artifact_id: type
  }))
  const row = { creative_code: 'cr0001', tokens: { creative_code: 'cr0001', format: 'img' }, level: 'ad' }
  const { click, el } = await hub({
    '/projects/p/artifacts': { artifacts: [...fixtures['/projects/p/artifacts'].artifacts, ...tables] },
    '/artifacts/cr0001/versions/2?project=p': { ...current, project_id: 'p', read_at: time },
    '/artifacts/naming_table/versions/1': { ...tables[0], version: 1, status: 'approved', read_at: time, data: {
      rows: [{ ...row, name: 'cr0001_img' }, { creative_code: 'cr0002', name: 'cr0002_img', tokens: {} }]
    } },
    '/artifacts/utm_table/versions/1': { ...tables[1], data: {
      rows: [{ ...row, final_url: 'https://example.org/?utm_content=cr0001_img' }]
    } }
  })
  await click('상세')
  expect(el.textContent).toContain('UTM 표 v1 · 1행 · https://example.org/?utm_content=cr0001_img')
  expect(el.textContent).not.toContain('cr0002_img')
  await click('네이밍 표 v1 · 1행 · cr0001_img')
  expect([...el.querySelectorAll('thead th')].map(th => th.textContent)).toEqual(['단계', '이름', '형식', '소재 코드'])
})

it('서버의 이미지 오류를 글자로 표시하고 같은 버전을 다시 읽는다', async () => {
  const { el, click, db, request } = await hub({
    '/projects/p/assets': { assets: [current] }, [current.image_url]: Error('이미지 해시가 달라졌습니다.')
  })
  expect(el.textContent).toContain('이미지 해시가 달라졌습니다.')
  db[current.image_url] = new ArrayBuffer(10)
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = () => 'blob:retry'
    static revokeObjectURL = vi.fn()
  })
  await click('다시 시도', el.querySelector('.hv-gallery')!)
  expect(request.mock.calls.filter(([path]) => path === current.image_url)).toHaveLength(2)
  expect(el.querySelector('img')?.getAttribute('src')).toBe('blob:retry')
  await click('홈')
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:retry')
})
