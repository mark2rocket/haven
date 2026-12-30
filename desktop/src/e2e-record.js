'use strict'
// 검증 실행(HAVEN_DESKTOP_E2E_OUT)의 기록: Haven 화면이 준비되면 결과(result.json)와 화면(page.png, 방문한 화면들)을 남긴다.

const fs = require('node:fs')
const path = require('node:path')
const { app, Menu } = require('electron')

const autostart = require('./autostart')

const E2E_PAGE_WAIT_MS = 20_000

// 검증 실행: 페이지가 연결 상태를 그릴 때까지 기다렸다가 화면과 결과를 파일로 남긴다.
async function recordE2e({ window, connection, choice, ui, e2eOut, home, started, drive }) {
  const wanted = process.env.HAVEN_DESKTOP_E2E_AUTOSTART
  if (choice.teamPending) {
    const solo = process.env.HAVEN_DESKTOP_E2E_TEAM_MODE === 'solo'
    const first = await visitScreen(window, { name: 'team', steps: [], expect: '일을 어떻게 위임할까요?' }, e2eOut)
    if (!first.ok || !await window.webContents.executeJavaScript(
      "document.querySelector('input[type=radio]:checked')?.closest('label').innerText.startsWith('팀 · 에이전트 4개')"
    )) throw Error('처음 준비에서 팀이 선택되지 않았습니다.')
    ui.phases.push('team')
    if (solo) {
      await window.webContents.executeJavaScript("document.querySelectorAll('input[type=radio]')[1].click()")
      const consent = await visitScreen(window, { name: 'solo', steps: [], expect: '웹 읽기 허용' }, e2eOut)
      if (!consent.ok) throw Error('웹 읽기 동의 안내가 없습니다.')
    }
    if (drive) await drive('team', window.webContents)
    const summary = await visitScreen(window, { name: 'complete', steps: drive ? [] : [{ click: '계속' }], expect: 'Haven 시작' }, e2eOut)
    if (!summary.ok || !summary.text.includes(solo ? '1인 · CMO 에이전트' : '팀 · 에이전트 4개')) throw Error('완료 화면을 확인하지 못했습니다.')
    ui.phases.push('complete')
    if (drive) await drive('complete', window.webContents)
    else if (wanted) await window.webContents.executeJavaScript(`{
      const box = document.querySelector('.hv-first input[type=checkbox]')
      if (box.checked !== ${wanted === 'on'}) box.click()
    }`)
    await visitScreen(window, { name: 'started', steps: drive ? [] : [{ click: 'Haven 시작' }], expect: '새 프로젝트' }, e2eOut)
  } else if (wanted) {
    const item = Menu.getApplicationMenu().getMenuItemById('autostart')
    if (item && item.checked !== (wanted === 'on')) item.click()
  }
  const deadline = Date.now() + E2E_PAGE_WAIT_MS
  let page
  while (Date.now() < deadline) {
    page = await window.webContents.executeJavaScript(`({
      title: document.querySelector('.hv-title') && document.querySelector('.hv-title').textContent,
      status: document.querySelector('.hv-status') && document.querySelector('.hv-status').textContent,
      sidebar: !!document.querySelector('.hv-sidebar nav') && !document.querySelector('.hv-tabs'),
      chatHome: document.querySelector('.hv-switch button[aria-current=page]')?.textContent === '채팅'
        && !!document.querySelector('.hv-recent') && !!document.querySelector('.hv-composer textarea'),
      project: (document.querySelector('header select option:checked') || {}).textContent || null,
      text: (document.querySelector('.hv-content') || {}).innerText || '',
      ready: !!document.querySelector('.hv-content, .hv-onboard') &&
        !Array.from(document.querySelectorAll('.hv-app [role=status]')).some(el => el.textContent.includes('불러오는 중')),
      state: document.querySelector('.hv-status') && document.querySelector('.hv-status').dataset.state || null,
    })`)
    if (page.state && page.ready) break
    await new Promise((resolve) => setTimeout(resolve, 200))
  }
  if (page?.state === 'ok') {
    page.versions = await window.webContents.executeJavaScript(
      "window.havenShell.request('/health').then(h => [h.version, h.hermes.version])"
    )
  }
  const image = await window.webContents.capturePage()
  fs.mkdirSync(e2eOut, { recursive: true })
  fs.writeFileSync(path.join(e2eOut, 'page.png'), image.toPNG())
  const visits = []
  for (const visit of JSON.parse(process.env.HAVEN_DESKTOP_E2E_VISITS || '[]')) {
    visits.push({ name: visit.name, ...(await visitScreen(window, visit, e2eOut)) })
  }
  fs.writeFileSync(
    path.join(e2eOut, 'result.json'),
    JSON.stringify(
      {
        mode: connection.mode,
        choice: choice.mode,
        setup_phases: ui.phases,
        hermes_home: connection.hermesHome,
        api_origin: connection.identity.api_origin,
        url: window.webContents.getURL(),
        page,
        packaged: app.isPackaged,
        user_data: app.getPath('userData'),
        autostart: { file: autostart.agentPath(home), enabled: autostart.enabled(home) },
        visits,
        elapsed_ms: Date.now() - started,
      },
      null,
      2,
    ),
  )
  return page && page.ready && page.state === 'ok' && visits.every((visit) => visit.ok)
}

// 검증 실행: 글로 찾은 선택지·버튼을 차례로 누르고, 기대한 글이 보이면 그 화면을 남긴다.
async function visitScreen(window, { name, steps, expect }, e2eOut) {
  const act = (step) => `(() => {
    const wanted = ${JSON.stringify(step.select || step.click)}
    if (${JSON.stringify(Boolean(step.select))}) {
      const select = document.querySelector('header select')
      const option = select && Array.from(select.options).find((item) => item.textContent.trim() === wanted)
      if (!option) return false
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(select, option.value)
      select.dispatchEvent(new Event('change', { bubbles: true }))
      return true
    }
    const buttons = Array.from(document.querySelectorAll('.hv-app button')).filter(
      (item) => !item.disabled && item.getClientRects().length)
    const button = buttons.find(item => item.textContent.trim() === wanted)
      || buttons.find(item => item.textContent.trim().includes(wanted))
    if (!button) return false
    button.click()
    return true
  })()`
  const until = async (script) => {
    const deadline = Date.now() + E2E_PAGE_WAIT_MS
    while (Date.now() < deadline) {
      if (await window.webContents.executeJavaScript(script)) return true
      await new Promise((resolve) => setTimeout(resolve, 200))
    }
    return false
  }
  for (const step of steps) {
    if (!(await until(act(step)))) return { ok: false, missing: step.select || step.click }
  }
  const shown = await until(`document.querySelector('.hv-app').innerText.includes(${JSON.stringify(expect)})`)
  await new Promise((resolve) => setTimeout(resolve, 300))
  fs.writeFileSync(path.join(e2eOut, `${name}.png`), (await window.webContents.capturePage()).toPNG())
  const text = await window.webContents.executeJavaScript(`(document.querySelector('.hv-content') || document.querySelector('.hv-app')).innerText`)
  return { ok: shown, ...(shown ? {} : { missing: expect }), text: text.slice(0, 1500) }
}

// 검증 실행에서는 GitHub와 브라우저에 닿지 않는다. 지정한 로컬 서버에만 요청하고
// 네이티브 대화 상자에 넘긴 값과 메뉴 표시, 브라우저에 넘길 주소를 기록한다.
function updateProbe(out) {
  const port = Number(process.env.HAVEN_DESKTOP_E2E_UPDATE_PORT)
  if (!Number.isInteger(port) || port < 1 || port > 65535) return null
  const result = { dialogs: [], opened: [] }
  return {
    request: (url, options) => fetch(`http://127.0.0.1:${port}${new URL(url).pathname}`, options),
    show: async options => {
      result.dialogs.push(options)
      return { response: Number(process.env.HAVEN_DESKTOP_E2E_UPDATE_RESPONSE || 0) }
    },
    open: url => result.opened.push(url),
    async record(updates) {
      await updates.start()
      if (process.env.HAVEN_DESKTOP_E2E_UPDATE_MANUAL) await updates.items()[0].click()
      result.label = Menu.getApplicationMenu().getMenuItemById('updates').label
      fs.mkdirSync(out, { recursive: true })
      fs.writeFileSync(path.join(out, 'updates.json'), JSON.stringify(result))
    },
  }
}

module.exports = { recordE2e, updateProbe }
