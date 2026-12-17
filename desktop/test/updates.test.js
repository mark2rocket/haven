'use strict'

const assert = require('node:assert/strict')
const { test } = require('node:test')
const { latest } = require('../src/updates')

const page = 'https://github.com/mark2rocket/haven/releases/'
const release = { tag_name: 'v1.10.0', draft: false, prerelease: false, html_url: page + 'tag/v1.10.0' }
const fixed = (fields) => async () => Response.json({ ...release, ...fields })

test('고정 주소에 버전만 보내며 리디렉션은 따르지 않는다', async () => {
  let calls = 0
  const result = await latest('1.9.9', async (url, options) => {
    calls++
    assert.equal(url, 'https://api.github.com/repos/mark2rocket/haven/releases/latest')
    const { signal, ...request } = options
    assert.deepEqual(request, {
      headers: { 'User-Agent': 'Haven/1.9.9' }, redirect: 'error', credentials: 'omit',
    })
    assert.ok(signal instanceof AbortSignal)
    return fixed({ name: '<b>제목</b>', body: '<script>' })()
  })
  assert.equal(calls, 1)
  assert.deepEqual(result, { version: '1.10.0', url: release.html_url })
})

test('일부 본문만 도착해도 요청 시작 5초 뒤 읽기를 중단한다', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { promise: reading, resolve } = Promise.withResolvers()
  let cancelled = false
  const pending = latest('0.1.0', async () => {
    t.mock.timers.tick(1000)
    return new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(Buffer.from('{'))
      },
      // GC 뒤 fetch가 중단 신호를 본문에 전달하지 않는 상황을 재현한다.
      cancel() { cancelled = true },
      pull() { resolve() },
    }))
  })
  await reading
  t.mock.timers.tick(3999)
  assert.equal(cancelled, false)
  t.mock.timers.tick(1)
  assert.equal(cancelled, true)
  await assert.rejects(pending, { name: 'AbortError' })
})

test('단독 0은 허용하고 세 자리 중 하나라도 선행 0이 있으면 무시한다', async () => {
  for (const tag_name of ['v01.2.3', 'v1.02.3', 'v1.2.03', 'v1.00.0', 'v00.1.1']) {
    assert.equal(await latest('0.1.0', fixed({ tag_name })), null, tag_name)
  }
  assert.equal((await latest('0.1.0', fixed({ tag_name: 'v0.10.0' }))).version, '0.10.0')
})

test('정식 버전 세 자리를 앞에서부터 숫자로 비교한다', async () => {
  for (const tag_name of ['v1.9.9', 'v1.9.8', 'v0.20.0', '1.10.0', 'v2', 'v2.0', 'v2.0.0-beta',
    'v2.0.0.0', 'v2.0.0\n', 'v2.a.1', 'v2.0.0<img>']) {
    assert.equal(await latest('1.9.9', fixed({ tag_name })), null, tag_name)
  }
  for (const tag_name of ['v2.0.0', 'v1.10.0', 'v1.9.10']) {
    assert.equal((await latest('1.9.9', fixed({ tag_name }))).version, tag_name.slice(1))
  }
  for (const fields of [{ draft: true }, { prerelease: true }]) {
    assert.equal(await latest('1.0.0', fixed(fields)), null)
  }
})

test('외부·경로 이탈·자산 주소 대신 고정 페이지를 쓴다', async () => {
  for (const html_url of [undefined, {}, 'javascript:alert(1)', 'https://github.com.example.org/',
    page + '../settings', page + 'tag/%2e%2e/%2e%2e/settings', page + 'download/v1/a.dmg',
    page.replace('https:', 'http:') + 'tag/v1.10.0']) {
    const result = await latest('1.0.0', fixed({ html_url, assets: [{ browser_download_url: 'https://example.org' }] }))
    assert.equal(result.url, page + 'latest')
  }
})

test('오프라인·오류 응답·깨진 데이터는 실패로 구별한다', async () => {
  for (const request of [
    async () => { throw Error('offline') },
    ...[403, 404, 429, 503].map(status => async () => Response.json(release, { status })),
    async () => new Response('{'), async () => Response.json({}), fixed({ tag_name: 2 }), fixed({ draft: 'no' }),
  ]) await assert.rejects(latest('1.0.0', request))
})

test('길이 헤더 없이 여러 조각으로 와도 256 KiB까지 읽고 초과하면 중단한다', async () => {
  const data = Buffer.from(JSON.stringify(release))
  const padded = Buffer.alloc(256 * 1024 - data.length, 32)
  assert.ok(await latest('1.0.0', async () => new Response(Buffer.concat([data, padded]))))
  let cancelled = false
  const stream = new ReadableStream({
    start(controller) {
      for (const chunk of [data, padded, Buffer.from(' ')]) controller.enqueue(chunk)
    },
    cancel() { cancelled = true },
  })
  await assert.rejects(latest('1.0.0', async () => new Response(stream)), /크기 초과/)
  assert.equal(cancelled, true)
})
