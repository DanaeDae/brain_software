const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('packager', {
  state: () => ipcRenderer.invoke('packager:state'),
  chooseProject: () => ipcRenderer.invoke('packager:choose-project'),
  chooseBranch: (projectDirectory, ref) => ipcRenderer.invoke('packager:choose-branch', projectDirectory, ref),
  chooseOutput: () => ipcRenderer.invoke('packager:choose-output'),
  start: (projectDirectory, ref, target, options) => ipcRenderer.invoke('packager:start', projectDirectory, ref, target, options),
  openOutput: () => ipcRenderer.invoke('packager:open-output'),
  onUpdate: callback => {
    const listener = (_event, update) => callback(update)
    ipcRenderer.on('packager:update', listener)
    return () => ipcRenderer.removeListener('packager:update', listener)
  },
})
