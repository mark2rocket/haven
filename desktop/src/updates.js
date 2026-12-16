'use strict'

const repo = 'mark2rocket/haven'
const releases = `https://github.com/${repo}/releases/`
const limit = 256 * 1024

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

async function latest(current, request = fetch) {
  const response = await request(`https://api.github.com/repos/${repo}/releases/latest`, {
    headers: { 'User-Agent': `Haven/${current}` },
    credentials: 'omit',
    redirect: 'error',
    signal: AbortSignal.timeout(5000),
  })
  if (!response.ok) {
    await response.body?.cancel()
    throw Error('릴리스 조회 실패')
  }
  const chunks = []
  let size = 0
  for await (const chunk of response.body) {
    size += chunk.length
    if (size > limit) throw Error('릴리스 응답 크기 초과')
    chunks.push(chunk)
  }
  const release = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks)))
  if (typeof release?.tag_name !== 'string' || typeof release.draft !== 'boolean'
      || typeof release.prerelease !== 'boolean') throw Error('잘못된 릴리스 응답')
  if (release.draft || release.prerelease) return null
  const match = /^v(\d{1,15}\.\d{1,15}\.\d{1,15})$/.exec(release.tag_name)
  if (!match || !newer(match[1], current)) return null
  return { version: match[1], url: releasePage(release.html_url) }
}

module.exports = { latest }
