import { act } from 'react'
import { expect, it } from 'vitest'
import real from './custom-pipelines.json'
import { card, workspace } from './workspace'

const copy = '복사해서 내 것 만들기'
const rename = '이름·작업 고치기'
const archive = '보관하기'

async function open(name: string) {
  const app = await workspace({
    '/pipelines?project=p&include_archived=true': {
      ...real.list, pipelines: [...real.list.pipelines, real.flow.created]
    },
    '/agents': real.agents, '/settings': real.settings, '/playbooks': real.catalog
  })
  await app.click('파이프라인')
  await act(async () => card(app.el, name).click())
  const panel = app.el.querySelector('[aria-label="파이프라인 상세"]')!
  const primary = () => [...panel.querySelectorAll('button.hv-primary:enabled')].map(b => b.textContent)
  const press = (label: string) => app.click(label, panel)
  function blocked(label: string) {
    const button = app.button(label, panel)
    expect(button.disabled).toBe(true)
    const reason = document.getElementById(button.getAttribute('aria-describedby')!)
    expect(reason?.textContent).toContain('먼저')
  }
  return { panel, primary, press, blocked, change: app.change, button: app.button }
}

it.each([
  ['기획', copy], ['가을 기획', archive], ['가을 기획', rename], ['가을 기획', copy]
])('%s에서 지침 작성·저장 확인 중 ‘%s’ 단추를 눌러도 초안이 유지된다', async (name, other) => {
  const { panel, primary, press, change, blocked, button } = await open(name)
  await press('고치기')
  const text = '가을 캠페인 예산을 먼저 확인해 주세요.'
  await change(panel.querySelector('textarea')!, text)
  await press(other)
  if (panel.querySelector('input')) await change(panel.querySelector('input')!, '겨울 기획')
  expect.soft(primary()).toEqual(['바뀌는 내용 확인'])
  blocked(other)
  await press('바뀌는 내용 확인')
  await press(other)
  expect(primary()).toEqual(['저장'])
  blocked(other)
  await press('다시 고치기')
  expect(panel.querySelector('textarea')?.value).toBe(text)
  await press('취소')
  expect(button(other, panel).disabled).toBe(false)
  expect(primary()).toEqual(['CMO 에이전트에게 위임하기'])
})

it.each([
  ['기획', copy], ['가을 기획', copy], ['가을 기획', rename], ['가을 기획', archive]
])('%s에서 ‘%s’ 단추로 먼저 시작해도 다른 편집과 겹치지 않는다', async (name, action) => {
  const { panel, primary, press, change, blocked, button } = await open(name)
  await press(action)
  if (action !== archive) await change(panel.querySelector('input')!, '겨울 기획')
  blocked('고치기')
  if (name === '가을 기획') {
    if (action === archive) {
      blocked(rename)
      blocked(copy)
    } else blocked(archive)
  }
  if (action !== archive) await press(action === copy ? '만들기 전 확인' : '바뀌는 내용 확인')
  await press('고치기')
  expect(primary()).toEqual([action === copy ? '만들기' : action === archive ? '보관하기 확인' : '저장'])
  if (action !== archive) {
    await press('다시 고치기')
    expect(panel.querySelector('input')?.value).toBe('겨울 기획')
  }
  await press('취소')
  expect(button('고치기', panel).disabled).toBe(false)
})
