'use strict'

function showAccounts({ current, presets, modelError, menu }) {
  if (modelError) {
    el('model-key').value = ''
    el('model-key').focus()
    for (const button of el('keys').querySelectorAll('button')) button.disabled = false
    switch (modelError) {
      case 'auth': return statusLine('인증이 거부됐습니다. API 키와 사용 권한을 확인하세요.')
      case 'network': return statusLine('서비스 응답을 확인하지 못했습니다. 주소와 네트워크 연결을 확인하세요.')
      case 'http': return statusLine('서비스에서 요청을 거절했습니다. 주소와 모델 이름을 확인한 뒤 다시 시도하세요.')
      default: return statusLine('연결하지 못했습니다. 키와 모델을 확인한 뒤 다시 시도하세요.')
    }
  }
  const note = '나중에 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 바꾸거나 연결을 끊을 수 있습니다.'
  const names = { 'openai-codex': 'GPT', nous: 'N', 'xai-oauth': 'xAI', 'minimax-oauth': 'M' }
  const descriptions = {
    'openai-codex': 'Plus·Pro·Team 구독을 그대로 씁니다. 브라우저에서 승인하면 자동으로 이어집니다.',
    nous: '구독 하나로 300개 넘는 모델을 고를 수 있습니다.',
    anthropic: 'Claude 모델', openai: 'GPT 모델', openrouter: '키 하나로 여러 모델',
    gemini: 'Gemini 모델', xai: 'Grok 모델', custom: '주소·모델 이름·키',
  }
  const errors = {
    expired: ['로그인 시간이 지났습니다.', '새 코드를 받고 브라우저에서 몇 분 안에 승인하세요.'],
    denied: ['로그인 승인이 거부됐습니다.', '브라우저에서 계정을 확인하고 다시 승인하세요.'],
    cancelled: ['로그인이 취소됐습니다.', '다시 로그인하거나 다른 계정을 고르세요.'],
    offline: ['인터넷에 연결되지 않았습니다.', '네트워크 연결을 확인하고 다시 시도하세요.'],
    error: ['로그인을 확인하지 못했습니다.', '잠시 후 다시 시도하세요.'],
    model: ['모델 연결을 확인하지 못했습니다.', '다른 모델을 고르거나 계정을 바꿔 보세요.'],
  }
  let card, models, preset, code, attempt = 0
  let connected = current?.method !== 'none' && current
  const request = async (action, data) => {
    const result = await bridge.account(action, data)
    if (result.failure) throw result.failure
    return result.value
  }
  // 연결이 있을 때만 묻는다. 읽지 못하면 있을 수도 있다고 알린다.
  const overrides = connected ? request('overrides').catch(() => null) : Promise.resolve(false)
  async function overwrite(target) {
    const found = await overrides
    if (found === false) return ''
    return ' 에이전트별로 고른 모델이 ' + (found ? '' : '있으면 ') + '모두 ' + target + '로 바뀝니다.'
  }
  // 화면을 먼저 보이고, 확인되면 같은 화면에 있을 때만 안내를 덧붙인다.
  function screenWarning(id, note, target) {
    screen(id, note)
    overwrite(target).then(extra => {
      if (extra && visible === id) el('notice').textContent = note + extra
    })
  }
  function busy(message) {
    for (const button of el(visible).querySelectorAll('button')) button.disabled = Boolean(message)
    statusLine(message)
  }
  function fail(reason, retry) {
    busy('')
    const [title, hint] = errors[reason] || errors.error
    el('login-reason').textContent = title
    el('hint').textContent = hint
    el('again').onclick = retry
    screen('login-error', '로그인과 연결 상태는 각 서비스에서 확인합니다. 비밀번호는 Haven에 입력하지 않습니다.')
  }
  function button(item, title, select, logo) {
    const row = document.createElement('button')
    row.className = 'card'
    row.id = item.id
    row.onclick = () => select(item)
    function add(parent, tag, text, style = '') {
      const node = document.createElement(tag)
      node.textContent = text
      node.className = style
      parent.append(node)
      return node
    }
    if (logo) add(row, 'span', logo, 'logo').ariaHidden = 'true'
    const body = add(row, 'span', '')
    add(body, 'strong', title)
    if (item.recommended) {
      row.classList.add('featured')
      add(body, 'b', '추천')
    }
    if (descriptions[item.id]) add(body, 'small', descriptions[item.id])
    if (logo) add(row, 'span', '›', 'chevron').ariaHidden = 'true'
    return row
  }
  async function providers() {
    el('model-key').value = ''
    el('providers').replaceChildren()
    el('extra').replaceChildren()
    el('others').hidden = true
    el('others').open = false
    el('model-later').textContent = connected ? '현재 연결 유지' : '나중에 고르기'
    screenWarning('providers-view', '로그인은 각 서비스의 공식 페이지에서 합니다. Haven은 비밀번호를 보거나 저장하지 않습니다.',
      '새 계정의 기본 모델')
    busy('로그인 방법을 확인하고 있습니다.')
    try {
      const list = await request('list')
      el('intro').textContent = list.length ? '이미 쓰는 구독으로 로그인하면 됩니다.'
        : '지금 사용할 수 있는 구독 로그인이 없습니다.'
      const extra = list.filter(item => item.collapsed)
      el('others').hidden = !extra.length
      el('others').querySelector('summary').textContent = '다른 로그인 방법  ' + extra.map(item => item.name).join(' · ')
      for (const item of list) {
        const title = item.name + (item.name.endsWith('구독') ? '으로 로그인' : '로 로그인')
        el(item.collapsed ? 'extra' : 'providers').append(button(item, title, login, names[item.id]))
      }
      busy('')
    } catch (error) {
      busy('')
      el('intro').textContent = errors[error === 'offline' ? error : 'error'][0]
      el('providers').append(button({ id: 'reload' }, '다시 시도', providers))
    }
  }
  function clearCode() {
    code = ''
    el('code').replaceChildren()
    el('code').removeAttribute('aria-label')
  }
  async function login(item) {
    const generation = ++attempt
    card = item
    const name = card.name.replace(/ 구독$/, '')
    busy('인증 페이지를 여는 중입니다.')
    try {
      const session = await request('start', item.id)
      code = session.code
      for (const row of el('login').querySelectorAll('.actions, [role=status]')) row.hidden = false
      el('login-title').textContent = name + '로 로그인'
      el('instructions').textContent = session.opened
        ? '브라우저에 ' + name + ' 페이지를 열었습니다. 거기에 이 코드를 입력하세요.'
        : '인증 페이지를 열지 못했습니다. 아래에서 다시 열어 코드를 입력하세요.'
      el('code').setAttribute('aria-label', '인증 코드 ' + [...code].join(' '))
      for (const char of code) {
        const box = document.createElement(char === '-' ? 'div' : 'span')
        box.textContent = char
        box.ariaHidden = 'true'
        el('code').append(box)
      }
      busy('')
      screen('login', '코드는 잠시 뒤 만료됩니다. 승인하면 로그인 정보가 이 컴퓨터의 Hermes에 저장됩니다.')
      const verdict = await request('wait')
      if (generation !== attempt) return
      clearCode()
      if (verdict !== 'approved') return fail(verdict, () => login(item))
      await loadModels(true)
    } catch (error) {
      clearCode()
      fail(error, () => login(item))
    }
  }
  async function cancel(next) {
    ++attempt
    busy('로그인을 정리하고 있습니다.')
    const result = await request('cancel').catch(() => 'error')
    clearCode()
    busy('')
    if (result === 'approved') return loadModels(true)
    if (result !== 'cancelled') return fail(result, () => login(card))
    next()
  }
  async function loadModels(initial) {
    if (initial && visible === 'login') {
      el('instructions').textContent = '로그인이 확인됐습니다. 팀이 쓸 모델을 준비합니다.'
      for (const row of el('login').querySelectorAll('.actions, [role=status]')) row.hidden = true
    }
    busy('모델 목록을 불러오고 있습니다.')
    models = await request('models', card.id).catch(() => [])
    busy('')
    if (!models.length) return fail('model', () => loadModels(initial))
    if (initial) return choose(models[0])
    el('choices').replaceChildren(...models.map(model => new Option(model, model)))
    if (models.includes(connected?.model)) el('choices').value = connected.model
    screen('pick', '선택한 모델을 확인한 뒤 이 컴퓨터의 에이전트 4개에 적용합니다.' + await overwrite('이 모델'))
  }
  async function choose(model) {
    busy('계정과 모델을 확인하고 있습니다.')
    try {
      const result = await request('choose', { id: card.id, model })
      connected = { ...result, method: 'subscription', name: card.name, provider: card.id, model }
      busy('')
      summary()
    } catch {
      fail('model', () => loadModels(false))
    }
  }
  function summary() {
    const { name, provider, method, account, verified, model } = connected
    card = { name, id: provider }
    const unknown = verified === 'unconfirmed'
    el('verified').classList.toggle('unknown', unknown)
    el('verified').textContent = unknown ? '로그인 확인 불가' : '● 연결됨'
    el('connected-title').textContent = unknown ? name + ' 로그인을 확인하지 못했습니다' : name.replace(/ 구독$/, '') + (method === 'key' ? ' 키가 연결됐습니다' : ' 계정이 연결됐습니다')
    el('account').textContent = account || (method === 'key' ? 'API 키' : name)
    el('proof').textContent = unknown ? '저장한 설정은 그대로입니다. 잠시 후 다시 확인하세요.' : verified === 'call' ? '시험 호출로 확인했습니다.' : method === 'key' ? '' : '로그인이 확인됐습니다.'
    el('model').textContent = model || '이름 확인 불가'
    el('change').hidden = method === 'key' || unknown
    el('recheck').hidden = !unknown
    el('switch').textContent = menu ? '바꾸기' : '다른 계정으로 바꾸기'
    el('continue').textContent = menu ? '닫기' : '계속'
    el('disconnect').hidden = !menu || unknown
    el('connected-actions').hidden = false
    el('confirm').hidden = true
    screen('connected', unknown ? '다시 확인하거나 다른 계정으로 바꿀 수 있습니다.' : note)
  }
  el('cancel').onclick = () => cancel(providers)
  el('login-key').onclick = () => cancel(keys)
  el('reopen').onclick = () => request('reopen').catch(() => statusLine('인증 페이지를 열지 못했습니다.'))
  el('copy').onclick = async () => {
    try {
      await navigator.clipboard.writeText(code)
      statusLine('인증 코드를 복사했습니다.')
    } catch { statusLine('복사하지 못했습니다. 코드를 직접 입력하세요.') }
  }
  el('recheck').onclick = async () => {
    busy('로그인을 확인하고 있습니다.')
    const status = await request('status').catch(() => null)
    busy('')
    if (!status || status.verified === 'unconfirmed') return statusLine('로그인을 확인하지 못했습니다. 잠시 후 다시 확인하세요.')
    connected = status.method === 'none' ? null : status
    if (!connected) return providers()
    summary()
    el('continue').focus()
  }
  el('continue').onclick = bridge.finish
  el('switch').onclick = el('other').onclick = el('subscriptions').onclick = providers
  el('change').onclick = () => loadModels(false)
  el('apply').onclick = () => choose(el('choices').value)
  el('return').onclick = () => connected ? summary() : providers()
  el('disconnect').onclick = () => {
    el('connected-actions').hidden = true
    el('confirm').hidden = false
    el('keep').focus()
  }
  el('keep').onclick = () => { summary(); el('disconnect').focus() }
  el('remove').onclick = async () => {
    busy('연결을 끊고 있습니다.')
    try {
      await request('disconnect')
      bridge.finish()
    } catch { busy(''); statusLine('연결을 끊지 못했습니다. 다시 시도하세요.') }
  }
  el('model-later').onclick = bridge.modelLater
  el('use-key').onclick = el('error-key').onclick = keys
  function keys() {
    el('presets').replaceChildren(...presets.map(item => button(item, item.name, selectPreset)))
    selectPreset(presets[0])
    screenWarning('keys', '키는 선택한 서비스로 전송하며 이 컴퓨터의 Hermes 설정과 설정 사본에 저장합니다.', '이 모델')
  }
  function field(id, shown) {
    const label = el(id)
    label.hidden = !shown
    label.firstElementChild.disabled = !shown
  }
  function resetModels() {
    field('manual', preset === 'custom')
    field('listed', false)
    el('key-models').replaceChildren()
    el('model-save').textContent = preset === 'custom' ? '확인하고 연결' : '모델 목록 불러오기'
    statusLine('')
  }
  function selectPreset(item) {
    preset = item.id
    el('model-form').reset()
    for (const row of el('presets').children) row.setAttribute('aria-pressed', String(row.id === preset))
    field('address', preset === 'custom')
    el('issue').hidden = preset === 'custom'
    resetModels()
  }
  el('issue').onclick = () => request('issue', preset).catch(() => statusLine('키 발급 페이지를 열지 못했습니다.'))
  el('model-key').oninput = resetModels
  el('model-form').onsubmit = async event => {
    event.preventDefault()
    const key = el('model-key').value.trim()
    if (!key) return statusLine('API 키를 입력하세요.')
    if (el('manual').hidden && el('listed').hidden) {
      busy('모델을 불러오는 중입니다.')
      el('model-key').readOnly = true
      const items = await request('keyModels', { preset, key }).catch(() => [])
      busy('')
      el('model-key').readOnly = false
      field('manual', !items.length)
      field('listed', items.length > 0)
      el('key-models').replaceChildren(...items.map(name => new Option(name, name)))
      el('model-save').textContent = '확인하고 연결'
      if (!items.length) statusLine('목록을 받지 못했습니다. 모델 이름을 직접 입력하세요.')
      el(items.length ? 'key-models' : 'model-name').focus()
      return
    }
    busy('모델 연결을 확인하고 있습니다.')
    const model = el(el('manual').hidden ? 'key-models' : 'model-name').value
    bridge.model({ preset, model, key, baseUrl: el('model-url').value })
    el('model-key').value = ''
  }
  if (connected) summary()
  else providers()
}
