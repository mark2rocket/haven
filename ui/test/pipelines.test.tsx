import { act } from 'react'
import { expect, it } from 'vitest'
import vocab from '../../plugin/haven_marketing/contracts/defaults/channel_vocab.json'
import real from './pipeline-screen.json'
import { card, workspace } from './workspace'

// 실제 Hermes e2e(scripts/e2e-ui.sh --pipeline)에서 받은 파이프라인 응답만 쓴다.
const agents = [['cmo', 'CMO 에이전트'], ['researcher', '리서치 에이전트'], ['performance', '퍼포먼스 에이전트'],
  ['content', '콘텐츠 에이전트']].map(([id, name]) => ({ id, name, profile: 'haven-' + id, installed: true, access: [], builtin: true }))
async function screen(extra: Record<string, unknown> = {}, list: object = real.list, team_mode = 'team') {
  const app = await workspace({ '/pipelines?project=p': list, '/agents': { agents }, '/settings': { team_mode }, ...extra })
  await app.click('파이프라인')
  return app
}
const panel = (el: Element) => el.querySelector('[aria-label="파이프라인 상세"]')!
const internal = /brief\.create|research\.run|mix\.plan|lift\.|tracking\.build|copy\.write|content\.plan|art_|run_|haven-/

it('여섯 카드에 묶인 일·담당·최근 날짜를 보이고 없는 기능은 없다고 보인다', async () => {
  const { el } = await screen()
  const cards = [...el.querySelectorAll('.hv-pipelines > *')]
  expect(cards.map((c) => c.querySelector('strong')!.textContent)).toEqual(['기획', '리서치', '미디어믹스', '컨텐츠 제작', '분석', '대시보드'])
  expect(cards[2].textContent).toBe('미디어믹스미디어 플랜 만들기 · 홀드아웃 설계 · 네이밍·UTM 표 만들기퍼포먼스 에이전트 · 최근 결과 없음')
  expect(cards[4].textContent).toContain('증분 분석만 있음 · 성과 분석은 아직 없음')
  expect(cards[1].textContent).toMatch(/리서치 에이전트 · 최근 \d+\. \d+\./)
  expect(cards[5].tagName).toBe('DIV')
  expect(cards[5].getAttribute('aria-disabled')).toBe('true')
  expect(cards[5].textContent).toBe('대시보드아직 없음누를 수 없음')
  expect(el.textContent).not.toMatch(internal)
})

it('1인 모드에서는 모든 파이프라인의 담당을 CMO 에이전트로 보인다', async () => {
  const { el } = await screen({}, real.list, 'solo')
  for (const c of [...el.querySelectorAll('.hv-pipelines button')]) expect(c.textContent).toContain('CMO 에이전트 · 최근')
})

it('상세는 고정 순서·Haven 고정 지시 표시·작업 시작 안내·내 지침과 적용된 판을 실제 자료로 보인다', async () => {
  const { el } = await screen()
  await act(async () => card(el, '리서치').click())
  const detail = panel(el)
  expect([...detail.querySelectorAll('.hv-steps li')].map((li) => li.textContent)).toEqual([
    '브리프 확인', '조사 질문 확정Haven 고정 지시', '출처 읽기', '사실·추론 정리Haven 고정 지시', '인용구 대조', '저장'])
  expect([...detail.querySelectorAll('summary')].map((s) => s.textContent)).toEqual(['오디언스 조사', '경쟁사 조사'])
  expect(detail.textContent).toContain('국내 브랜드 위주로 조사해 주세요.1판')
  expect(detail.textContent).toContain('바뀌지 않는 것: 순서, 검사, 승인')
  expect(detail.textContent).toMatch(/v1 · \d+\. \d+\. · 검사 통과 · 내 지침 1판 적용/)
  expect(detail.textContent).not.toMatch(internal)
  await act(async () => card(el, '기획').click())
  expect(panel(el).textContent).toMatch(/v1 · \d+\. \d+\. · 승인 · 내 지침 없이 실행/)
  await act(async () => card(el, '미디어믹스').click())
  const media = panel(el)
  expect([...media.querySelectorAll('strong')].filter((s) => s.nextElementSibling?.textContent === '이 작업에는 내 지침이 쓰이지 않습니다.')
    .map((s) => s.textContent)).toEqual(['홀드아웃 설계', '네이밍·UTM 표 만들기'])
  expect(media.textContent).toContain('쓰이는 작업: 미디어 플랜 만들기')
  expect(media.textContent).toContain('홀드아웃 설계: 숫자를 직접 넣어야 해서 화면에서 시작합니다.')
})

it('내 지침은 바뀌는 내용을 확인한 뒤 저장하고 다시 읽은 값을 보인다', async () => {
  const { el, click, change, request } = await screen({
    '/pipelines?project=p': { pipelines: real.list.pipelines.map((p) => (p.id === 'research' ? real.before : p)) },
    'PUT /pipelines/research/instructions': real.saved,
    '/pipelines/research': real.after
  })
  await act(async () => card(el, '리서치').click())
  expect(panel(el).textContent).toContain('아직 내 지침이 없습니다.')
  await click('고치기', panel(el))
  await change(panel(el).querySelector('textarea')!, real.saved.text)
  await click('바뀌는 내용 확인', panel(el))
  expect(request).not.toHaveBeenCalledWith('/pipelines/research/instructions', 'PUT', expect.anything())
  const review = panel(el).querySelector('[aria-label="저장 전 확인"]')!
  expect(review.querySelector('del')!.textContent).toBe('(없음)')
  expect(review.querySelector('ins')!.textContent).toBe(real.saved.text)
  expect(review.textContent).toContain('다음에 시작하는 일부터 적용됩니다.')
  expect(document.activeElement?.textContent).toBe('이렇게 바꿀까요?')
  await click('저장', panel(el))
  expect(request).toHaveBeenCalledWith('/pipelines/research/instructions', 'PUT', { text: real.saved.text })
  expect(request).toHaveBeenCalledWith('/pipelines/research')
  const status = panel(el).querySelector('[role=status]')!
  expect(status.textContent).toBe('1판으로 저장했습니다. 다시 읽은 내용:' + real.after.current!.text)
})

it('저장이 거부되면 다시 읽어 바뀌지 않았다고 사실대로 알린다', async () => {
  const { el, click, change } = await screen({
    '/pipelines?project=p': { pipelines: real.list.pipelines.map((p) => (p.id === 'research' ? real.before : p)) },
    'PUT /pipelines/research/instructions': Error('이 파이프라인의 내 지침은 읽기 전용이다'),
    '/pipelines/research': real.before
  })
  await act(async () => card(el, '리서치').click())
  await click('고치기', panel(el))
  await change(panel(el).querySelector('textarea')!, '바꿔 보려는 지침')
  await click('바뀌는 내용 확인', panel(el))
  await click('저장', panel(el))
  expect(panel(el).querySelector('[role=alert]')!.textContent).toBe(
    '저장하지 못했습니다. 이 파이프라인의 내 지침은 읽기 전용이다 내 지침은 바뀌지 않았습니다.')
  expect(panel(el).textContent).toContain('아직 내 지침이 없습니다.')
})

it('지침 파일이 손상된 파이프라인만 읽지 못했다고 보이고 고칠 수 없다', async () => {
  const { el, button } = await screen({}, real.broken)
  await act(async () => card(el, '미디어믹스').click())
  expect(panel(el).querySelector('[role=alert]')!.textContent).toBe(
    '내 지침을 읽지 못했습니다. 고칠 수 없음이 파이프라인에서 판단 단계가 있는 작업은 시작되지 않습니다.')
  expect([...panel(el).querySelectorAll('button')].some((b) => b.textContent === '고치기')).toBe(false)
  await act(async () => card(el, '리서치').click())
  expect(button('고치기', panel(el))).toBeTruthy()
})

it('홀드아웃 설계는 위임 대신 그 화면으로 안내한다', async () => {
  const { el, click } = await screen({ '/contracts/channel_vocab?project=p': { effective: vocab } })
  await act(async () => card(el, '미디어믹스').click())
  await click('홀드아웃 설계 화면 열기', panel(el))
  expect(el.querySelector('h1')!.textContent).toBe('가을')
  expect(el.textContent).toContain('홀드아웃 설계')
})
