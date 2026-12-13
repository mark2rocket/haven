import { act } from 'react'
import { readFileSync } from 'node:fs'
import { expect, it, vi } from 'vitest'
import { workspace } from './workspace'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'

const path = '/projects/p/imports'
const preview = {
  columns: ['Results', 'Purchases'], mapping: {}, constants: { channel: 'meta' },
  missing: ['conversions'], unmapped: ['Results', 'Purchases'], rounded_cells: [],
  warnings: [], rows: 10, preview: [], evidence_id: null
}

async function open(post: ReturnType<typeof vi.fn>) {
  const w = await workspace({
    '/projects': { projects: [{ id: 'p', name: '가을', currency: 'KRW', settings: {} }] },
    '/contracts/channel_vocab?project=p': { effective: vocab },
    [path]: {
      imports: [], columns: { performance: [{ name: 'conversions', required: true }, { name: 'campaign' }] },
      presets: [{ id: 'meta', title: 'Meta', verified: false }], limits: { bytes: 5242880, rows: 50000 }
    },
    ['POST ' + path]: post
  })
  await w.click('산출물')
  await w.click('CSV 가져오기')
  const file = w.el.querySelector('input[type=file]')!
  const data = readFileSync('../samples/imports/meta.csv')
  Object.defineProperty(file, 'files', { value: [new File([data], 'meta.csv')] })
  await act(async () => { file.dispatchEvent(new Event('change', { bubbles: true })) })
  expect(w.button('미리보기').disabled).toBe(true)
  await act(async () => w.el.querySelector<HTMLInputElement>('fieldset input[type=checkbox]')!.click())
  const submit = async (name = '미리보기') => {
    const count = post.mock.calls.length
    await act(async () => {
      w.button(name).click()
      await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(count + 1))
    })
    expect(post.mock.calls[count][0].content_base64).toBe(data.toString('base64'))
  }
  return { ...w, submit }
}

it('선택한 프리셋의 확인 상태는 선택 상자 밖에서도 읽힌다', async () => {
  const { el, change } = await open(vi.fn())
  await change(el.querySelector('fieldset select:has(option[value=meta])')!, 'meta')
  expect(el.querySelector('fieldset [role=status]')?.textContent).toContain('확인되지 않은 프리셋')
})

it('통화 확인 후 후보가 겹친 열을 고르고 다시 검증해야 저장한다. 파일 글은 실행하지 않는다', async () => {
  const ready = {
    ...preview, missing: [], mapping: { conversions: 'Results' },
    rounded_cells: [{ line: 2, column: 'spend', from: '4.125', to: 4.13 }],
    preview: [{ campaign: '<img onerror=boom>', conversions: 8 }]
  }
  const post = vi.fn().mockResolvedValueOnce(preview).mockResolvedValueOnce(ready)
    .mockResolvedValueOnce({ ...ready, evidence_id: 'e' })
  const { el, button, change, submit } = await open(post)
  expect(el.textContent).toContain('확인되지 않은 프리셋')
  await submit()
  expect(el.textContent).toContain('원본 열을 골라')
  expect(el.querySelector('[role=alert]')).toBeNull()
  await change(el.querySelector('fieldset:nth-of-type(2) select')!, 'Results')
  expect(button('매핑 확인 후 저장').disabled).toBe(true)
  await submit()
  expect(el.textContent).toContain('2줄 · 지출 · 4.125 → 4.13')
  expect(el.textContent).toContain('<img onerror=boom>')
  expect(el.querySelector('img')).toBeNull()
  await submit('매핑 확인 후 저장')
  expect(post.mock.calls.map(([b]) => [b.dry_run, b.currency])).toEqual([[true, 'KRW'], [true, 'KRW'], [false, 'KRW']])
  expect(post.mock.calls[2][0].mapping).toEqual({ conversions: 'Results' })
  expect(el.textContent).toContain('10줄을 저장')
})

it('서버의 거절 사유와 CSV 위치를 함께 표시한다', async () => {
  const post = vi.fn().mockRejectedValue(Object.assign(Error('통화가 다릅니다.'), {
    status: 422, violations: [{
      line: 1, column: 'spend', field: '/1/spend', kind: 'currency_mismatch',
      value: 'Cost USD', message: '환산하지 않습니다.'
    }]
  }))
  const { submit, el, button } = await open(post)
  await submit()
  expect(el.textContent).toContain('통화가 다릅니다.')
  expect(el.textContent).toContain('1줄 · 지출 · 환산하지 않습니다. · Cost USD')
  expect(button('매핑 확인 후 저장').disabled).toBe(true)
})

it('통화가 바뀌면 이전 매핑으로 저장할 수 없고 새 통화를 다시 확인한다', async () => {
  const post = vi.fn().mockResolvedValueOnce({ ...preview, missing: [] })
    .mockRejectedValueOnce(Object.assign(Error('통화를 환산하지 않습니다.'), {
      status: 422, violations: [{ field: '/currency', kind: 'currency_mismatch', message: '통화가 다릅니다.' }]
    }))
  const { el, submit, change, button } = await open(post)
  await submit()
  expect(button('매핑 확인 후 저장').disabled).toBe(false)
  await change(el.querySelector('input[maxlength="3"]')!, 'usd')
  expect(button('매핑 확인 후 저장').disabled).toBe(true)
  expect(button('미리보기').disabled).toBe(true)
  await act(async () => el.querySelector<HTMLInputElement>('fieldset input[type=checkbox]')!.click())
  await submit()
  expect(post.mock.calls[1][0].currency).toBe('USD')
  expect(el.textContent).toContain('통화를 환산하지 않습니다.')
  expect(el.textContent).not.toContain('/currency')
})

it('채널 어휘 오류가 나면 원본 값을 계약의 채널에 연결해 다시 미리 본다', async () => {
  const post = vi.fn().mockRejectedValueOnce(Object.assign(Error('채널을 확인하세요.'), {
    status: 422, violations: [{ field: '/2/channel', column: 'channel', line: 2,
      kind: 'vocab', message: 'channel_vocab', value: '검색광고' }]
  })).mockResolvedValueOnce({ ...preview, missing: [] })
  const { el, submit, change } = await open(post)
  await submit()
  expect(el.textContent).not.toContain('channel_vocab')
  const alias = [...el.querySelectorAll('label')].find(label => label.textContent?.includes('검색광고 연결'))!
  await change(alias.querySelector('select')!, 'google')
  await submit()
  expect(post.mock.calls[1][0].channel_map).toEqual({ 검색광고: 'google' })
})
