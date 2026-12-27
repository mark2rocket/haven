// 실제 승인과 사본 쓰기는 플러그인이 한다. 운영체제 창 두 개만 이 검사 안에서 대체한다.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { chmod, mkdir, readFile, realpath, rename, stat, writeFile } from 'node:fs/promises'
import { join, resolve, sep } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { folderActions } from '../../desktop/src/folders.js'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath, watchEvents } from '../../desktop/src/ui-bridge.js'
import { displayFolders } from './folder-display.mjs'

const [videoDir] = process.argv.slice(2)
const { HOME: home, HERMES_HOME: hermes } = process.env
const project = 'autumn'
const name = '가을 신제품 캠페인'
const before = join(home, 'Haven')
const after = join(home, '캠페인 사본')
const captures = resolve('../docs/captures/folder')
const request = (path, method = 'GET', body) => apiRequest(hermes, { path: apiPath(path, method), method, body })
async function api(...args) {
  const response = await request(...args)
  assert.ok(response.status >= 200 && response.status < 300, 'Haven 응답 ' + response.status)
  return response.json
}
async function inside(path) {
  assert.ok((await realpath(path)).startsWith(home + sep), '격리 HOME 밖의 폴더')
  return path
}
assert.match(home, /^\/(private\/)?tmp\/hv-[\w-]{6}$/)
assert.equal(await realpath(home), home)
assert.equal((await api('/folders')).root, before)
await mkdir(after)
const picked = [], opened = []
const actions = folderActions(request, async () => {
  picked.push(await inside(after))
  await page.evaluate(() => window.onPicked?.())
  return after
}, async path => {
  opened.push(await inside(path))
  return ''
})

await api('/projects', 'POST', { slug: project, name })
const brief = await api('/runs', 'POST', { project, playbook: 'brief.create',
  args: { request: '가을 신제품 구매 전환을 늘리고 싶어요.', title: '가을 신제품 브리프' } })
await mkdir(captures, { recursive: true })
const browser = await chromium.launch()
const viewport = { width: 1280, height: 820 }
const page = await browser.newPage({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const root = page.locator('.hv-app')
const panel = root.getByRole('region', { name: '프로젝트 폴더' })
const campaign = panel.getByRole('article', { name, exact: true })
const readCampaign = async () => (await api('/folders')).projects.find(row => row.project === project)
const button = (name, where = root) => where.getByRole('button', { name, exact: true })
const pause = async () => { if (videoDir) await page.waitForTimeout(2000) }
async function capture(label) {
  assert.doesNotMatch(await root.innerText(), /\/Users\/|\/private\/|\/tmp\/|@\w+\.|api_key|haven-cmo|run_id|autumn/)
  await page.screenshot({ path: resolve(captures, label + '.png') })
  await pause()
}
let stop, lock
try {
  await page.exposeFunction('requestHaven', async (...args) => {
    const data = await api(...args)
    return args[0].startsWith('/folders') ? displayFolders(data) : data
  })
  await page.exposeFunction('pickHaven', async () => {
    const result = await actions.changeFolder()
    return { folders: displayFolders(result.folders) }
  })
  await page.exposeFunction('openHaven', actions.openFolder)
  await page.addInitScript(() => {
    window.havenShell = {
      embedded: false, request: window.requestHaven, changeFolder: window.pickHaven, openFolder: window.openHaven,
      onFolderPicked(picked) {
        window.onPicked = picked
        return () => { delete window.onPicked }
      },
      subscribe(event, connected) {
        window.onHaven = type => type === 'change' ? event() : connected(type === 'open')
        return () => { delete window.onHaven }
      }
    }
  })
  await page.goto(pathToFileURL(resolve('../plugin/dashboard/dist/haven.html')).href)
  stop = watchEvents(hermes, type => page.evaluate(t => window.onHaven?.(t), type).catch(() => {}))
  await button('프로젝트', root.locator('.hv-sidebar')).click()
  const approve = button('승인', root.getByRole('article'))
  try {
    await approve.waitFor({ timeout: 180000 })
  } catch (error) {
    const run = await api('/runs/' + brief.run_id).catch(() => null)
    const inbox = await api('/inbox?project=' + project).catch(() => null)
    const id = run?.reason?.approval_ids?.[0] ?? inbox?.items.find(i => i.tag === 'approval' && i.run_id === brief.run_id)?.ref.id
    const card = id ? await request('/approvals/' + id).catch(() => null) : null
    console.error('승인 대기 실패', {
      실행: run?.status, 까닭: run?.reason?.kind, 단계: run?.reason?.step,
      프로젝트: await root.locator('header select').evaluateAll(nodes => nodes[0]?.value).catch(() => null),
      인박스: inbox?.items.length, 승인조회: id ? card?.status ?? '조회 실패' : '카드 없음',
      경고: await root.getByRole('alert').count().catch(() => null)
    })
    throw error
  }
  assert.equal((await api('/runs/' + brief.run_id)).status, 'waiting_human')
  await api('/folders/refill', 'POST')
  // 갱신 대기를 놓치지 않게 격리된 사본 기록 디렉터리만 승인 직전부터 잠근다.
  lock = spawn('python3', ['-c', `
import fcntl, os, sys
from pathlib import Path
directory, = (Path.home()/".haven/folders").glob("*/autumn")
fd = os.open(directory, os.O_RDONLY)
fcntl.flock(fd, fcntl.LOCK_EX)
print("대기", flush=True)
sys.stdin.read()
`], { stdio: ['pipe', 'pipe', 'inherit'] })
  const [line] = await Promise.race([once(lock.stdout, 'data'), once(lock, 'exit')])
  assert.equal(String(line).trim(), '대기')
  await pause()
  await approve.click()
  await approve.waitFor({ state: 'detached' })
  assert.equal((await api('/runs/' + brief.run_id)).status, 'succeeded')
  await button('설정 · AI 계정').click()
  await button('프로젝트 폴더').click()
  await campaign.getByText('갱신 대기').waitFor()
  assert.equal((await readCampaign()).pending, true)
  await capture('pending')
  lock.stdin.end()
  await campaign.getByText('갱신 대기').waitFor({ state: 'detached' })
  const item = await readCampaign()
  assert.equal(item.file_count, 3)
  assert.ok(item.filled_at)
  assert.equal(await campaign.locator('time').getAttribute('datetime'), item.filled_at)
  await campaign.getByText('파일 3개', { exact: false }).waitFor()
  const relative = '1 기획/브리프 v1.md'
  const original = await readFile(await inside(join(before, name, relative)), 'utf8')
  assert.match(original, /가을 신제품/)
  await capture('normal')
  await button('위치 바꾸기').click()
  await panel.getByText('/home/example/캠페인 사본', { exact: true }).waitFor()
  await panel.getByText('/home/example/Haven', { exact: true }).waitFor()
  assert.deepEqual(picked, [after])
  assert.equal((await api('/folders')).root, after)
  const path = await inside(join(after, name, relative))
  assert.equal(await readFile(path, 'utf8'), original)
  assert.equal(await readFile(join(before, name, relative), 'utf8'), original)
  await capture('moved')

  const dir = await inside(join(after, name, '1 기획'))
  const mode = (await stat(dir)).mode & 0o777
  await rename(path, join(home, '옮긴 브리프.md'))
  await chmod(dir, 0o555)
  try {
    await button('지금 다시 채우기').click()
    await campaign.getByText(/쓰기 권한이 없습니다/).waitFor()
    await campaign.getByText(/작업과 승인은 그대로 진행됩니다/).waitFor()
    const failure = (await readCampaign()).last_error
    assert.equal(await campaign.locator('time').last().getAttribute('datetime'), failure.at)
    await panel.getByText('/home/example/Haven', { exact: true }).waitFor()
    await capture('failed')
    await button('프로젝트', root.locator('.hv-sidebar')).click()
    await panel.getByRole('alert').filter({ hasText: failure.message }).waitFor()
    assert.equal(await panel.locator('.hv-attention').count(), 0)
    await capture('project-failed')
    await button('설정 · AI 계정').click()
    await button('프로젝트 폴더').click()
    await campaign.getByText(/쓰기 권한이 없습니다/).waitFor()
  } finally {
    await chmod(dir, mode)
  }
  await button('다시 시도', campaign).click()
  await campaign.getByText(/작업과 승인은 그대로 진행됩니다/).waitFor({ state: 'detached' })
  assert.equal((await readCampaign()).last_error, null)
  assert.equal(await readFile(path, 'utf8'), original)
  await pause()
  await writeFile(path, '직접 다듬은 브리프')
  await button('지금 다시 채우기').click()
  await campaign.getByText(relative, { exact: true }).waitFor()
  assert.equal(await readFile(path, 'utf8'), '직접 다듬은 브리프')
  await capture('preserved')
  await button('폴더 열기', panel).click()
  await panel.locator('button:enabled').filter({ hasText: '폴더 열기' }).waitFor()
  assert.deepEqual(opened, [after])
  await button('프로젝트', root.locator('.hv-sidebar')).click()
  await button('폴더 열기', panel).click()
  await panel.locator('button:enabled').filter({ hasText: '폴더 열기' }).waitFor()
  assert.deepEqual(opened, [after, join(after, name)])
  assert.equal(await panel.getByRole('alert').count(), 0)
  await capture('project')
  if (videoDir) {
    await mkdir(videoDir, { recursive: true })
    const video = page.video()
    await page.close()
    await video.saveAs(resolve(videoDir, 'folder.webm'))
  }
} finally {
  lock?.stdin.end()
  stop?.()
  await browser.close()
}
console.log('승인·갱신 대기·위치 변경·쓰기 권한 실패와 회복·직접 고친 파일 보존·폴더 열기 확인')
