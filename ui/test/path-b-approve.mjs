// Path B 인수 검증(scripts/e2e-path-b.sh)의 화면 쪽: 사용자의 Hermes 대시보드에 로그인해 Haven 탭에서
// 샘플 프로젝트의 승인 카드 한 장(미디어 플랜)을 승인한다.
//   node test/path-b-approve.mjs <대시보드 포트> <캡처 폴더> <hermes 실행 파일>
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir } from 'node:fs/promises'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'

const [port, captures, hermes] = process.argv.slice(2)
const api = async (path) => {
  const response = await apiRequest(process.env.HERMES_HOME, { path: '/api/plugins/haven-marketing' + path })
  assert.ok(response.status < 300, response.json?.error || String(response.status))
  return response.json
}
const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, locale: 'ko-KR', colorScheme: 'light' })
page.setDefaultTimeout(60000)
const root = page.locator('.hv-app')
try {
  // Hermes CLI는 일회용 로그인 링크를 터미널에만 낸다. 그 링크를 메모리에서 브라우저로 넘긴다(파일·인자·오류에 남기지 않는다).
  const link = execFileSync(
    'python3',
    [
      '-c',
      `
import os, pty, re, subprocess, sys
master, slave = pty.openpty()
child = subprocess.Popen([sys.argv[1], "dashboard", "--no-open", "--port", sys.argv[2]],
                         stdout=slave, stderr=slave, stdin=subprocess.DEVNULL)
os.close(slave)
output = bytearray()
try:
    while True:
        chunk = os.read(master, 4096)
        if not chunk: break
        output.extend(chunk)
except OSError:
    pass
finally:
    os.close(master)
if child.wait() or not (url := re.search(rb"http://127[.]0[.]0[.]1:" + sys.argv[2].encode()
                                         + rb"/webapp/launch#[^\\s]+", output)):
    sys.exit("Hermes 로그인 링크를 받지 못했습니다.")
sys.stdout.buffer.write(url.group())
`,
      hermes,
      port,
    ],
    { timeout: 15000, encoding: 'utf8' },
  ).trim()
  await page.goto(link)
  await page.waitForURL((url) => url.pathname !== '/webapp/launch' && !url.hash, { timeout: 15000 })
  await page.goto('http://127.0.0.1:' + port + '/haven')
  await root.locator('[role=status][data-gateway="running"]').waitFor({ state: 'attached' })
  await root.getByRole('heading', { name: '샘플 · 담소 티 봄 정기배송', exact: true }).waitFor()

  await root.getByRole('button', { name: '홈', exact: true }).click()
  const before = await api('/inbox?project=sample')
  const waiting = before.items.filter((item) => item.tag === 'approval')
  assert.deepEqual(waiting.map((item) => item.type), ['media_plan'])
  const card = root.getByRole('article').filter({ hasText: '미디어 플랜' }).first()
  const approve = card.getByRole('button', { name: '승인', exact: true })
  await approve.waitFor()
  await mkdir(captures, { recursive: true })
  await root.screenshot({ path: captures + '/path-b-hermes-before.png' })
  await approve.click()
  await approve.waitFor({ state: 'detached' })
  await root.screenshot({ path: captures + '/path-b-hermes-approved.png' })

  const after = await api('/inbox?project=sample')
  assert.deepEqual(after.items.filter((item) => item.tag === 'approval'), [])
  const plan = (await api('/projects/sample/artifacts')).artifacts.find((item) => item.type === 'media_plan')
  assert.equal(plan.versions.find((version) => version.effective).status, 'approved')
  console.log('Hermes 화면에서 승인 1건: 미디어 플랜 v' + plan.effective_version + ' → approved')
} catch (error) {
  console.error('Haven 화면 상태:', (await root.innerText({ timeout: 1000 }).catch(() => '화면 없음')).slice(-1500))
  throw error
} finally {
  await browser.close()
}
