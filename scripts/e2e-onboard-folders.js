'use strict'
// 검사용 묶음에만 복사한다. 실제 IPC와 preload를 거치되 창과 시스템 열기는 기록만 한다.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { dialog, shell } = require('electron')
const gateway = require('./gateway-attach')
const { initial } = require('./folder-states.json')

module.exports = function prepareFolders(home) {
  const root = path.join(home, 'Haven')
  const folders = JSON.parse(JSON.stringify(initial).replaceAll(initial.root, root))
  const [item] = folders.projects
  const bundle = path.join(root, 'shop.app')
  fs.mkdirSync(item.path, { recursive: true })
  fs.mkdirSync(bundle)
  const seen = []
  const record = (kind, target) => {
    assert.ok(fs.realpathSync(target).startsWith(home + path.sep))
    seen.push([kind, target])
  }
  dialog.showOpenDialog = async (_, options) => {
    assert.ok(options.properties.includes('openDirectory'))
    record('선택', root)
    return { canceled: false, filePaths: [root] }
  }
  shell.openPath = async target => { record('열기', target); return '' }
  shell.showItemInFolder = target => record('보기', target)
  const request = gateway.apiRequest
  gateway.apiRequest = async (dir, options) => {
    if (options.path !== '/api/plugins/haven-marketing/folders') return request(dir, options)
    if (options.method === 'PUT') record('저장', options.body.root)
    else assert.equal(options.method, 'GET')
    return { status: 200, json: folders }
  }

  return async web => {
    const picked = await web.executeJavaScript(`(async () => {
      let picked = false
      const off = window.havenShell.onFolderPicked(() => { picked = true })
      const result = await window.havenShell.changeFolder('화면 경로')
      off()
      return picked && !!result.folders
    })()`)
    assert.equal(picked, true)
    const open = project => web.executeJavaScript('window.havenShell.openFolder(' + JSON.stringify(project) + ')')
    assert.ok(await open('없는 대상'))
    assert.equal(await open(null), '')
    assert.equal(await open(item.project), '')
    const projectPath = item.path
    item.path = bundle
    assert.equal(await open(item.project), '')
    assert.deepEqual(seen, [['선택', root], ['저장', root], ['열기', root], ['열기', projectPath], ['보기', bundle]])
    console.log('프로젝트 폴더 선택·저장·열기·묶음 보기 IPC 확인')
  }
}
