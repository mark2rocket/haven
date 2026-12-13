'use strict'
// 로그인할 때 Haven 을 띄우는 설정(macOS). 사용자 계정의 LaunchAgents 폴더에 파일 하나를 쓰고 지우는 것이 전부다.
// launchctl 을 부르지 않는다: launchd 는 로그인할 때 이 폴더를 읽으므로 켜고 끈 것은 다음 로그인부터 통한다.
// 까닭: 재부팅 뒤에도 게이트웨이가 떠 있어야 진행 중인 실행과 예약 실행이 돈다(docs/m0-findings.md §5.17).

const fs = require('node:fs')
const path = require('node:path')

const LABEL = 'com.haven.desktop.login'

function agentPath(home) {
  return path.join(home, 'Library', 'LaunchAgents', `${LABEL}.plist`)
}

function escapeXml(text) {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

// appPath: Haven.app 의 경로. 창을 앞에 띄우지 않고(-g) 숨긴 채(-j) 연다.
function plist(appPath) {
  const args = ['/usr/bin/open', '-g', '-j', '-a', appPath]
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
    '<plist version="1.0">',
    '<dict>',
    '  <key>Label</key>',
    `  <string>${LABEL}</string>`,
    '  <key>ProgramArguments</key>',
    '  <array>',
    ...args.map((arg) => `    <string>${escapeXml(arg)}</string>`),
    '  </array>',
    '  <key>RunAtLoad</key>',
    '  <true/>',
    '</dict>',
    '</plist>',
    '',
  ].join('\n')
}

function enable(home, appPath) {
  if (!path.isAbsolute(appPath) || !appPath.endsWith('.app')) throw new Error(`앱 묶음의 경로가 아니다: ${appPath}`)
  const file = agentPath(home)
  fs.mkdirSync(path.dirname(file), { recursive: true })
  const draft = `${file}.haven-tmp`
  fs.writeFileSync(draft, plist(appPath), { mode: 0o644 })
  fs.renameSync(draft, file)
  return file
}

function disable(home) {
  fs.rmSync(agentPath(home), { force: true })
}

function enabled(home) {
  return fs.existsSync(agentPath(home))
}

module.exports = { LABEL, agentPath, disable, enable, enabled, plist }
