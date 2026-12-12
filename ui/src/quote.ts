// 부록 L의 인용구 검색만 수행한다. 수치 문장의 판정과 등급은 서버가 정한다.
function display(text: string, steps: string[]) {
  const page = steps.includes('nfc') ? text.normalize('NFC') : text
  return page.replace(/[\p{White_Space}\u001c-\u001f]+/gu, ' ').replace(/^ | $/g, '')
}

function fold(letter: string) {
  // 한 글자가 여러 글자로 풀리는 대소문자 변환은 사용하지 않는다.
  const lower = letter.toUpperCase().toLowerCase()
  return letter === 'ı' || letter === 'ẞ' || [...lower].length !== 1 ? letter : lower
}

function searchable(page: string, steps: string[]) {
  let value = page
    .replace(/[‐‑‒–—―−﹣－]/g, '-')
    .replace(/[∼〜～]/g, '~')
    .replace(/[０-９]/g, (digit) => String(digit.charCodeAt(0) - 0xff10))
  if (steps.includes('unify_quotes'))
    value = value.replace(/[“”„‟«»「」『』〝〞＂]/g, '"').replace(/[‘’‚‛‹›＇\u0060´]/g, "'")
  if (steps.includes('ignore_case')) value = value.replace(/\p{Cased}/gu, fold)

  // 천 단위 쉼표를 제거한 이후의 위치를 기록해서 원문 범위로 되돌린다.
  const removed: number[] = []
  value = value.replace(/(?<![\p{Nd}.,])\p{Nd}{1,3}(?:,\p{Nd}{3})+(?![\p{Nd},])/gu, (number, offset) =>
    number.replace(/,/g, (_, at) => {
      removed.push(offset + at - removed.length)
      return ''
    })
  )
  return { value, removed }
}

function numberCuts(value: string) {
  const cuts = new Uint8Array(value.length + 1)
  for (const word of value.matchAll(/[^ ]+/g)) {
    if (!/\p{N}/u.test(word[0])) continue
    const end = word.index + word[0].replace(/[.,;:!?…]+$/, '').length
    cuts.fill(1, word.index + 1, end)
  }
  return cuts
}

export function excerpt(text: string, quote: string, steps: string[]) {
  const page = display(text, steps)
  const { value, removed } = searchable(page, steps)
  const key = searchable(display(quote, steps), steps).value
  if (!key) return
  const cuts = numberCuts(value)
  for (let i = value.indexOf(key); i >= 0; i = value.indexOf(key, i + 1)) {
    const end = i + key.length
    if (cuts[i] || cuts[end]) continue
    const left = i + removed.filter((offset) => offset <= i).length
    const right = end + removed.filter((offset) => offset < end).length
    return { before: page.slice(0, left), match: page.slice(left, right), after: page.slice(right) }
  }
}
