'use strict'
// 앱 셸이 기억하는 선택(~/.haven/app/shell.json): 어느 Hermes에 붙는가, 모델 연결을 나중으로 미뤘는가.
//   { "mode": "managed" }                               Haven 전용 Hermes(Path A)
//   { "mode": "attach", "hermesHome": "/…/.hermes" }    사용자의 Hermes(Path B)

const fs = require('node:fs')
const path = require('node:path')

function file(paths) {
  return path.join(paths.appData, 'shell.json')
}

function read(paths) {
  try {
    const saved = JSON.parse(fs.readFileSync(file(paths), 'utf8'))
    if (saved.mode === 'managed') return {
      mode: 'managed', modelLater: saved.modelLater === true,
      ...(saved.teamPending === true && { teamPending: true }),
    }
    if (saved.mode === 'attach' && typeof saved.hermesHome === 'string' && path.isAbsolute(saved.hermesHome)) {
      return { mode: 'attach', hermesHome: saved.hermesHome }
    }
  } catch {
    // 없거나 읽을 수 없으면 처음 실행으로 본다
  }
  return null
}

function write(paths, choice) {
  fs.mkdirSync(paths.appData, { recursive: true })
  const draft = `${file(paths)}.haven-tmp`
  fs.writeFileSync(draft, `${JSON.stringify(choice, null, 2)}\n`)
  fs.renameSync(draft, file(paths))
}

function forget(paths) {
  fs.rmSync(file(paths), { force: true })
}

// 이 계정에 사용자의 Hermes가 있는가(기본 자리의 설정 파일). 있으면 처음 실행 때 "기존 Hermes에 연결"을 함께 보인다.
function existingHermes(home) {
  const hermesHome = path.join(home, '.hermes')
  return fs.existsSync(path.join(hermesHome, 'config.yaml')) ? hermesHome : null
}

module.exports = { existingHermes, forget, read, write }
