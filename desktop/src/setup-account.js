'use strict'

// 세션·재기동 결과는 메인 프로세스에서만 보관한다. 화면은 코드와 표시용 계정 정보만 받는다.
function accountSession(service, openExternal, offline) {
  let pending, lastVerdict, identity, starting, changing, closed = false
  async function cancel() {
    if (starting) await starting.catch(() => {})
    // 대기 응답이 화면으로 가는 동안 취소를 눌렀다면 이미 확정된 결과를 따른다.
    return pending ? pending.cancel() : lastVerdict
  }
  async function command(action, data) {
    switch (action) {
      case 'status':
        return service.status()
      case 'list':
        return service.accounts()
      case 'issue': {
        const url = service.keyPresets.find(item => item.id === data)?.issueUrl
        if (!url || new URL(url).protocol !== 'https:') throw Error()
        await openExternal(url)
        return
      }
      case 'overrides':
        return service.overrides()
      case 'keyModels':
        return service.keyModels(data)
      case 'start': {
        if (starting || pending || closed) throw Error()
        lastVerdict = undefined
        const task = service.signIn(data)
        starting = task
        try {
          pending = await task
          if (closed) return
          const opened = await service.openVerification().then(() => true, () => false)
          return { code: pending.code, opened }
        } finally {
          starting = null
        }
      }
      case 'reopen':
        return service.openVerification()
      case 'wait': {
        const verdict = await pending.done
        pending = null
        lastVerdict = verdict === 'error' && offline() ? 'offline' : verdict
        return lastVerdict
      }
      case 'cancel':
        return cancel()
      case 'models': {
        const [models, recommended] = await Promise.all([
          service.models(data).catch(() => []), service.recommended(data).catch(() => null),
        ])
        return [...new Set([recommended, ...models].filter(Boolean))]
      }
      case 'choose': {
        const result = await service.choose(data.id, data.model)
        identity = result.identity
        const current = await service.status().catch(() => null)
        if (current?.verified === 'unconfirmed') return { verified: current.verified, account: null }
        return { verified: result.verified, account: current?.provider === data.id ? current.account : null }
      }
      case 'disconnect':
        identity = await service.disconnect()
        return
      default:
        throw Error()
    }
  }
  return {
    async request(action, data) {
      if (closed) return { failure: 'error' }
      const task = command(action, data)
      if (action === 'choose' || action === 'disconnect') changing = task
      try {
        return { value: await task }
      } catch {
        return { failure: offline() ? 'offline' : 'error' }
      } finally {
        if (changing === task) changing = null
      }
    },
    result: () => identity ? { identity } : null,
    async close() {
      closed = true
      await changing?.catch(() => {})
      await cancel()
    },
  }
}
module.exports = { accountSession }
