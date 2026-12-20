'use strict'

const el = id => document.getElementById(id)
const bridge = window.havenSetup
const statusLine = message => { el('status').textContent = message }
let visible

function screen(id, note, step = 2) {
  for (const section of document.querySelectorAll('main > section')) section.hidden = section.id !== id
  document.querySelector('header').hidden = id === 'choose'
  document.querySelectorAll('header i').forEach((item, index) => item.classList.toggle('on', index < step))
  el('step').textContent = step === 1 ? '1 / 4 준비' : '2 / 4 AI 계정'
  el('notice').textContent = note
  el('notice').hidden = !note
  el('log-box').hidden = true
  if (visible !== id) {
    visible = id
    statusLine('')
    el('log-box').open = false
    const title = el(id).querySelector('h1')
    title.tabIndex = -1
    title.focus({ preventScroll: true, focusVisible: false })
    window.scrollTo(0, 0)
  }
}

const stages = [
  '작업 엔진을 설치하고 있습니다.',
  '에이전트 4개가 쓸 설정을 준비하고 있습니다.',
  '샘플 프로젝트를 넣고 있습니다.',
  'AI 계정 연결 상태를 점검하고 있습니다.',
]
function render(state) {
  const { phase, stage, line } = state
  if (phase === 'model') {
    document.querySelector('.roles').replaceChildren(...state.roles.map(name => {
      const chip = document.createElement('span')
      chip.textContent = name
      return chip
    }))
    return showAccounts(state)
  }
  el('start-attach').hidden = !state.existingHermes
  el('reason').textContent = state.error || ''
  el('sample-error').textContent = state.sampleError || ''
  const starting = phase === 'working' && stage === undefined && !state.attach
  screen(phase, starting ? '' : state.attach ? '이미 쓰는 Hermes에 연결합니다. 계정은 Hermes에서 관리합니다.'
    : phase === 'sample' ? '샘플 없이 계속하면 다음 실행부터 샘플을 다시 넣지 않습니다.'
    : '작업 엔진은 Haven 전용 폴더에 설치합니다. 설치 과정에서 터미널의 경로 설정도 바뀔 수 있습니다.', 1)
  if (phase === 'working') {
    if (starting) document.querySelector('header').hidden = true
    el('working-title').textContent = state.updating ? 'Haven을 새 버전에 맞추고 있습니다' : state.attach ? '기존 Hermes에 연결합니다' : '팀을 준비하는 중입니다'
    const current = stage === undefined ? line : stages[stage]
    el('line').textContent = current
    el('line').setAttribute('aria-live', 'polite')
    el('checklist').hidden = stage === undefined
    el('sample-step').textContent = state.noSample ? '샘플 없이 진행' : '샘플 프로젝트 넣기'
    document.querySelectorAll('ol li').forEach((item, index) => {
      item.className = index === stage ? 'now' : index > stage ? 'next' : 'done'
      item.setAttribute('aria-label', item.textContent + (index === stage ? ' 진행 중' : index > stage ? ' 대기' : ' 완료'))
    })
    el('bar').setAttribute('aria-valuenow', stage ?? 0)
    el('bar').firstElementChild.style.width = ((stage ?? 0) + 0.5) * 25 + '%'
  }
  el('log-box').hidden = !['failed', 'working'].includes(phase) || !state.log.length
  el('log').textContent = state.log.join('\n')
}

el('start-managed').onclick = () => bridge.choose('managed')
el('start-attach').onclick = () => bridge.choose('attach')
el('retry').onclick = bridge.retry
el('back').onclick = bridge.back
el('sample-later').onclick = bridge.sampleLater
el('sample-skip').onclick = bridge.sampleSkip
bridge.onState(render)
