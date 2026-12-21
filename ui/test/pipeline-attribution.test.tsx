import { act } from 'react'
import { expect, it } from 'vitest'
import real from './custom-pipelines.json'
import { workspace } from './workspace'

// 실행을 시작한 파이프라인의 기록(플러그인의 실제 응답): 이름, 보관됨, 기록 없음(옛 실행), 읽지 못함.
const LIST = '/pipelines?project=p&include_archived=true'
const agents = [['cmo', 'CMO 에이전트'], ['researcher', '리서치 에이전트'], ['performance', '퍼포먼스 에이전트'],
  ['content', '콘텐츠 에이전트']].map(([id, name]) => ({ id, name, profile: 'haven-' + id, installed: true, access: [], builtin: true }))
const internal = /custom-[0-9a-f]|brief\.create|r-launch|r-legacy|r-broken/
const panel = (el: Element) => el.querySelector('[aria-label="파이프라인 상세"]')!

it('작업 보드 카드·카드 상세·최근 결과가 기록된 파이프라인 이름·보관·기록 없음·읽지 못함을 구분한다', async () => {
  const { el, click } = await workspace({ '/projects/p/board': real.board, '/playbooks': real.catalog, '/agents': { agents },
    '/runs/r-launch': real.run, [LIST]: real.list, '/settings': { team_mode: 'team' } })
  await click('작업 보드')
  const lines = [...el.querySelectorAll('.hv-board button')].map((b) => [...b.querySelectorAll('.hv-meta')].at(-1)!.textContent)
  expect(lines).toEqual(['파이프라인을 읽지 못함', '파이프라인 기록 없음', '파이프라인: 봄 출시 (보관됨)'])
  const launch = [...el.querySelectorAll('.hv-board button')].find((b) => b.textContent!.includes('봄 출시'))!
  await act(async () => (launch as HTMLButtonElement).click())
  expect(el.querySelector('[aria-label="카드 상세"]')!.textContent).toContain('파이프라인: 봄 출시 (보관됨)')
  expect(el.textContent).not.toMatch(internal)
  await click('파이프라인')
  await act(async () => el.querySelector<HTMLButtonElement>('[aria-label="보관한 파이프라인"] button')!.click())
  expect(panel(el).textContent).toMatch(/v1 · \d+\. \d+\. · [^·]+ · 내 지침 1판 적용 · 파이프라인: 봄 출시 \(보관됨\)/)
})
