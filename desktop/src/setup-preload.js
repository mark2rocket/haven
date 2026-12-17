'use strict'
// 준비 화면에 주는 다리. 화면은 고른 것만 전하고, 설치·연결·설정 쓰기는 메인 프로세스가 한다.
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('havenSetup', {
  onState: (render) => {
    ipcRenderer.on('haven-setup:state', (_event, state) => render(state))
    ipcRenderer.send('haven-setup:ready')
  },
  choose: (mode) => ipcRenderer.send('haven-setup:act', { kind: 'choose', mode }),
  retry: () => ipcRenderer.send('haven-setup:act', { kind: 'retry' }),
  back: () => ipcRenderer.send('haven-setup:act', { kind: 'back' }),
  model: (values) => ipcRenderer.send('haven-setup:act', { kind: 'model', ...values }),
  modelLater: () => ipcRenderer.send('haven-setup:act', { kind: 'model-later' }),
  sampleLater: () => ipcRenderer.send('haven-setup:act', { kind: 'sample-later' }),
  sampleSkip: () => ipcRenderer.send('haven-setup:act', { kind: 'sample-skip' }),
  account: (command, data) => ipcRenderer.invoke('haven-setup:account', command, data),
  finish: () => ipcRenderer.send('haven-setup:act', { kind: 'finish' }),
})
