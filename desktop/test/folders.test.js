'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const { mkdtemp, mkdir, writeFile, symlink } = require('node:fs/promises')
const { join } = require('node:path')
const { homedir } = require('node:os')
const { execFileSync } = require('node:child_process')
const { folderActions } = require('../src/folders')
const states = require('../../ui/test/folder-states.json')

execFileSync('python3', [join(__dirname, '../../scripts/check-folder-root.py')])

async function setup(t) {
  const root = await mkdtemp(join(homedir(), '사본-'))
  t.after(() => execFileSync(join(__dirname, '../../scripts/remove-temp.sh'), [root]))
  const folders = JSON.parse(JSON.stringify(states.initial).replaceAll(states.initial.root, root))
  const opened = [], requests = []
  const request = async (path, method, body) => {
    requests.push([path, method, body])
    return { status: 200, json: folders }
  }
  const actions = folderActions(request, async () => root, async path => {
    opened.push(path)
    return ''
  })
  return { ...actions, folders, root, opened, requests, item: folders.projects[0] }
}

test('열 때마다 메인이 다시 찾는다. 추가 경로 인자는 쓰지 않는다', async t => {
  const { root, item, openFolder, opened, requests } = await setup(t)
  await mkdir(item.path)
  assert.equal(await openFolder(null, item.path), '')
  assert.equal(await openFolder('acme', root), '')
  assert.deepEqual(opened, [root, item.path])
  assert.deepEqual(requests, Array(2).fill(['/folders', 'GET', undefined]))
})

test('모르는 대상과 경로, 비어 있거나 사라진 폴더, 일반 파일과 링크는 열지 않는다', async t => {
  const { root, item, openFolder, opened } = await setup(t)
  for (const target of ['absent', root, '../acme', { project: 'acme', path: root }, undefined]) {
    assert.ok(await openFolder(target))
  }
  assert.match(await openFolder('acme'), /찾을 수 없/)
  await writeFile(item.path, '')
  assert.match(await openFolder('acme'), /폴더/)
  item.path = join(root, '링크')
  await symlink(root, item.path)
  assert.ok(await openFolder('acme'))
  item.path = null
  assert.match(await openFolder('acme'), /위치/)
  item.path = root
  item.filled_at = null
  assert.match(await openFolder('acme'), /채운/)
  assert.match(await openFolder(null), /채운/)
  assert.deepEqual(opened, [])
})

test('고른 위치만 저장하고 취소하면 요청하지 않는다. 거절 사유를 그대로 돌려준다', async t => {
  const { root, changeFolder, requests, folders } = await setup(t)
  assert.deepEqual(await changeFolder('무시할 경로'), { folders })
  assert.deepEqual(requests, [['/folders', 'PUT', { root }]])
  assert.equal(await folderActions(assert.fail, async () => null, assert.fail).changeFolder(), null)
  const denied = async () => ({ status: 400, json: states.app_data })
  assert.deepEqual(await folderActions(denied, async () => root, assert.fail).changeFolder(), states.app_data)
  assert.ok(await folderActions(denied, assert.fail, assert.fail).openFolder(null))
})

test('화면 다리는 폴더 선택에 인자를 붙이지 않고 열기에는 대상 하나만 전달한다', () => {
  const { readFileSync } = require('node:fs')
  const { runInNewContext } = require('node:vm')
  const calls = []
  let shell
  runInNewContext(readFileSync(require.resolve('../src/preload'), 'utf8'), {
    process: { argv: [] },
    require: name => {
      assert.equal(name, 'electron')
      return {
        contextBridge: { exposeInMainWorld: (_, value) => { shell = value } },
        ipcRenderer: { invoke: (...args) => calls.push(args) }
      }
    }
  })
  shell.changeFolder('화면 경로')
  shell.openFolder(null, '화면 경로')
  shell.openFolder('acme', '화면 경로')
  assert.deepEqual(calls, [['haven:change-folder'], ['haven:open-folder', null], ['haven:open-folder', 'acme']])
})

test('뿌리나 그 위가 링크로 바뀌면 프로젝트도 열지 않는다', async t => {
  const { root, item, folders, openFolder, opened } = await setup(t)
  await mkdir(join(root, '실제', '사본', '가을'), { recursive: true })
  await symlink(join(root, '실제'), join(root, '링크'))
  for (const dir of ['링크', '링크/사본']) {
    folders.root = join(root, dir)
    item.path = join(folders.root, dir === '링크' ? '사본' : '가을')
    assert.ok(await openFolder('acme'))
    assert.ok(await openFolder(null))
  }
  folders.root = join(root, '실제', '사본')
  item.path = root
  assert.ok(await openFolder('acme'))
  assert.deepEqual(opened, [])
})

test('확장자처럼 끝나는 뿌리와 프로젝트는 실행하지 않고 해당 항목을 보여 준다', async t => {
  const { root, folders, item } = await setup(t)
  const opened = [], revealed = []
  const { openFolder } = folderActions(async () => ({ status: 200, json: folders }), assert.fail,
    path => { opened.push(path); return '' }, path => { revealed.push(path) })
  folders.root = join(root, '사본.APP')
  item.path = join(folders.root, 'shop.app')
  await mkdir(item.path, { recursive: true })
  assert.equal(await openFolder(null), '')
  assert.equal(await openFolder('acme'), '')
  item.path = join(folders.root, '기획.모음')
  await mkdir(item.path)
  assert.equal(await openFolder('acme'), '')
  assert.deepEqual(revealed, [folders.root, join(folders.root, 'shop.app'), item.path])
  assert.deepEqual(opened, [])
})

test('저장된 위치와 실제 폴더 이름이 대소문자만 달라도 연다', async t => {
  const { root, item, folders, openFolder, opened } = await setup(t)
  await mkdir(item.path)
  const swap = text => text.replace(/[a-zA-Z]/g, c => (c === c.toLowerCase() ? c.toUpperCase() : c.toLowerCase()))
  const other = join(root, '..', swap(require('node:path').basename(root)))
  if (!require('node:fs').existsSync(other)) return t.skip('대소문자를 가리는 디스크')
  folders.root = other
  item.path = join(other, require('node:path').basename(item.path))
  assert.equal(await openFolder(null), '')
  assert.equal(await openFolder('acme'), '')
  assert.deepEqual(opened, [other, item.path])
})
