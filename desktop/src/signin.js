'use strict'

const path = require('node:path')
const { apiRequest } = require('./gateway-attach')
const { havenPaths, restart, runScript } = require('./runtime')

const OAUTH = '/api/providers/oauth'
// 고정판 hermes_cli/web_routers/oauth.py, auth_constants.py 및 MiniMax 인증 응답 예시.
const PROVIDERS = [
  { id: 'openai-codex', name: 'ChatGPT 구독', recommended: true, hosts: ['auth.openai.com'] },
  { id: 'nous', name: 'Nous Portal', hosts: ['portal.nousresearch.com'] },
  { id: 'xai-oauth', name: 'xAI Grok 구독', collapsed: true, hosts: ['auth.x.ai'] },
  { id: 'minimax-oauth', name: 'MiniMax', collapsed: true,
    hosts: ['api.minimax.io', 'minimax.io', 'www.minimax.io', 'portal.minimax.io'] },
]

const KEY_PRESETS = [
  // https://platform.claude.com/docs/en/api/openai-sdk
  { id: 'anthropic', name: 'Anthropic (Claude)', baseUrl: 'https://api.anthropic.com/v1' },
  // https://platform.openai.com/docs/api-reference/models/list
  { id: 'openai', name: 'OpenAI', baseUrl: 'https://api.openai.com/v1' },
  // https://openrouter.ai/docs/quickstart
  { id: 'openrouter', name: 'OpenRouter', baseUrl: 'https://openrouter.ai/api/v1' },
  // https://ai.google.dev/gemini-api/docs/openai
  { id: 'gemini', name: 'Google Gemini', baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai' },
  // https://docs.x.ai/developers/quickstart
  { id: 'xai', name: 'xAI', baseUrl: 'https://api.x.ai/v1' },
  { id: 'custom', name: '직접 입력', baseUrl: '' },
]

function endpoint({ preset = 'custom', baseUrl }) {
  const card = KEY_PRESETS.find(p => p.id === preset)
  if (!card) throw new Error('공급자를 확인하세요.')
  if (card.baseUrl) return card.baseUrl
  try {
    const url = new URL(baseUrl)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password &&
        !url.search && !url.hash) return url.href.replace(/\/+$/, '')
  } catch {}
  throw new Error('모델 주소를 확인하세요.')
}

function provider(id) {
  const item = PROVIDERS.find(p => p.id === id)
  if (!item) throw new Error('지원하지 않는 로그인입니다.')
  return item
}

function verification(id, value) {
  if (typeof value !== 'string' || value.length > 2048 || /[\s\\]/.test(value)) throw new Error()
  const url = new URL(value)
  if (url.protocol !== 'https:' || url.username || url.password || url.port ||
      !provider(id).hosts.includes(url.hostname)) throw new Error()
  return url.href
}

function masked(value) {
  const match = typeof value === 'string' && /^([a-z0-9])[^@\s]{0,63}@([a-z0-9.-]{1,128})$/i.exec(value)
  return match ? match[1] + '•••@' + match[2] : null
}

function modelName(value) {
  return typeof value === 'string' && /^[a-z0-9][\w./:+-]{0,199}$/i.test(value) && !/^sk-/i.test(value)
}

function signInService({ home, scriptsDir, env, openExternal, request = apiRequest, run = runScript,
  restartGateway = restart, fetchModels = fetch }) {
  const { hermesHome } = havenPaths(home)
  const script = path.join(scriptsDir, 'hermes-model.sh')
  let active, approved, changing = false

  // 인증 작업의 stdout/stderr·공급자 오류는 준비 화면이나 세부 로그에 전달하지 않는다.
  async function command(action, extra = {}) {
    try {
      const lines = await run(script, action ? [action] : [], { env: { ...env, HOME: home, ...extra } })
      if (action === 'status' || action === 'subscribe') return JSON.parse(lines.at(-1))
    } catch {
      throw new Error('AI 연결을 확인하지 못했습니다. 계정과 모델을 확인하세요.')
    }
  }

  async function api(path, method = 'GET') {
    try {
      const { status, json } = await request(hermesHome, { path, method, timeoutMs: 30000 })
      if (status === 200 && json) return json
    } catch {}
    throw new Error('Hermes에서 로그인 정보를 확인하지 못했습니다.')
  }

  async function catalog() {
    const { providers } = await api(OAUTH)
    if (!Array.isArray(providers)) throw new Error('로그인 목록을 읽을 수 없습니다.')
    return PROVIDERS.flatMap(({ hosts, ...card }) => {
      const row = providers.find(p => p?.id === card.id && p.flow === 'device_code')
      if (!row) return []
      return [{ ...card, connected: row.status?.logged_in === true, account: masked(row.status?.account_email) }]
    })
  }

  async function account(id) {
    provider(id)
    const card = (await catalog()).find(p => p.id === id)
    if (!card) throw new Error('사용할 수 없는 로그인입니다.')
    return card
  }

  async function signIn(id) {
    if (active || changing) throw new Error('이미 연결 중입니다.')
    const session = { id }
    active = session
    let sid
    try {
      await account(id)
      // 승인 직후 앱이 닫혀도 제거할 수 있도록 공급자 이름만 설치 기록에 남긴다.
      await command('begin', { HAVEN_MODEL_PROVIDER: id })
      const start = await api(OAUTH + '/' + id + '/start', 'POST')
      if (typeof start.session_id !== 'string' || !/^[\w-]{1,128}$/.test(start.session_id)) throw new Error()
      sid = start.session_id
      session.url = verification(id, start.verification_url)
      const { user_code: code, expires_in: expiresIn, poll_interval: interval } = start
      if ((start.flow && start.flow !== 'device_code') || typeof code !== 'string' || !/^[a-z0-9-]{4,32}$/i.test(code) ||
          !Number.isFinite(expiresIn) || expiresIn <= 0 || expiresIn > 86400 ||
          !Number.isFinite(interval) || interval <= 0 || interval > 86400) throw new Error()

      let settle, timer, deadline, finishing
      const done = new Promise(resolve => { settle = resolve })
      const finish = result => {
        if (finishing) return done
        finishing = true
        clearTimeout(timer)
        clearTimeout(deadline)
        session.url = null
        const cleanup = ['cancelled', 'expired', 'error'].includes(result)
          ? api(OAUTH + '/sessions/' + sid, 'DELETE').catch(() => { result = 'error' })
          : Promise.resolve()
        cleanup.then(() => {
          active = null
          settle(result)
        })
        return done
      }
      const poll = async () => {
        try {
          const data = await api(OAUTH + '/' + id + '/poll/' + sid)
          if (finishing) return
          if (data.status === 'pending') return schedule()
          if (data.status === 'approved') approved = { id, account: masked(data.account_email) }
          finish(['approved', 'denied', 'expired', 'cancelled'].includes(data.status) ? data.status : 'error')
        } catch {
          finish('error')
        }
      }
      const schedule = () => { timer = setTimeout(poll, Math.max(1000, interval * 1000)) }
      deadline = setTimeout(() => finish('expired'), expiresIn * 1000)
      schedule()
      return { code, url: session.url, expiresIn, done, cancel: () => finish('cancelled') }
    } catch {
      if (sid) await api(OAUTH + '/sessions/' + sid, 'DELETE').catch(() => {})
      active = null
      throw new Error('로그인을 시작하지 못했습니다. 다시 시도하세요.')
    }
  }

  async function openVerification() {
    try {
      await openExternal(verification(active.id, active.url))
    } catch {
      throw new Error('인증 페이지를 열 수 없습니다.')
    }
  }

  async function models(id) {
    provider(id)
    const { providers } = await api('/api/model/options')
    if (!Array.isArray(providers)) return []
    const row = providers.find(p => p?.slug === id)
    return Array.isArray(row?.models) ? row.models.filter(modelName) : []
  }

  async function recommended(id) {
    provider(id)
    const row = await api('/api/model/recommended-default?provider=' + id)
    return row.provider === id && modelName(row.model) ? row.model : null
  }

  async function status() {
    const current = await command('status')
    const model = modelName(current.model) ? current.model : null
    if (current.method === 'subscription') {
      const { id, name, connected, account: email } = await account(current.provider)
      if (connected) return { method: 'subscription', provider: id, name, model,
        account: email || (approved?.id === id ? approved.account : null), verified: 'status' }
    }
    if (current.has_key) {
      const card = KEY_PRESETS.find(p => p.baseUrl === current.base_url) || KEY_PRESETS.at(-1)
      return { method: 'key', provider: card.id, name: card.name, model, account: null }
    }
    return { method: 'none', provider: null, name: null, model: null, account: null }
  }

  async function change(work) {
    if (active || changing) throw new Error('이미 연결 중입니다.')
    changing = true
    try {
      return await work()
    } finally {
      changing = false
    }
  }

  async function restartManaged() {
    try {
      return await restartGateway({ home, scriptsDir, env })
    } catch {
      throw new Error('Hermes를 다시 시작할 수 없습니다.')
    }
  }

  function choose(id, model) {
    return change(async () => {
      if (!modelName(model) || !(await account(id)).connected) throw new Error('로그인과 모델을 확인하세요.')
      const { verified } = await command('subscribe', { HAVEN_MODEL_PROVIDER: id, HAVEN_MODEL_NAME: model })
      if (!['status', 'call'].includes(verified)) throw new Error('연결 확인 결과가 없습니다.')
      return { identity: await restartManaged(), verified }
    })
  }

  function disconnect() {
    return change(async () => {
      const current = await command('status')
      const id = current.method === 'subscription' ? current.provider : approved?.id
      if (id && (await account(id)).connected) {
        const result = await api(OAUTH + '/' + id, 'DELETE')
        if (!result.ok) throw new Error('연결을 끊을 수 없습니다.')
      }
      await command('disconnect')
      approved = null
      return restartManaged()
    })
  }

  async function keyModels(form) {
    try {
      const key = form.key.trim()
      if (!key) return []
      const reply = await fetchModels(endpoint(form) + '/models', {
        headers: { Authorization: 'Bearer ' + key }, redirect: 'error', signal: AbortSignal.timeout(10000),
      })
      if (!reply.ok) return []
      const { data } = await reply.json()
      return [...new Set(data.map(row => row?.id).filter(id => modelName(id) && !id.includes(key)))]
    } catch {
      return [] // 목록을 못 받으면 직접 입력
    }
  }

  function saveModel(form) {
    return change(async () => {
      await command('', { HAVEN_MODEL_BASE_URL: endpoint(form), HAVEN_MODEL_API_KEY: form.key,
        HAVEN_MODEL_NAME: form.model, HAVEN_MODEL_NO_CHECK: '' })
      approved = null
    })
  }

  return { accounts: catalog, signIn, openVerification, models, recommended, choose, status, disconnect,
    keyPresets: KEY_PRESETS.map(card => ({ ...card })), keyModels, saveModel, restart: restartManaged }
}

module.exports = { signInService }
