// 실제 Hermes와 고정 응답 모델(scripts/e2e-ui.sh --model)로 "설정 · AI 모델 · 팀원별 모델"을 확인한다.
// 화면의 값은 REST와 격리 HOME의 프로필 설정 파일과 대조한다. 녹화 폴더를 주면 장면마다 멈춘다.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { apiRequest } from '../../desktop/src/gateway-attach.js'
import { apiPath } from '../../desktop/src/ui-bridge.js'

const [modelScript, url, videoDir] = process.argv.slice(2)
const home = process.env.HERMES_HOME
const high = 'gpt-5.6-sol', light = 'gpt-5.6-luna', refused = 'gpt-5.6-terra'
async function api(path, method = 'GET', body) {
  const response = await apiRequest(home, { path: apiPath(path, method), method, body })
  if (response.status >= 300) throw Object.assign(new Error(response.json?.error || '응답 ' + response.status), { status: response.status })
  return response.json
}
// 운영자의 메뉴 "AI 계정"이 부르는 것과 같은 스크립트로 전원에게 쓴다(부록 A).
function connect(base, model = high) {
  execFileSync(modelScript, [], { stdio: 'pipe', env: { ...process.env,
    HAVEN_MODEL_BASE_URL: base, HAVEN_MODEL_API_KEY: 'local-only', HAVEN_MODEL_NAME: model } })
}
async function profileModels() {
  const rows = {}
  for (const id of ['cmo', 'researcher', 'performance', 'content']) {
    const text = await readFile(resolve(home, 'profiles/haven-' + id + '/config.yaml'), 'utf8')
    rows[id] = text.match(/^model:\n(?:[ \t]+.*\n)*?[ \t]+default: ['"]?([^'"\n]+)/m)[1]
  }
  return rows
}

await api('/projects', 'POST', { slug: 'autumn', name: '가을 신제품 캠페인' })
const initial = await api('/team-models')
assert.deepEqual(initial.models, [high, light, refused])
assert.equal(initial.has_overrides, false)
assert.deepEqual(await profileModels(), initial.assignments)

const browser = await chromium.launch()
const viewport = { width: 1400, height: 1020 }
const page = await browser.newPage({ viewport, locale: 'ko-KR', colorScheme: 'light',
  recordVideo: videoDir ? { dir: process.env.TMPDIR, size: viewport } : undefined })
const root = page.locator('.hv-app')
const button = (name, where = root) => where.getByRole('button', { name, exact: true })
const models = root.locator('.hv-models')
const select = name => models.getByLabel(name + ' 모델', { exact: true })
const pause = (ms = 5500) => page.waitForTimeout(videoDir ? ms : 80)
const captures = resolve('../docs/captures/model')
const focused = locator => locator.evaluate(el => el === document.activeElement)
const clean = async () => assert.doesNotMatch(await root.innerText(),
  /팀원|리서처|에이전트 에이전트|\/Users\/|\/private\/|127\.0\.0\.1|local-only|api_key|haven-cmo|openai-codex|Claude|선택됨/)
async function capture(name) {
  await clean()
  if (videoDir) return
  await mkdir(captures, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await page.locator('.hv-app[data-theme=' + theme + ']').waitFor()
    await page.screenshot({ path: resolve(captures, name + '-' + theme + '.png') })
  }
  await page.emulateMedia({ colorScheme: 'light' })
}
// 영상에만 넣는 장면 설명. 제품 화면이 아니다.
async function caption(text) {
  if (!videoDir) return
  await page.evaluate(text => {
    let box = document.getElementById('e2e-caption')
    if (!box) {
      box = document.body.appendChild(document.createElement('div'))
      box.id = 'e2e-caption'
      box.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);padding:10px 18px;' +
        'background:#1a1a18;color:#fff;font:600 16px system-ui;border-radius:8px;z-index:9999;pointer-events:none'
    }
    box.textContent = '검증 장면 · ' + text
  }, text)
}
// 다른 설정 항목에 갔다가 돌아와 화면이 다시 읽게 한다.
async function reopen() {
  await button('채널·추적 규칙', root.getByLabel('설정 항목')).press('Enter')
  await button('AI 모델', root.getByLabel('설정 항목')).press('Enter')
  await models.waitFor()
}
async function rows() {
  const values = {}
  for (const [id, name] of [['cmo', 'CMO 에이전트'], ['researcher', '리서치 에이전트'], ['performance', '퍼포먼스 에이전트'], ['content', '콘텐츠 에이전트']])
    values[id] = await select(name).inputValue()
  return values
}
try {
  await page.exposeFunction('requestHaven', (path, method, body) => api(path, method, body))
  await page.addInitScript(() => {
    window.havenShell = { embedded: false, request: window.requestHaven, subscribe: () => () => {} }
  })
  await page.goto(pathToFileURL(resolve('../plugin/dashboard/dist/haven.html')).href)
  await caption('설정 · AI 모델 · 에이전트별 모델')
  await button('설정 · AI 모델').press('Enter')
  await button('AI 모델', root.getByLabel('설정 항목')).press('Enter')
  await models.getByText('연결한 계정에서 쓸 수 있는 모델만 보입니다').waitFor()
  await models.getByText('연결: OpenAI API 키').waitFor()
  // 처음에는 지금 배정과 Haven 추천(균형)만 보인다. 묶음 카드와 고르기는 수정에서 펼친다.
  const recommend = models.locator('[aria-labelledby=hv-models-recommend]')
  assert.match(await recommend.innerText(), /퍼포먼스 에이전트 · gpt-5\.6-luna/)
  assert.equal(await models.getByLabel('모델 묶음').count(), 0)
  assert.doesNotMatch(await models.innerText(), /품질 미보증/)
  await pause()
  await capture('recommend')
  const edit = button('수정', models)
  await edit.press('Enter')
  // 업그레이드한 설치처럼 넷이 같은 모델이면 품질 우선과 같다. 고른 것처럼 쓰지 않는다.
  const quality = models.getByRole('region', { name: '품질 우선' })
  assert.match(await quality.innerText(), /지금 배정과 같음/)
  assert.match(await models.getByRole('region', { name: '절약' }).innerText(), /전략·조사 품질이 낮아질 수 있습니다/)
  assert.deepEqual(await select('CMO 에이전트').locator('option').allInnerTexts(), [high, light, refused])
  await pause()
  await capture('bundles')
  await edit.press('Enter')

  // 1. Haven 추천 → 확인 → 저장 → 다시 읽은 값(자동 적용 없음)
  await caption('Haven 추천대로 바꾸기 → 바뀌는 내용 확인')
  await button('추천대로 바꾸기').press('Enter')
  const confirm = root.locator('#hv-models-confirm')
  await confirm.waitFor()
  assert.ok(await focused(confirm))
  assert.match(await models.innerText(), /퍼포먼스 에이전트: gpt-5\.6-sol → gpt-5\.6-luna/)
  assert.deepEqual(await profileModels(), initial.assignments, '확인 전에 저장했다')
  // 진행 중 안내는 /agents의 끝나지 않은 실행 수와 같아야 한다(설치가 넣은 샘플 프로젝트의 실행 포함).
  const busy = (await api('/agents')).agents.filter(a => a.id in initial.assignments && a.active_runs > 0)
  const confirmText = await root.locator('[aria-labelledby=hv-models-confirm]').innerText()
  if (busy.length) assert.ok(confirmText.includes(busy.map(a => a.name).join(', ') + '에게 진행 중인 작업이 있습니다'))
  else assert.doesNotMatch(confirmText, /진행 중인 작업이 있습니다/)
  await root.locator('[aria-labelledby=hv-models-confirm]').evaluate(e => e.scrollIntoView({ block: 'end' }))
  await pause()
  await capture('confirm')
  await page.keyboard.press('Tab')
  assert.ok(await focused(button('확인하고 저장')))
  await page.keyboard.press('Enter')
  const result = models.locator('[role=status].hv-sheet')
  await result.getByText('저장했습니다.').waitFor({ timeout: 90000 })
  assert.ok(await focused(result))
  const balanced = await api('/team-models')
  assert.deepEqual(balanced.assignments, initial.bundles.balanced.assignments)
  assert.deepEqual(await profileModels(), balanced.assignments)
  await recommend.getByText('추천 배정과 같음').waitFor()
  await pause()

  // 2. 수정에서 한 명 직접 바꾸기
  await caption('수정 → 퍼포먼스 에이전트만 직접 바꾸기')
  await edit.press('Enter')
  assert.deepEqual(await rows(), balanced.assignments)
  assert.match(await models.getByRole('region', { name: '균형' }).innerText(), /지금 배정과 같음/)
  await select('퍼포먼스 에이전트').focus()
  await select('퍼포먼스 에이전트').selectOption(high)
  await models.getByText('직접 고름', { exact: true }).waitFor()
  await pause()
  await capture('manual')
  await button('바뀌는 내용 확인').press('Enter')
  await models.getByText('퍼포먼스 에이전트: gpt-5.6-luna → gpt-5.6-sol').waitFor()
  await pause()
  await button('확인하고 저장').press('Enter')
  await result.getByText('저장했습니다.').waitFor({ timeout: 90000 })
  const manual = await api('/team-models')
  assert.deepEqual(manual.assignments, { ...balanced.assignments, performance: high })
  assert.equal(manual.selected, null)
  assert.deepEqual(await profileModels(), manual.assignments)
  assert.deepEqual(await rows(), manual.assignments)
  await pause()

  // 3. 시험 호출이 거부되는 모델은 저장하지 않는다
  await caption('시험 호출이 거부되는 모델은 저장하지 않음')
  await select('콘텐츠 에이전트').selectOption(refused)
  await button('바뀌는 내용 확인').press('Enter')
  await button('확인하고 저장').press('Enter')
  const alert = models.locator('[role=alert]')
  await alert.getByText('저장하지 않았습니다. 아무것도 바뀌지 않았습니다.').waitFor({ timeout: 90000 })
  assert.ok(await focused(alert))
  assert.match(await alert.innerText(), /시험 호출에서 모델 연결을 확인하지 못했습니다/)
  assert.deepEqual((await api('/team-models')).assignments, manual.assignments)
  assert.deepEqual(await profileModels(), manual.assignments)
  await pause()
  await capture('failed')

  // 4. 앱의 "AI 계정"에서 기본 모델을 고르면 팀원별 선택을 모두 덮어쓴다
  await button('되돌리기').press('Enter')
  assert.equal((await api('/team-models')).has_overrides, true)
  await caption('화면 맨 위 메뉴 막대의 ‘AI 계정’에서 기본 모델을 전원에게 적용')
  await pause(2000)
  connect(url)
  await reopen()
  const reset = await api('/team-models')
  assert.deepEqual(reset.assignments, initial.assignments)
  assert.equal(reset.has_overrides, false)
  assert.deepEqual(await profileModels(), initial.assignments)
  await button('추천대로 바꾸기').waitFor()
  await edit.press('Enter')
  assert.deepEqual(await rows(), initial.assignments)
  await quality.getByText('지금 배정과 같음').waitFor()
  await pause()

  if (!videoDir) {
    // Hermes 안(상단 탭)과 최소 창 폭에서도 가로로 넘치지 않는다.
    const embedded = await browser.newPage({ viewport: { width: 1100, height: 900 }, locale: 'ko-KR' })
    await embedded.exposeFunction('requestHaven', (path, method, body) => api(path, method, body))
    await embedded.addInitScript(() => {
      window.havenShell = { embedded: true, request: window.requestHaven, subscribe: () => () => {} }
    })
    await embedded.goto(pathToFileURL(resolve('../plugin/dashboard/dist/haven.html')).href)
    const tabs = embedded.locator('.hv-tabs')
    await button('에이전트', tabs).press('Enter')
    await embedded.getByLabel('에이전트 목록').waitFor()
    await button('관리·연동', tabs).press('Enter')
    await embedded.getByRole('heading', { name: '에이전트 4개' }).waitFor()
    for (const theme of ['light', 'dark']) {
      await embedded.emulateMedia({ colorScheme: theme })
      await embedded.locator('.hv-app[data-theme=' + theme + ']').waitFor()
      assert.doesNotMatch(await embedded.locator('.hv-app').innerText(), /팀원|리서처|에이전트 에이전트|\/Users\/|\/private\/|127\.0\.0\.1|local-only|api_key|@/)
      await embedded.screenshot({ path: resolve(captures, '../team/tabs-' + theme + '.png') })
    }
    await button('설정', tabs).press('Enter')
    await embedded.getByLabel('설정 항목').getByRole('button', { name: 'AI 모델', exact: true }).press('Enter')
    await embedded.locator('.hv-models .hv-bundles').waitFor()
    assert.ok(await embedded.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await embedded.locator('.hv-models').getByRole('button', { name: '수정', exact: true }).press('Enter')
    await embedded.getByLabel('모델 묶음').waitFor()
    assert.ok(await embedded.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    assert.doesNotMatch(await embedded.locator('.hv-models').innerText(), /메뉴의|메뉴 막대/)
    await embedded.close()

    // 5. 직접 입력한 주소: 묶음 없이 이유와 팀원별 고르기만
    connect(url.replace(/\/v1$/, '/custom/v1'))
    await reopen()
    const custom = await api('/team-models')
    assert.ok(Object.values(custom.bundles).every(b => b.assignments === null && b.reason))
    await recommend.getByText(custom.bundles.balanced.reason).waitFor()
    await edit.press('Enter')
    assert.equal(await models.getByLabel('모델 묶음').count(), 0)
    assert.equal(await models.getByText(custom.bundles.balanced.reason).count(), 1)
    assert.ok(!(await select('CMO 에이전트').isDisabled()))
    await capture('no-bundles')

    // 6. 사용자의 기존 Hermes에 얹은 설치처럼 전용 표식이 없으면 읽기 전용이다
    const marker = resolve(home, '.managed')
    const saved = await readFile(marker, 'utf8')
    execFileSync(resolve('../scripts/remove-temp.sh'), [marker])
    try {
      await reopen()
      const readonly = await api('/team-models')
      assert.equal(readonly.editable, false)
      await models.getByRole('note').getByText(readonly.reason).waitFor()
      assert.equal(await models.locator('select').count(), 0)
      assert.equal(await models.locator('button').count(), 0)
      // 메뉴의 "AI 계정"은 Haven이 관리하는 설치에만 있어 안내하지 않는다. 사유도 한 번만 보인다.
      const text = await models.innerText()
      assert.doesNotMatch(text, /메뉴의|메뉴 막대/)
      assert.equal(text.split(readonly.reason).length, 2)
      assert.match(await models.locator('[aria-labelledby=hv-models-now]').innerText(), /CMO 에이전트 · gpt-5\.6-sol/)
      await capture('readonly')
      await assert.rejects(api('/team-models', 'PUT', { assignments: { cmo: light } }), e => e.status === 409)
    } finally {
      await writeFile(marker, saved)
    }
  } else {
    await caption('끝')
    await pause(2000)
    await mkdir(videoDir, { recursive: true })
    const video = page.video()
    await page.close()
    await video.saveAs(resolve(videoDir, 'model.webm'))
  }
} finally {
  await browser.close()
}
console.log('real-team-models: 묶음 적용·직접 고름·거부·전원 적용' + (videoDir ? ' 녹화' : '·묶음 없음·읽기 전용') + ' 통과')
