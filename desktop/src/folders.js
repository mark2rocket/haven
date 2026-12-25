'use strict'
const { lstat, realpath } = require('node:fs/promises')
const { basename, dirname, isAbsolute, join, parse, sep } = require('node:path')

async function checkDirectory(root, target) {
  if (!isAbsolute(root) || (target !== root && dirname(target) !== root)) return false
  // 끝 항목만 검사하면 뿌리나 상위 폴더가 링크로 바뀌어도 따라가게 된다.
  let current = parse(target).root
  for (const part of target.slice(current.length).split(sep)) {
    if (!part || part === '.' || part === '..') return false
    current = join(current, part)
    if (!(await lstat(current)).isDirectory()) return false
  }
  const actualRoot = await realpath(root)
  if (actualRoot.normalize() !== root.normalize()) return false
  return target === root || dirname(await realpath(target)) === actualRoot
}

function folderActions(request, pick, open, reveal) {
  return {
    async changeFolder() {
      const root = await pick()
      if (!root) return null
      const { status, json } = await request('/folders', 'PUT', { root })
      return status === 200 ? { folders: json } : { error: json?.error || '위치를 바꾸지 못했습니다.' }
    },

    // null은 뿌리다. 같은 이름의 프로젝트가 있을 수 있어 예약어를 쓰지 않는다.
    async openFolder(project) {
      if (project !== null && (typeof project !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(project)))
        return '열려는 프로젝트를 확인해 주세요.'
      const { status, json } = await request('/folders', 'GET')
      if (status !== 200 || !Array.isArray(json?.projects)) return '프로젝트 폴더를 확인하지 못했습니다.'
      const item = json.projects.find(row => row.project === project)
      if (project !== null && !item) return '프로젝트를 찾을 수 없습니다.'
      const path = project === null ? json.root : item.path
      if (!path || !isAbsolute(path)) return '폴더 위치가 정해지지 않았습니다.'
      if (project === null ? !json.projects.some(row => row.path && row.filled_at) : !item.filled_at)
        return '아직 사본을 채운 적이 없습니다.'
      try {
        if (project !== null && path === json.root) return '프로젝트 폴더 위치를 확인해 주세요.'
        if (!await checkDirectory(json.root, path)) return '실제 폴더 위치를 확인해 주세요. 링크는 열 수 없습니다.'
        // macOS가 앱 묶음 등으로 처리할 수 있는 이름은 파일 관리자에서 선택만 한다.
        if (/\.[^.]+$/.test(basename(path))) {
          await reveal(path)
          return ''
        }
        return await open(path) ? '폴더를 열 수 없습니다. 접근 권한을 확인해 주세요.' : ''
      } catch (error) {
        return error.code === 'ENOENT' ? '폴더를 찾을 수 없습니다. 다시 채워 주세요.' : '폴더를 열 수 없습니다. 접근 권한을 확인해 주세요.'
      }
    }
  }
}
module.exports = { folderActions }
