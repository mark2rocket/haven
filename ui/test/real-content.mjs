import assert from 'node:assert/strict'
import { mkdir, readFile, writeFile } from 'node:fs/promises'

// 파일 이름은 화면의 텍스트로만 남고 서버로는 PNG 바이트만 보낸다.
async function image(page, color) {
  const data = await page.evaluate(color => {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 1080
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = color
    ctx.fillRect(0, 0, 1080, 1080)
    ctx.fillStyle = '#edecd9'
    ctx.beginPath()
    ctx.arc(730, 380, 210, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = '#295d55'
    ctx.beginPath()
    ctx.ellipse(250, 1110, 970, 490, -0.28, 0, Math.PI * 2)
    ctx.fill()
    return canvas.toDataURL().split(',')[1]
  }, color)
  return { name: '<img onerror=alert(1)>.png', mimeType: 'image/png', buffer: Buffer.from(data, 'base64') }
}

export async function exerciseM4({ root, page, slug, api, scratch, button, waitFor, captureBoth }) {
  const dir = scratch + '/m4'
  await mkdir(dir)
  const click = (name, where) => button(name, where).click()
  const field = name => root.getByLabel(name, { exact: true })
  const capture = async (name, region) => {
    assert.doesNotMatch(await region.innerText(), /undefined|\[object Object\]|brand_kit|in_review|t_1x1|t_4x5|evidence_ids|creative_code|manual_review/)
    if (['copy', 'plan', 'tracking'].includes(name)) return captureBoth(dir, name, region)
    await region.screenshot({ path: dir + '/' + name + '.png' })
  }
  const content = root.locator('.hv-content')
  const detail = root.getByRole('region', { name: '산출물 상세' })
  const batch = root.getByRole('region', { name: '소재 묶음 승인' })
  const images = async (region, count) => waitFor(() => region.locator('img.hv-preview').evaluateAll(
    (list, n) => list.length === n && list.every(img => img.naturalWidth === 1080), count
  ), '서버에서 받은 소재 표시')
  const assets = async () => (await api('/projects/' + slug + '/assets')).assets
  const first = await image(page, '#9ac8ca')
  const second = await image(page, '#e8a57c')
  await click('소재 합성')
  await root.getByText(/브랜드 키트를 먼저 저장/).waitFor()
  assert.ok(await button('실행 시작').isDisabled())
  await click('설정')
  await click('브랜드 키트')
  await root.getByLabel('금지어 (한 줄에 하나)').fill('최저가')
  await click('브랜드 키트 저장')
  await root.getByText(/이 프로젝트 v1/).waitFor()
  await capture('brand', content)
  await click('홈')
  await click('콘텐츠 기획')
  await root.getByLabel('요청 사항 (선택)').fill('메타 피드에서 러닝화 구매를 유도하는 광고')
  await click('실행 시작')
  await root.getByRole('button', { name: /● 콘텐츠 기획/ }).click()
  await root.getByRole('table', { name: '앵글 점수표' }).waitFor()
  await capture('plan', detail)
  // 첫 변형은 합성용으로 유지하고 실제 프로젝트의 대조된 증거와 근거 없는 줄을 함께 제출한다.
  const source = (await api('/projects/' + slug + '/evidence')).evidence.find(e =>
    e.source_uri?.includes('acme-report.html') && ['L2', 'L3'].includes(e.level))
  assert.ok(source)
  const file = scratch + '/evals/judge-fixtures.json'
  const fixture = JSON.parse(await readFile(file, 'utf8'))
  const variants = fixture['copy.write/write'].variants
  variants[1].body = { text: '국내 러닝화 시장 점유율 12.5%', evidence_ids: [source.id] }
  variants.push({ ...variants[0], hook: { text: '근거 없는 99%', evidence_ids: [] } })
  await writeFile(file, JSON.stringify(fixture))
  await click('카피 작성')
  await root.getByLabel(/카피 변형 수/).fill('3')
  await click('실행 시작')
  await root.getByRole('button', { name: /● 카피/ }).click()
  await root.getByText(/변형 간 중복률/).click()
  await detail.getByText(/원래 3번/).waitFor()
  await detail.getByText(/12\.5%/).locator('..').getByRole('button').press('Enter')
  await button('증거 닫기').press('Escape')
  await capture('copy', detail)
  await click('소재 브리프 만들기')
  await click('실행 시작')
  await root.getByRole('button', { name: /● 소재 브리프/ }).click()
  await root.getByText(/1:1.*4:5/).waitFor()
  await click('소재 합성')
  await field('원본 이미지').setInputFiles(first)
  await root.getByText(/<img onerror/).waitFor()
  assert.equal(await detail.locator('img').count(), 0)
  await click('실행 시작')
  await images(batch, 2)
  await capture('approval', batch)
  await click('묶음 전체 승인')
  await waitFor(async () => (await assets()).filter(v => v.effective).length === 2, '합성 묶음 승인')
  // 서버의 승인 직후에는 바로 전 묶음 두 장이 화면에 남아 있을 수 있다.
  await batch.waitFor({ state: 'hidden' })
  await click('소재 가져오기')
  await field('가져올 이미지').setInputFiles([first, second])
  await click('실행 시작')
  await images(batch, 2)
  const codes = (await assets()).filter(v => v.origin_kind === 'imported').map(v => v.artifact_id)
  assert.equal(codes.length, 2)
  await batch.getByRole('checkbox', { name: codes[0] + ' 승인 선택', exact: true }).press('Space')
  await waitFor(() => button('선택 승인', batch).isEnabled(), '가져온 소재 선택 반영')
  await button('선택 승인').press('Enter')
  await waitFor(async () => (await assets()).some(x => x.artifact_id === codes[0] && x.effective), '가져온 소재 부분 승인')
  await images(batch, 1)
  await waitFor(() => button('수정 요청', batch).isEnabled(), '남은 카드 입력 준비')
  await batch.getByRole('article').press('r')
  const comment = batch.getByRole('textbox', { name: '수정할 내용' })
  assert.equal(await comment.inputValue(), '')
  await comment.fill('배경을 밝게 바꿔 주세요.')
  await button('수정 요청 보내기').press('Enter')
  await click('답하기')
  await field('가져올 이미지').setInputFiles([first, await image(page, '#f7d5a4')])
  await click('입력을 고쳐 재개')
  await batch.getByText(new RegExp(codes[1] + ' · v2')).waitFor()
  await images(batch, 1)
  await click('산출물')
  await click('소재 허브')
  const hub = root.getByRole('region', { name: '소재 허브' })
  await images(hub, 4)
  await capture('grid', hub)
  await click('표')
  assert.equal(await hub.getByRole('row').count(), 5)
  await capture('table', hub)
  await hub.getByRole('checkbox').first().check()
  await hub.getByRole('checkbox').nth(1).check()
  await click('나란히 보기')
  await images(hub, 2)
  await capture('side', hub)
  await click('비교 닫기')
  await click('격자')
  await click('버전 비교')
  await images(hub, 2)
  await click('다크 모드')
  await page.setViewportSize({ width: 1024, height: 1450 })
  assert.ok(await root.evaluate(el => el.scrollWidth <= el.clientWidth))
  await capture('versions', hub)
  await click('라이트 모드')
  await page.setViewportSize({ width: 1660, height: 2100 })
  await click('비교 닫기')
  const code = (await assets()).find(v => v.origin_kind === 'generated').artifact_id
  await button('추적 표 연결', hub).first().click()
  const picker = root.locator('select[name="0-creative_code"]')
  assert.equal(await picker.inputValue(), code)
  assert.doesNotMatch(await picker.innerText(), new RegExp(codes[1]))
  for (const [key, value] of Object.entries({
    format: 'img', date: '261215', landing_url: 'https://example.org', utm_source: 'meta',
    utm_medium: 'paid_social', utm_campaign: 'fall'
  })) {
    await root.locator('input[name="0-' + (['format', 'date'].includes(key) ? 'token-' : '') + key + '"]').fill(value)
  }
  await capture('tracking', root.locator('form').filter({ hasText: '추적 표 만들기' }))
  const tablesPath = '/projects/' + slug + '/artifacts'
  const before = new Map((await api(tablesPath)).artifacts.map(x => [x.artifact_id, x.effective_version]))
  await click('실행 시작')
  for (const title of ['네이밍 표', 'UTM 표']) {
    await click('승인', root.getByRole('article').filter({ hasText: title }))
  }
  const tables = await waitFor(async () => {
    const list = (await api(tablesPath)).artifacts
    const rows = list.filter(x => ['naming_table', 'utm_table'].includes(x.type) && x.effective_version && before.get(x.artifact_id) !== x.effective_version)
    return rows.length === 2 && rows
  }, '소재를 연결한 표 승인')
  for (const t of tables) {
    const row = (await api('/artifacts/' + t.artifact_id + '/versions/' + t.effective_version)).data.rows[0]
    assert.equal(row.creative_code, code)
    assert.ok((row.name || row.utm_content).includes(code))
  }
  await click('산출물')
  await click('소재 허브')
  await click('승인 대기 1개')
  await images(batch, 1)
  await click('묶음 전체 승인')
  await waitFor(async () => (await assets()).filter(v => v.effective).length === 4, '수정본 승인')
  console.log('M4 기획 → 카피 → 브리프 → 합성·가져오기 → 전체·부분 승인 및 수정 → 버전 비교 → 두 표 코드 확인')
}
