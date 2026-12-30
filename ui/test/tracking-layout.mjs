import assert from 'node:assert/strict'

export async function checkTrackingTable(page) {
  const box = page.locator('.hv-panel [aria-label="추적 표 스크롤"]')
  await box.waitFor()
  for (let i = 0; i < 12 && !await box.evaluate(el => el === document.activeElement); i++) {
    await page.keyboard.press('Tab')
  }
  assert.ok(await box.evaluate(el => el === document.activeElement), '탭 키로 표에 닿아야 합니다.')
  const size = await box.evaluate(el => {
    const name = el.querySelector('tbody td:nth-child(2)')
    const range = document.createRange()
    range.selectNodeContents(name)
    const lines = new Set([...range.getClientRects()].map(r => r.top)).size
    const panel = el.closest('.hv-panel').getBoundingClientRect()
    const rect = el.getBoundingClientRect()
    el.scrollLeft = el.scrollWidth
    const last = el.querySelector('tbody td:last-child').getBoundingClientRect()
    const reached = last.right <= Math.min(rect.left + el.clientWidth, panel.right, innerWidth) + 1 &&
      last.left >= Math.max(rect.left, panel.left) - 1
    el.scrollLeft = 0
    return { width: panel.width, viewport: el.clientWidth, table: el.scrollWidth, lines, reached }
  })
  console.log('옆 칸 추적 표', size)
  assert.ok(size.width <= 400 && size.viewport > 0 && size.reached, '마지막 열이 옆 칸에 들어와야 합니다.')
  assert.equal(size.lines, 1, '이름은 한 줄로 읽혀야 합니다.')
}
