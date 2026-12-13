'use strict'
// 준비 화면(setup.html)의 그리기. 상태는 메인 프로세스가 정하고(havenSetup.onState), 여기는 보이기와 누른 것 전하기만 한다.
;(() => {
  const el = (id) => document.getElementById(id)
  const TITLES = { choose: 'Haven을 준비합니다', working: 'Haven을 준비하는 중', failed: '준비하지 못했습니다', model: 'AI 모델 연결',
    sample: '샘플 프로젝트를 넣지 못했습니다' }

  function render(state) {
    el('title').textContent = TITLES[state.phase] || 'Haven'
    el('line').textContent = state.line || ''
    for (const phase of ['choose', 'failed', 'model', 'sample']) el(phase).hidden = state.phase !== phase
    el('existing').hidden = el('start-attach').hidden = !state.existingHermes
    if (state.existingHermes) el('existing').textContent = `이 컴퓨터에 Hermes가 있습니다: ${state.existingHermes}`
    el('reason').textContent = state.error || ''
    el('model-error').textContent = state.modelError || ''
    el('sample-error').textContent = state.sampleError || ''
    el('model-save').disabled = state.busy === true
    el('autostart-row').hidden = !state.canAutostart
    el('autostart').checked = state.autostart === true
    el('log-box').hidden = !(state.log && state.log.length)
    el('log').textContent = (state.log || []).join('\n')
  }

  el('start-managed').addEventListener('click', () => window.havenSetup.choose('managed'))
  el('start-attach').addEventListener('click', () => window.havenSetup.choose('attach'))
  el('retry').addEventListener('click', () => window.havenSetup.retry())
  el('back').addEventListener('click', () => window.havenSetup.back())
  el('model-later').addEventListener('click', () => window.havenSetup.modelLater())
  el('sample-later').addEventListener('click', () => window.havenSetup.sampleLater())
  el('sample-skip').addEventListener('click', () => window.havenSetup.sampleSkip())
  el('autostart').addEventListener('change', (event) => window.havenSetup.autostart(event.target.checked))
  el('model-form').addEventListener('submit', (event) => {
    event.preventDefault()
    window.havenSetup.model({ baseUrl: el('model-url').value, model: el('model-name').value, key: el('model-key').value })
  })
  window.havenSetup.onState(render)
})()
