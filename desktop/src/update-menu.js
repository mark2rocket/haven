'use strict'

const { readUpdates, writeUpdates } = require('./shell-config')
const { latest } = require('./updates')

const day = 24 * 60 * 60 * 1000
const checkLabel = '업데이트 확인…'

function updateMenu({ paths, version, show, open, refresh, log, request }) {
  const settings = readUpdates(paths)
  let label = checkLabel
  let pending
  let manual = false

  function save(change) {
    const next = { ...settings, ...change }
    writeUpdates(paths, next)
    Object.assign(settings, change)
  }

  async function check() {
    let release
    try {
      if (!manual) save({ lastCheckedAt: Date.now() })
      release = await latest(version, request)
    } catch {
      log('업데이트를 확인하지 못했습니다.')
      if (manual) await show({ message: '확인하지 못했습니다', detail: '잠시 후 다시 시도하세요.' })
      return
    }
    if (!manual && (!settings.enabled || release?.version === settings.skippedVersion)) return
    label = release ? `새 버전 ${release.version} 받기…` : checkLabel
    refresh()
    if (!release) {
      if (manual) await show({ message: '최신 버전입니다' })
      return
    }
    const { response } = await show({
      message: `Haven ${release.version} 버전이 나왔습니다`,
      detail: '서명이 없어 macOS가 내려받은 앱을 처음 열 때 막을 수 있습니다. 시스템 설정 → 개인정보 보호 및 보안에서 “그래도 열기”를 누르세요.',
      buttons: ['받으러 가기', '나중에', '이 버전 건너뛰기'],
      cancelId: 1,
    })
    if (response === 0) await open(release.url)
    if (response === 2) save({ skippedVersion: release.version })
  }

  // 시작할 때 확인 중 메뉴를 눌러도 같은 요청과 대화 상자를 쓴다.
  function run(fromMenu) {
    manual ||= fromMenu
    pending ??= check().catch(() => log('업데이트 안내를 마치지 못했습니다.')).finally(() => {
      pending = undefined
      manual = false
    })
    return pending
  }

  return {
    start() {
      const age = Date.now() - settings.lastCheckedAt
      if (settings.enabled && (age < 0 || age >= day)) return run(false)
    },
    items() {
      return [
        { id: 'updates', label, click: () => run(true) },
        {
          label: '시작할 때 업데이트 확인',
          type: 'checkbox',
          checked: settings.enabled,
          click(item) {
            try {
              save({ enabled: item.checked })
            } catch {
              item.checked = settings.enabled
              log('업데이트 설정을 저장하지 못했습니다.')
            }
          },
        },
      ]
    },
  }
}

module.exports = { updateMenu }
