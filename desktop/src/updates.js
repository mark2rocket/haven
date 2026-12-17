'use strict'

const repo = 'mark2rocket/haven'
const releases = `https://github.com/${repo}/releases/`
const limit = 256 * 1024

function versionFromTag(tag) {
  if (typeof tag !== 'string' || !tag.startsWith('v')) return null
  const version = tag.slice(1)
  const parts = version.split('.')
  if (parts.length !== 3 || !parts.every(part => /^(0|[1-9]\d{0,14})$/.test(part))) return null
  return version
}

function newer(version, current) {
  const installed = current.split('.').map(Number)
  for (const [index, part] of version.split('.').entries()) {
    const difference = Number(part) - installed[index]
    if (difference !== 0) return difference > 0
  }
  return false
}

function releasePage(url) {
  if (typeof url === 'string' && url.startsWith(releases) && URL.canParse(url)) {
    const page = new URL(url)
    if (page.href.startsWith(releases + 'tag/') && !page.search && !page.hash) return page.href
  }
  return releases + 'latest'
}

async function readRelease(current, request, signal) {
  const response = await request(`https://api.github.com/repos/${repo}/releases/latest`, {
    headers: { 'User-Agent': `Haven/${current}` },
    credentials: 'omit',
    redirect: 'error',
    signal,
  })
  if (!response.ok) {
    await response.body?.cancel()
    throw Error('릴리스 조회 실패')
  }
  const chunks = []
  let size = 0
  // Node 22에서 GC 뒤에는 fetch의 중단 신호만으로 본문 읽기가 끝나지 않을 수 있다.
  const reader = response.body.getReader()
  const cancel = () => reader.cancel().catch(() => {})
  signal.addEventListener('abort', cancel, { once: true })
  for (;;) {
    const { done, value } = await reader.read()
    signal.throwIfAborted()
    if (done) break
    size += value.length
    if (size > limit) {
      void cancel()
      throw Error('릴리스 응답 크기 초과')
    }
    chunks.push(value)
  }
  return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks)))
}

async function latest(current, request = fetch) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 5000)
  let release
  try {
    release = await readRelease(current, request, controller.signal)
  } finally {
    clearTimeout(timer)
  }
  if (typeof release?.tag_name !== 'string' || typeof release.draft !== 'boolean'
      || typeof release.prerelease !== 'boolean') throw Error('잘못된 릴리스 응답')
  if (release.draft || release.prerelease) return null
  const version = versionFromTag(release.tag_name)
  if (!version || !newer(version, current)) return null
  return { version, url: releasePage(release.html_url) }
}

module.exports = { latest, versionFromTag }
