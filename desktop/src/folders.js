'use strict'
const { lstat } = require('node:fs/promises')
const { isAbsolute } = require('node:path')

function folderActions(request, pick, open) {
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
        if (!(await lstat(path)).isDirectory()) return '이 위치는 폴더가 아닙니다.'
        return await open(path) ? '폴더를 열 수 없습니다. 접근 권한을 확인해 주세요.' : ''
      } catch (error) {
        return error.code === 'ENOENT' ? '폴더를 찾을 수 없습니다. 다시 채워 주세요.' : '폴더를 열 수 없습니다. 접근 권한을 확인해 주세요.'
      }
    }
  }
}
module.exports = { folderActions }
