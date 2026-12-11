import { readFileSync, writeFileSync } from 'node:fs'
const source = JSON.parse(readFileSync(new URL('../plugin/haven_marketing/enums.json', import.meta.url)))
const fields = Object.entries(source.enums).map(
  ([name, values]) => '  ' + name + ': ' + values.map(JSON.stringify).join(' | ')
)
writeFileSync(
  new URL('src/enums.d.ts', import.meta.url),
  'export interface Enums {\n' + fields.join('\n') + '\n}\n'
)
