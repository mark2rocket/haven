'use strict'
// Haven 페이지에 주는 다리. 페이지는 경로만 넘기고, 티켓은 메인 프로세스가 요청마다 받아 붙인다.
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('havenShell', {
  embedded: false,
  setupSummary: () => ipcRenderer.invoke('haven:summary'),
  begin: (on) => ipcRenderer.invoke('haven:begin', on),
  teamPending: () => ipcRenderer.invoke('haven:team-pending'),
  mode: process.argv.includes('--haven-attached') ? 'Attached' : 'Managed',
  onFolderPicked: callback => {
    const picked = () => callback()
    ipcRenderer.on('haven:folder-picked', picked)
    return () => ipcRenderer.removeListener('haven:folder-picked', picked)
  },
  changeFolder: () => ipcRenderer.invoke('haven:change-folder'),
  openFolder: project => ipcRenderer.invoke('haven:open-folder', project),
  chat: (turn) => ipcRenderer.invoke('haven:chat', turn),
  request: (path, method, body, file) => ipcRenderer.invoke('haven:request', path, method, body, file),
  subscribe: (changed, connected, account) => {
    const receive = (_event, state) => {
      if (state === 'account-unconfirmed' || state === 'account-checked') {
        account?.(state === 'account-unconfirmed')
      } else if (state === 'change') {
        connected(true)
        changed()
      } else connected(state === 'open')
    }
    ipcRenderer.on('haven:events', receive)
    ipcRenderer.send('haven:subscribe')
    return () => ipcRenderer.removeListener('haven:events', receive)
  }
})
