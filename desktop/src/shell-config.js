'use strict'
// 앱 셸이 기억하는 선택(~/.haven/app/shell.json): 어느 Hermes에 붙는가, 모델 연결을 나중으로 미뤘는가.
//   { "mode": "managed" }                               Haven 전용 Hermes(Path A)
//   { "mode": "attach", "hermesHome": "/…/.hermes" }    사용자의 Hermes(Path B)

const fs = require('node:fs')
const path = require('node:path')

function file(paths) {
  return path.join(paths.appData, 'shell.json')
}

function load(paths) {
  try {
    return JSON.parse(fs.readFileSync(file(paths), 'utf8')) || {}
  } catch {
    return {}
  }
}

function read(paths) {
  const saved = load(paths)
  if (saved.mode === 'managed') return {
    mode: 'managed', modelLater: saved.modelLater === true,
    ...(saved.teamPending === true && { teamPending: true }),
  }
  if (saved.mode === 'attach' && typeof saved.hermesHome === 'string' && path.isAbsolute(saved.hermesHome)) {
    return { mode: 'attach', hermesHome: saved.hermesHome }
  }
  return null
}

function save(paths, choice) {
  fs.mkdirSync(paths.appData, { recursive: true })
  const draft = `${file(paths)}.haven-tmp`
  fs.writeFileSync(draft, `${JSON.stringify(choice, null, 2)}\n`)
  fs.renameSync(draft, file(paths))
}

// 연결을 바꾸거나 잊어도 업데이트 설정은 유지한다. 두 선택은 서로 다른 시점에 바뀐다.
function write(paths, choice) {
  save(paths, { ...choice, updates: load(paths).updates })
}

function forget(paths) {
  const { updates } = load(paths)
  if (updates) save(paths, { updates })
  else fs.rmSync(file(paths), { force: true })
}

function readUpdates(paths) {
  const { enabled, lastCheckedAt, skippedVersion } = load(paths).updates || {}
  return {
    enabled: enabled !== false,
    lastCheckedAt: Number.isSafeInteger(lastCheckedAt) ? lastCheckedAt : 0,
    skippedVersion: typeof skippedVersion === 'string' ? skippedVersion : undefined,
  }
}

function writeUpdates(paths, updates) {
  save(paths, { ...load(paths), updates })
}

// 이 계정에 사용자의 Hermes가 있는가(기본 자리의 설정 파일). 있으면 처음 실행 때 "기존 Hermes에 연결"을 함께 보인다.
function existingHermes(home) {
  const hermesHome = path.join(home, '.hermes')
  return fs.existsSync(path.join(hermesHome, 'config.yaml')) ? hermesHome : null
}

module.exports = { existingHermes, forget, read, readUpdates, write, writeUpdates }
