// @vitest-environment node
import { readFileSync } from 'node:fs'
import { describe, it, expect } from 'vitest'

const css = readFileSync(new URL('../src/haven.css', import.meta.url), 'utf8')
const setup = readFileSync(new URL('../../desktop/src/setup.html', import.meta.url), 'utf8')
const guide = readFileSync(new URL('../../docs/design.md', import.meta.url), 'utf8')
const rows = [...guide.matchAll(/\| `--([\w-]+)` \| `(#[A-F0-9]+)` \| `(#[A-F0-9]+)`/g)]
function luminance(hex: string) {
  const [r, g, b] = hex
    .slice(1)
    .match(/../g)!
    .map((pair) => {
      const n = parseInt(pair, 16) / 255
      return n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4
    })
  return r * 0.2126 + g * 0.7152 + b * 0.0722
}
for (const [index, selector] of ['.hv-app {', ".hv-app[data-theme='dark'] {"].entries()) {
  describe(selector, () => {
    const tokens = Object.fromEntries(
      [
        ...css
          .split(selector)[1]
          .split('}')[0]
          .matchAll(/--hv-([\w-]+):\s*(#[\w]+);/g)
      ].map((m) => [m[1], m[2]])
    )
    it('설계의 색 토큰을 모두 사용한다', () => {
      const palette = setup.split(':root {')[index + 1].split('}')[0]
      const setupTokens = [...palette.matchAll(/--hv-([\w-]+):\s*(#[\w]+);/g)].map(m => [m[1], m[2]])
      expect(Object.fromEntries(setupTokens)).toEqual(tokens)
      expect(rows).toHaveLength(12)
      expect(tokens).toEqual(Object.fromEntries(rows.map((r) => [r[1], r[index + 2].toLowerCase()])))
    })
    for (const bg of ['bg', 'side', 'raise'])
      for (const fg of ['ink', 'body', 'muted', 'accent', 'attention', 'ok', 'danger', 'info']) {
        it(fg + ' / ' + bg + ' 대비 4.5 이상', () => {
          const [lo, hi] = [tokens[bg], tokens[fg]].map(luminance).sort((a, b) => a - b)
          expect((hi + 0.05) / (lo + 0.05)).toBeGreaterThanOrEqual(4.5)
        })
      }
  })
}
